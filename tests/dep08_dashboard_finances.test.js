import test from 'node:test';
import assert from 'node:assert/strict';

const storageStore = new Map();
globalThis.localStorage = {
  getItem: (k) => (storageStore.has(k) ? storageStore.get(k) : null),
  setItem: (k, v) => storageStore.set(k, String(v)),
  removeItem: (k) => storageStore.delete(k),
  clear: () => storageStore.clear(),
};
globalThis.window = {
  localStorage: globalThis.localStorage,
  location: { hash: '#dashboard', href: 'http://localhost:5173/#dashboard' },
  atob: globalThis.atob,
  btoa: globalThis.btoa,
  navigator: { userAgent: 'node' },
};
globalThis.document = {
  documentElement: { setAttribute: () => {} },
  getElementById: () => null,
};

const { Storage } = await import('../assets/js/storage.js');
const { Data, PAYMENT_STATUS } = await import('../assets/js/data.js');
const { Auth } = await import('../assets/js/auth.js');
const { API, ApiClient } = await import('../assets/js/api.js');
const { DashboardView } = await import('../assets/js/dashboard.js');

function makeContainer() {
  const listeners = new Map();
  return {
    innerHTML: '',
    querySelector(sel) {
      if (sel === '#dashboard-retry-btn' && this.innerHTML.includes('id="dashboard-retry-btn"')) {
        return {
          addEventListener: (ev, fn) => listeners.set(`${sel}:${ev}`, fn),
        };
      }
      return null;
    },
    querySelectorAll: () => [],
    listeners,
  };
}

function flushMicrotasks() {
  return new Promise(resolve => setImmediate(resolve));
}

test('DEP-08.1: authoritative PAYMENT_STATUS constants distinguish Paid, Partially Paid, Unpaid, and Cancelled', () => {
  localStorage.clear();
  Storage.init();
  assert.equal(PAYMENT_STATUS.PAID, 'Paid');
  assert.equal(PAYMENT_STATUS.PARTIALLY_PAID, 'Partially Paid');
  assert.equal(PAYMENT_STATUS.UNPAID, 'Unpaid');
  assert.equal(PAYMENT_STATUS.CANCELLED, 'Cancelled');

  Storage.set(Storage.KEYS.SESSION, { id: 'usr-1', role: 'ADMIN', is_superuser: true, fullName: 'Super Admin', email: 'super@test.com' });
  Storage.set(Storage.KEYS.CLASSES, [{ id: 'cls-1', name: 'Grade 1', academicYear: '2026-2027' }]);
  Storage.set(Storage.KEYS.STUDENTS, [
    { id: 's-paid', fullName: 'Paid Student', classId: 'cls-1' },
    { id: 's-part', fullName: 'Partial Student', classId: 'cls-1' },
    { id: 's-unpd', fullName: 'Unpaid Student', classId: 'cls-1' },
    { id: 's-canc', fullName: 'Cancelled Student', classId: 'cls-1' },
  ]);
  Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, []);
  Storage.set(Storage.KEYS.INVOICES, [
    { id: 'i1', student: 's-paid', month: '2026-10', total_amount_due: '100.00', total_amount_paid: '100.00', status: 'Paid' },
    { id: 'i2', student: 's-part', month: '2026-10', total_amount_due: '100.00', total_amount_paid: '35.00', status: 'Partially Paid' },
    { id: 'i3', student: 's-unpd', month: '2026-10', total_amount_due: '100.00', total_amount_paid: '0.00', status: 'Unpaid' },
    { id: 'i4', student: 's-canc', month: '2026-10', total_amount_due: '100.00', total_amount_paid: '0.00', status: 'Cancelled' },
  ]);
  Storage.set(Storage.KEYS.PAYMENTS, []);

  const ledger = Data.getStudentFeeLedger('2026-10');
  const byId = Object.fromEntries(ledger.map(r => [r.studentId, r]));
  assert.equal(byId['s-paid'].status, 'Paid');
  assert.equal(byId['s-part'].status, 'Partially Paid');
  assert.equal(byId['s-part'].outstandingBalance, 65);
  assert.equal(byId['s-unpd'].status, 'Unpaid');
  assert.equal(byId['s-unpd'].outstandingBalance, 100);
  assert.equal(byId['s-canc'].status, 'Fee Structure Not Configured');
  assert.equal(byId['s-canc'].totalDue, 0);
});

test('DEP-08.4: DashboardView distinguishes loading, API error, zero balance, and no-permission without fabricated $0.00', async () => {
  localStorage.clear();
  Storage.init();
  const originalMetrics = API.dashboard.metrics;
  const originalGetUser = Auth.getCurrentUser;

  try {
    const restrictedAdmin = {
      id: 'adm-restricted',
      role: 'ADMIN',
      fullName: 'Registrar Admin',
      email: 'registrar@test.com',
      permissions: {
        students: { view: true },
        attendance: { view: true },
        payments: { view: false },
        fees: { view: false },
        income: { view: false },
        expenses: { view: false },
      },
    };
    Auth.getCurrentUser = () => restrictedAdmin;

    // 1. Loading state
    let resolvePending;
    API.dashboard.metrics = () => new Promise(res => { resolvePending = res; });
    const container = makeContainer();
    DashboardView.render(container);
    assert.ok(container.innerHTML.includes('data-dashboard-state="loading"'));

    // Resolve with restricted payload (no financial values)
    resolvePending({
      totalStudents: 12,
      totalTeachers: 3,
      totalClasses: 2,
      attendancePercentage: 90,
      attendanceToday: { present: 9, absent: 1, excused: 0, total: 10 },
      classDistribution: [],
      recentStudents: [],
      financialPermissions: { payments: false, fees: false, income: false, expenses: false },
    });
    await flushMicrotasks();

    // No permission cards MUST NOT show $0.00
    assert.ok(container.innerHTML.includes('data-kpi-module="payments" data-kpi-state="no-permission"'));
    assert.ok(container.innerHTML.includes('data-kpi-module="fees" data-kpi-state="no-permission"'));
    assert.ok(!container.innerHTML.includes('$0.00'), 'Unauthorized admin must NOT see fabricated $0.00');
    assert.ok(container.innerHTML.includes('No permission'));

    // 2. Authorized zero-balance user DOES see $0.00 and data-kpi-state="zero"
    const fullAdmin = {
      id: 'adm-full',
      role: 'ADMIN',
      is_superuser: true,
      fullName: 'Full Admin',
      email: 'full@test.com',
    };
    Auth.getCurrentUser = () => fullAdmin;
    API.dashboard.metrics = () => Promise.resolve({
      totalStudents: 12,
      totalTeachers: 3,
      totalClasses: 2,
      attendancePercentage: 0,
      attendanceToday: { present: 0, absent: 0, excused: 0, total: 0 },
      classDistribution: [],
      recentStudents: [],
      financialPermissions: { payments: true, fees: true, income: true, expenses: true },
      monthlyFeesCollected: 0,
      outstandingFees: 0,
      totalFeeObligation: 0,
      otherIncome: 0,
      totalExpenses: 0,
      netBalance: 0,
      recentTransactions: [],
    });
    DashboardView.render(container);
    await flushMicrotasks();
    assert.ok(container.innerHTML.includes('data-kpi-module="payments" data-kpi-state="zero"'));
    assert.ok(container.innerHTML.includes('data-kpi-module="fees" data-kpi-state="zero"'));
    assert.ok(container.innerHTML.includes('$0.00'));
    assert.ok(container.innerHTML.includes('Zero balance'));

    // 3. API error state — no fabricated $0.00
    API.dashboard.metrics = () => Promise.reject(new Error('Network down'));
    DashboardView.render(container);
    await flushMicrotasks();
    assert.ok(container.innerHTML.includes('data-dashboard-state="error"'));
    assert.ok(!container.innerHTML.includes('$0.00'));
  } finally {
    API.dashboard.metrics = originalMetrics;
    Auth.getCurrentUser = originalGetUser;
  }
});

test('DEP-08.4: partial finance permission sets render only authorized KPI cards', async () => {
  localStorage.clear();
  Storage.init();
  const originalMetrics = API.dashboard.metrics;
  const originalGetUser = Auth.getCurrentUser;

  try {
    const partialAdmin = {
      id: 'adm-partial',
      role: 'ADMIN',
      fullName: 'Partial Finance Admin',
      email: 'partial@test.com',
      permissions: {
        payments: { view: true },
        fees: { view: false },
        income: { view: true },
        expenses: { view: false },
      },
    };
    Auth.getCurrentUser = () => partialAdmin;
    API.dashboard.metrics = () => Promise.resolve({
      totalStudents: 5,
      totalTeachers: 2,
      totalClasses: 1,
      attendancePercentage: 100,
      attendanceToday: { present: 5, absent: 0, excused: 0, total: 5 },
      classDistribution: [],
      recentStudents: [],
      financialPermissions: { payments: true, fees: false, income: true, expenses: false },
      monthlyFeesCollected: 123.45,
      otherIncome: 88.90,
      recentTransactions: [
        { id: 't1', studentId: 's1', feeCategory: 'Monthly Fee', paymentMethod: 'Cash', amountPaid: 123.45, paymentDate: '2026-10-15' },
      ],
    });

    const container = makeContainer();
    DashboardView.render(container);
    await flushMicrotasks();

    assert.ok(container.innerHTML.includes('123.45'), 'Authorized payments KPI rendered');
    assert.ok(container.innerHTML.includes('88.90'), 'Authorized income KPI rendered');
    assert.ok(container.innerHTML.includes('data-kpi-module="payments" data-kpi-state="authorized"'));
    assert.ok(container.innerHTML.includes('data-kpi-module="income" data-kpi-state="authorized"'));
    assert.ok(container.innerHTML.includes('data-kpi-module="fees" data-kpi-state="no-permission"'));
    assert.ok(!container.innerHTML.includes('data-kpi-module="expenses"'), 'Unauthorized expenses card withheld');
    assert.ok(!container.innerHTML.includes('data-kpi-module="net-balance"'), 'Unauthorized net balance withheld');
  } finally {
    API.dashboard.metrics = originalMetrics;
    Auth.getCurrentUser = originalGetUser;
  }
});

test('DEP-08.4: cache isolation clears financial data on logout, permission revocation, and role switch', async () => {
  localStorage.clear();
  Storage.init();
  const originalAuthLogout = API.auth.logout;
  const originalGetCurrentUser = API.auth.getCurrentUser;
  const originalClientGet = ApiClient.get;

  try {
    // Seed cached admin financial data
    Storage.set(Storage.KEYS.PAYMENTS, [{ id: 'p1', amountPaid: 500, syncStatus: 'CONFIRMED' }]);
    Storage.set(Storage.KEYS.INVOICES, [{ id: 'inv1', total_amount_due: '500.00' }]);
    Storage.set(Storage.KEYS.INCOMES, [{ id: 'inc1', amount: 300 }]);
    Storage.set(Storage.KEYS.EXPENSES, [{ id: 'exp1', amount: 150 }]);
    Storage.set(Storage.KEYS.FINANCIAL_OVERVIEW, {
      data: { student_fee_collections: '500.00', other_income: '300.00', total_expenses: '150.00', net_balance: '650.00' },
      userId: 'adm-1',
      permissionsSignature: 'adm-1|ADMIN|payments:1|fees:1|income:1|expenses:1',
    });

    // 1. Logout wipes all financial caches
    API.auth.logout = () => Promise.resolve({});
    await Auth.logout();
    assert.equal(Storage.get(Storage.KEYS.PAYMENTS, null), null);
    assert.equal(Storage.get(Storage.KEYS.INVOICES, null), null);
    assert.equal(Storage.get(Storage.KEYS.INCOMES, null), null);
    assert.equal(Storage.get(Storage.KEYS.EXPENSES, null), null);
    assert.equal(Storage.get(Storage.KEYS.FINANCIAL_OVERVIEW, null), null);

    // 2. Permission revocation via Auth.refreshCurrentUser prunes newly-unauthorized modules
    Storage.set(Storage.KEYS.SESSION, {
      id: 'adm-2',
      role: 'ADMIN',
      permissions: { payments: { view: true }, fees: { view: true }, income: { view: true }, expenses: { view: true } },
    });
    Storage.set(Storage.KEYS.PAYMENTS, [{ id: 'p2', amountPaid: 200, syncStatus: 'CONFIRMED' }]);
    Storage.set(Storage.KEYS.INCOMES, [{ id: 'inc2', amount: 900 }]);
    Storage.set(Storage.KEYS.EXPENSES, [{ id: 'exp2', amount: 100 }]);
    Storage.set(Storage.KEYS.FINANCIAL_OVERVIEW, {
      data: { student_fee_collections: '200.00', other_income: '900.00', total_expenses: '100.00', net_balance: '1000.00' },
      userId: 'adm-2',
      permissionsSignature: 'adm-2|ADMIN|payments:1|fees:1|income:1|expenses:1',
    });

    API.auth.getCurrentUser = () => Promise.resolve({
      id: 'adm-2',
      full_name: 'Downgraded Admin',
      email: 'adm2@test.com',
      role: 'ADMIN',
      status: 'Active',
      effective_permissions: {
        payments: { view: true },
        fees: { view: false },
        income: { view: false },
        expenses: { view: false },
      },
    });
    await Auth.refreshCurrentUser();

    assert.equal(Storage.get(Storage.KEYS.INCOMES, null), null, 'Revoked income cache cleared');
    assert.equal(Storage.get(Storage.KEYS.EXPENSES, null), null, 'Revoked expenses cache cleared');
    assert.equal(Storage.get(Storage.KEYS.FINANCIAL_OVERVIEW, null), null, 'Stale overview cache cleared after permission change');
    assert.ok(Array.isArray(Storage.get(Storage.KEYS.PAYMENTS, null)), 'Still-authorized payments cache preserved');

    // Local overview must not leak revoked modules
    const localOverview = Data.getFinancialOverview();
    assert.equal(localOverview.studentFeeCollections, 200);
    assert.equal(localOverview.otherIncome, undefined);
    assert.equal(localOverview.totalExpenses, undefined);
    assert.equal(localOverview.netBalance, undefined);

    // 3. TEACHER session cannot read cached financial data & syncFromBackend clears it
    Storage.set(Storage.KEYS.PAYMENTS, [{ id: 'p3', amountPaid: 999, syncStatus: 'CONFIRMED' }]);
    Storage.set(Storage.KEYS.SESSION, { id: 'tch-1', role: 'TEACHER', fullName: 'Teacher', email: 't@test.com' });
    ApiClient.setAccessToken('tok');
    ApiClient.get = () => Promise.resolve({ results: [] });
    await Data.syncFromBackend(['financial-summary']);
    assert.equal(Storage.get(Storage.KEYS.PAYMENTS, null), null, 'Teacher sync purges stale admin payments cache');
    assert.deepEqual(Data.getFinancialOverview(), {});
    const teacherLocalMetrics = Data.getDashboardMetrics();
    assert.equal(teacherLocalMetrics.monthlyFeesCollected, undefined);
    assert.equal(teacherLocalMetrics.outstandingFees, undefined);
    assert.equal(teacherLocalMetrics.recentTransactions, undefined);
  } finally {
    API.auth.logout = originalAuthLogout;
    API.auth.getCurrentUser = originalGetCurrentUser;
    ApiClient.get = originalClientGet;
  }
});

test('DEP-08.4: stale async dashboard metrics response is discarded if session switches to TEACHER', async () => {
  localStorage.clear();
  Storage.init();
  const originalMetrics = API.dashboard.metrics;
  const originalGetUser = Auth.getCurrentUser;

  try {
    let activeUser = { id: 'adm-race', role: 'ADMIN', is_superuser: true, fullName: 'Admin', email: 'a@test.com' };
    Auth.getCurrentUser = () => activeUser;

    let resolveAdminMetrics;
    API.dashboard.metrics = () => new Promise(res => { resolveAdminMetrics = res; });
    const container = makeContainer();
    DashboardView.render(container);

    // User switches to TEACHER before the Admin API request resolves
    activeUser = { id: 'tch-race', role: 'TEACHER', fullName: 'Teacher', email: 't@test.com' };
    resolveAdminMetrics({
      totalStudents: 50,
      totalTeachers: 5,
      totalClasses: 3,
      attendancePercentage: 80,
      attendanceToday: { present: 40, absent: 10, excused: 0, total: 50 },
      classDistribution: [],
      recentStudents: [],
      financialPermissions: { payments: true, fees: true, income: true, expenses: true },
      monthlyFeesCollected: 9999.99,
      outstandingFees: 1234.56,
      totalFeeObligation: 11234.55,
      recentTransactions: [],
    });
    await flushMicrotasks();

    assert.ok(!container.innerHTML.includes('9999.99'), 'Stale admin response must NOT render after session switched to teacher');
  } finally {
    API.dashboard.metrics = originalMetrics;
    Auth.getCurrentUser = originalGetUser;
  }
});
