import test from 'node:test';
import assert from 'node:assert/strict';

if (!globalThis.localStorage) {
  const values = new Map();
  globalThis.localStorage = {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
    clear: () => values.clear(),
  };
}
if (!globalThis.window) globalThis.window = { location: { hash: '#payments' } };

const [{ Data }, { Storage }, { API }] = await Promise.all([
  import('../assets/js/data.js'),
  import('../assets/js/storage.js'),
  import('../assets/js/api.js'),
]);

test('monthly ledger applies class-specific fees, admission IDs, payment states, and missing-configuration warnings', () => {
  const originalInvoices = Storage.get(Storage.KEYS.INVOICES, []);
  const original = {
    getStudents: Data.getStudents,
    getPayments: Data.getPayments,
    getClasses: Data.getClasses,
    getMonthlyFeeStructures: Data.getMonthlyFeeStructures,
    getInvoices: Data.getInvoices,
  };
  Data.getStudents = () => [
    { id: 'student-a', admissionNumber: 'STD-2026-001', fullName: 'Student A', classId: 'class-a' },
    { id: 'student-b', admissionNumber: 'STD-2026-002', fullName: 'Student B', classId: 'class-b' },
    { id: 'student-c', admissionNumber: 'STD-2026-003', fullName: 'Student C', classId: 'class-c' },
  ];
  Data.getPayments = () => [];
  Data.getClasses = () => [
    { id: 'class-a', name: 'Grade 1', academicYear: '2026-2027' },
    { id: 'class-b', name: 'Grade 2', academicYear: '2026-2027' },
    { id: 'class-c', name: 'Grade 3', academicYear: '2026-2027' },
  ];
  Data.getMonthlyFeeStructures = () => [
    { id: 'plan-a', classroomId: 'class-a', academicYear: '2026-2027', effectiveFrom: '2026-09-01', effectiveTo: null, monthlyFee: 25, monthlyTotal: 25, isActive: true },
    { id: 'plan-b', classroomId: 'class-b', academicYear: '2026-2027', effectiveFrom: '2026-09-01', effectiveTo: null, monthlyFee: 35, monthlyTotal: 35, isActive: true },
  ];
  const testInvoices = [
    { id: 'invoice-a', student: 'student-a', month: '2026-09', total_amount_due: '25.00', total_amount_paid: '10.00', status: 'Partially Paid' },
    { id: 'invoice-b', student: 'student-b', month: '2026-09', total_amount_due: '35.00', total_amount_paid: '35.00', status: 'Paid' },
  ];
  Storage.set(Storage.KEYS.INVOICES, testInvoices);
  Data.getInvoices = () => testInvoices;

  try {
    const ledger = Data.getStudentFeeLedger('2026-09');
    const studentA = ledger.find(row => row.studentId === 'student-a');
    assert.equal(studentA.totalDue, 25);
    assert.equal(studentA.admissionNumber, 'STD-2026-001');
    assert.equal(studentA.studentId, 'student-a');
    assert.equal(studentA.totalPaid, 10);
    assert.equal(studentA.outstandingBalance, 15);
    assert.equal(studentA.status, 'Partially Paid');
    assert.equal(ledger.find(row => row.studentId === 'student-b').totalDue, 35);
    assert.equal(ledger.find(row => row.studentId === 'student-b').status, 'Paid');
    const missing = ledger.find(row => row.studentId === 'student-c');
    assert.equal(missing.monthlyConfigured, false);
    assert.equal(missing.status, 'Fee Structure Not Configured');
    assert.equal(missing.monthlyFee, 0);
  } finally {
    Object.assign(Data, original);
    Storage.set(Storage.KEYS.INVOICES, originalInvoices);
  }
});

test('fee structure creation persists through the backend API and caches its response', async () => {
  const originalHasToken = API.hasToken;
  const originalCreate = API.finances.monthlyFeeStructures.create;
  let requestBody;
  Storage.set(Storage.KEYS.SESSION, {
    id: 'adm-fee-test',
    role: 'ADMIN',
    is_superuser: true,
    status: 'Active',
    email: 'admin@alimaama.edu',
  });
  API.hasToken = () => true;
  API.finances.monthlyFeeStructures.create = async body => {
    requestBody = body;
    return {
      id: 'plan-created', classroom: 'class-a', class_name: 'Grade 1',
      academic_year: '2026-2027', effective_from: '2026-10-01',
      monthly_fee: '25.00',
      monthly_total: '25.00', currency: 'USD', is_active: true,
    };
  };
  try {
    const saved = await Data.saveMonthlyFeeStructure({
      classroomId: 'class-a', academicYear: '2026-2027', effectiveFrom: '2026-10-01',
      monthlyFee: '25.00', currency: 'USD',
    });
    assert.equal(requestBody.classroom, 'class-a');
    assert.equal(requestBody.monthly_fee, '25.00');
    assert.equal(saved.monthlyTotal, 25);
    assert.equal(Storage.get(Storage.KEYS.MONTHLY_FEE_STRUCTURES, [])[0].id, 'plan-created');
  } finally {
    API.hasToken = originalHasToken;
    API.finances.monthlyFeeStructures.create = originalCreate;
    Storage.remove(Storage.KEYS.SESSION);
    Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, []);
  }
});
