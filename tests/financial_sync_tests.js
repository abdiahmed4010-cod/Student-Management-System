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

const originalMethods = [
  [API, 'hasToken'],
  [API.finances.invoices, 'list'],
  [API.finances.invoices, 'create'],
  [API.finances.payments, 'list'],
  [API.finances.payments, 'create'],
  [API.finances.payments, 'ledger'],
  [API.finances.feeStructures, 'list'],
  [API.finances.monthlyFeeStructures, 'list'],
  [API.finances, 'overview'],
  [API.finances.incomes, 'list'],
  [API.finances.expenses, 'list'],
].map(([target, key]) => [target, key, target[key]]);

function restoreMethods() {
  for (const [target, key, method] of originalMethods) target[key] = method;
}

function setAdminSession() {
  Storage.set(Storage.KEYS.SESSION, { id: 'usr-1', role: 'ADMIN', email: 'admin@alimaama.demo' });
  API.hasToken = () => true;
}

test('successful empty finance lists clear removed records and refresh never creates payments or invoices', async () => {
  setAdminSession();
  Storage.set(Storage.KEYS.INVOICES, [{ id: 'deleted-invoice' }]);
  Storage.set(Storage.KEYS.FEE_STRUCTURES, [{ id: 'deleted-fee' }]);
  Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, [{ id: 'deleted-plan' }]);
  Storage.set(Storage.KEYS.PAYMENTS, [
    { id: 'deleted-payment', syncStatus: 'CONFIRMED', receiptNumber: 'REC-OLD' },
    { id: 'pending-local', idempotencyKey: 'idem-pending', syncStatus: 'PENDING' },
  ]);
  API.finances.invoices.list = async () => [];
  API.finances.payments.list = async () => [];
  API.finances.feeStructures.list = async () => [];
  API.finances.monthlyFeeStructures.list = async () => [];
  let paymentWrites = 0;
  let invoiceWrites = 0;
  API.finances.payments.create = async () => { paymentWrites++; };
  API.finances.invoices.create = async () => { invoiceWrites++; };
  try {
    assert.equal(await Data.syncFromBackend(['fee-structures', 'invoices', 'payments']), true);
    assert.deepEqual(Storage.get(Storage.KEYS.INVOICES), []);
    assert.deepEqual(Storage.get(Storage.KEYS.FEE_STRUCTURES), []);
    assert.deepEqual(Storage.get(Storage.KEYS.MONTHLY_FEE_STRUCTURES), []);
    assert.deepEqual(Storage.get(Storage.KEYS.PAYMENTS).map(payment => payment.id), ['pending-local']);
    await Data.syncFromBackend(['fee-structures', 'invoices', 'payments']);
    assert.deepEqual(Storage.get(Storage.KEYS.PAYMENTS).map(payment => payment.id), ['pending-local']);
    assert.equal(paymentWrites, 0);
    assert.equal(invoiceWrites, 0);
  } finally {
    restoreMethods();
  }
});

test('failed finance requests preserve valid invoice cache and report sync failure', async () => {
  setAdminSession();
  const cached = [{ id: 'invoice-valid', invoice_number: 'INV-2026-001', total_amount_due: '90.00' }];
  Storage.set(Storage.KEYS.INVOICES, cached);
  API.finances.invoices.list = async () => { throw new Error('temporary API failure'); };
  try {
    assert.equal(await Data.syncFromBackend(['invoices']), false);
    assert.deepEqual(Storage.get(Storage.KEYS.INVOICES), cached);
  } finally {
    restoreMethods();
  }
});

test('a slower stale invoice response cannot replace a newer synchronization result', async () => {
  setAdminSession();
  let resolveFirst;
  let call = 0;
  API.finances.invoices.list = () => {
    call++;
    if (call === 1) return new Promise(resolve => { resolveFirst = resolve; });
    return Promise.resolve([{ id: 'invoice-new', invoice_number: 'INV-NEW' }]);
  };
  try {
    const olderRequest = Data.syncFromBackend(['invoices']);
    await Promise.resolve();
    const newerRequest = Data.syncFromBackend(['invoices']);
    assert.equal(await newerRequest, true);
    resolveFirst([{ id: 'invoice-stale', invoice_number: 'INV-STALE' }]);
    assert.equal(await olderRequest, true);
    assert.equal(Storage.get(Storage.KEYS.INVOICES)[0].id, 'invoice-new');
  } finally {
    restoreMethods();
  }
});

test('backend ledger and financial overview drive displayed balances and summary totals', async () => {
  setAdminSession();
  Data.setFeeLedgerMonth('2026-11');
  Storage.set(Storage.KEYS.STUDENTS, [{ id: 'student-uuid', admissionNumber: 'STD-2026-021', fullName: 'Test Student', classId: 'class-1' }]);
  Storage.set(Storage.KEYS.CLASSES, [{ id: 'class-1', name: 'Grade 1', academicYear: '2026-2027' }]);
  Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, [{ id: 'plan-1', classroomId: 'class-1', academicYear: '2026-2027', effectiveFrom: '2026-09-01', monthlyFee: 100, isActive: true }]);
  Storage.set(Storage.KEYS.INVOICES, [{ id: 'invoice-1', student: 'student-uuid', month: '2026-11', total_amount_due: '100.00', total_amount_paid: '20.00', status: 'Partially Paid' }]);
  API.finances.payments.ledger = async params => {
    assert.deepEqual(params, { month: '2026-11' });
    return { ledger: [{ student_id: 'student-uuid', admission_number: 'STD-2026-021', total_amount_due: '100.00', total_amount_paid: '35.00', outstanding_balance: '65.00', status: 'Partially Paid' }] };
  };
  API.finances.overview = async () => ({
    student_fee_collections: '350.00', gross_student_fees: '400.00', total_reversals: '25.00',
    total_refunds: '25.00', other_income: '40.00', total_income: '390.00', total_expenses: '90.00', net_balance: '300.00',
  });
  API.finances.incomes.list = async () => [];
  API.finances.expenses.list = async () => [];
  try {
    assert.equal(await Data.syncFromBackend(['fee-ledger', 'financial-summary']), true);
    const row = Data.getStudentFeeLedger('2026-11').find(item => item.studentId === 'student-uuid');
    assert.equal(row.admissionNumber, 'STD-2026-021');
    assert.equal(row.totalPaid, 35);
    assert.equal(row.outstandingBalance, 65);
    assert.equal(Data.getFinancialOverview().studentFeeCollections, 350);
    assert.equal(Data.getFinancialOverview().netBalance, 300);
  } finally {
    restoreMethods();
    Data.setFeeLedgerMonth(null);
    Storage.set(Storage.KEYS.FEE_LEDGER, {});
    Storage.remove(Storage.KEYS.FINANCIAL_OVERVIEW);
  }
});
