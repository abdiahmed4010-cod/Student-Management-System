import test from 'node:test';
import assert from 'node:assert/strict';

const store = new Map();
globalThis.localStorage = {
  getItem: key => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
  removeItem: key => store.delete(key),
  clear: () => store.clear(),
};

const domElements = new Map();
class MiniElement {
  constructor(id = '') {
    this.id = id;
    this.innerHTML = '';
    this.textContent = '';
    this.disabled = false;
    this.listeners = {};
    this.classes = new Set();
    this.classList = {
      add: (...cls) => cls.forEach(c => this.classes.add(c)),
      remove: (...cls) => cls.forEach(c => this.classes.delete(c)),
      contains: c => this.classes.has(c),
    };
  }
  addEventListener(evt, fn) {
    this.listeners[evt] ||= [];
    this.listeners[evt].push(fn);
  }
  querySelector(sel) {
    if (sel === 'button[type="submit"]') return domElements.get(`${this.id}::submit`) || null;
    return null;
  }
  querySelectorAll() {
    return [];
  }
}

globalThis.window = {
  location: { hash: '#payments', href: 'http://localhost/#payments' },
  atob: value => Buffer.from(value, 'base64').toString('binary'),
  btoa: value => Buffer.from(value, 'binary').toString('base64'),
  addEventListener() {},
  dispatchEvent() { return true; },
  setTimeout,
  clearTimeout,
};
globalThis.CustomEvent = class {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail;
  }
};
globalThis.document = {
  documentElement: { setAttribute() {}, lang: 'en' },
  body: { style: {} },
  getElementById: id => domElements.get(id) || null,
  querySelector: () => null,
};
globalThis.FormData = class {
  constructor(form) {
    this._fields = form._fields || {};
  }
  get(key) {
    return this._fields[key] ?? '';
  }
};

const [{ Data }, { Storage }, { ApiClient, API, ApiError }, { Auth }, { Components }, { PaymentsView }, { Permissions }, { Router }, { SettingsView }] = await Promise.all([
  import('../assets/js/data.js'),
  import('../assets/js/storage.js'),
  import('../assets/js/api.js'),
  import('../assets/js/auth.js'),
  import('../assets/js/components.js'),
  import('../assets/js/payments.js'),
  import('../assets/js/permissions.js'),
  import('../assets/js/router.js'),
  import('../assets/js/settings.js'),
]);

function setupAdminSession() {
  store.clear();
  ApiClient.setTokens('access-token-123', 'refresh-token-123');
  Storage.set(Storage.KEYS.SESSION, {
    id: 'usr-admin-1',
    fullName: 'School Bursar',
    email: 'bursar@alimaama.edu',
    role: 'ADMIN',
    is_superuser: true,
    status: 'Active',
  });
  Storage.set(Storage.KEYS.INCOMES, []);
  Storage.set(Storage.KEYS.EXPENSES, []);
}

// =========================================================================
// DEP-04: Backend-Persisted Income & Expense CRUD + Sync Safety
// =========================================================================

test('DEP-04: Income and Expense create/update/delete persist through backend API and update cache only after confirmation', async () => {
  setupAdminSession();
  const calls = [];
  const origIncomes = { ...API.finances.incomes };
  const origExpenses = { ...API.finances.expenses };

  API.finances.incomes.create = async payload => {
    calls.push(['incomes.create', payload]);
    return { id: 'inc-uuid-1', ...payload, recorded_by_name: 'School Bursar', created_at: '2026-12-01T10:00:00Z' };
  };
  API.finances.incomes.update = async (id, payload) => {
    calls.push(['incomes.update', id, payload]);
    return { id, ...payload, updated_at: '2026-12-01T11:00:00Z' };
  };
  API.finances.incomes.delete = async id => {
    calls.push(['incomes.delete', id]);
    return null;
  };
  API.finances.expenses.create = async payload => {
    calls.push(['expenses.create', payload]);
    return { id: 'exp-uuid-1', ...payload, recorded_by_name: 'School Bursar', created_at: '2026-12-01T10:00:00Z' };
  };
  API.finances.expenses.update = async (id, payload) => {
    calls.push(['expenses.update', id, payload]);
    return { id, ...payload, updated_at: '2026-12-01T11:00:00Z' };
  };
  API.finances.expenses.delete = async id => {
    calls.push(['expenses.delete', id]);
    return null;
  };

  try {
    const createdInc = await Data.addIncome({
      title: 'Community Waqf Grant',
      category: 'Grants & Waqf',
      amount: '250.5',
      paymentMethod: 'ZAAD',
      date: '2026-12-01',
      referenceNumber: 'INC-2026-01',
      notes: 'Verified donation',
    });
    assert.equal(createdInc.id, 'inc-uuid-1');
    assert.equal(createdInc.amount, 250.5);
    assert.equal(calls[0][0], 'incomes.create');
    assert.equal(calls[0][1].payment_method, 'ZAAD');
    assert.equal(calls[0][1].reference_number, 'INC-2026-01');
    assert.equal(Data.getIncomes().length, 1);

    const updatedInc = await Data.updateIncome('inc-uuid-1', {
      title: 'Community Waqf Grant Updated',
      category: 'Grants & Waqf',
      amount: '300',
      paymentMethod: 'Cash',
      date: '2026-12-01',
      referenceNumber: 'INC-2026-01',
    });
    assert.equal(updatedInc.title, 'Community Waqf Grant Updated');
    assert.equal(updatedInc.amount, 300);
    assert.equal(Data.getIncomes()[0].amount, 300);

    await Data.deleteIncome('inc-uuid-1');
    assert.equal(Data.getIncomes().length, 0);

    const createdExp = await Data.addExpense({
      title: 'Electricity Bill',
      category: 'Utilities',
      amount: '95.25',
      paymentMethod: 'eDahab',
      date: '2026-12-01',
      referenceNumber: 'EXP-2026-01',
    });
    assert.equal(createdExp.id, 'exp-uuid-1');
    assert.equal(Data.getExpenses().length, 1);

    const updatedExp = await Data.updateExpense('exp-uuid-1', {
      title: 'Electricity Bill Revised',
      category: 'Utilities',
      amount: '100',
      paymentMethod: 'eDahab',
      date: '2026-12-01',
      referenceNumber: 'EXP-2026-01',
    });
    assert.equal(updatedExp.amount, 100);

    await Data.deleteExpense('exp-uuid-1');
    assert.equal(Data.getExpenses().length, 0);
  } finally {
    Object.assign(API.finances.incomes, origIncomes);
    Object.assign(API.finances.expenses, origExpenses);
  }
});

test('DEP-04: Failed backend Income/Expense requests throw, preserve cache, and never produce false success toasts', async () => {
  setupAdminSession();
  Storage.set(Storage.KEYS.INCOMES, [
    { id: 'inc-existing', title: 'Existing Grant', category: 'Donations', amount: 100, paymentMethod: 'Cash', date: '2026-12-01', referenceNumber: 'INC-1' },
  ]);

  const origIncomes = { ...API.finances.incomes };
  const origOpenModal = Components.openModal;
  const origCloseModal = Components.closeModal;
  const origShowToast = Components.showToast;
  const origRender = PaymentsView.render;

  const toasts = [];
  let modalClosed = false;
  let rerendered = false;

  API.finances.incomes.create = async () => { throw new ApiError('Database write failed', 500); };
  API.finances.incomes.delete = async () => { throw new ApiError('Delete denied', 403); };
  Components.openModal = () => {};
  Components.closeModal = () => { modalClosed = true; };
  Components.showToast = (msg, type) => { toasts.push({ msg, type }); };
  PaymentsView.render = () => { rerendered = true; };

  try {
    // Direct Data.addIncome / deleteIncome must reject without mutating cache
    await assert.rejects(() => Data.addIncome({ title: 'Should Fail', amount: '50' }), /Database write failed/);
    assert.equal(Data.getIncomes().length, 1, 'failed create must not pollute localStorage cache');

    await assert.rejects(() => Data.deleteIncome('inc-existing'), /Delete denied/);
    assert.equal(Data.getIncomes().length, 1, 'failed delete must not remove existing cached record');

    // UI modal submit failure must show error toast, keep modal open, and never show success
    domElements.clear();
    const cancelBtn = new MiniElement('ie-modal-cancel');
    const formEl = new MiniElement('ie-form');
    const submitBtn = new MiniElement('ie-form::submit');
    submitBtn.textContent = 'Save Income Entry';
    formEl._fields = {
      title: 'Failing Entry',
      category: 'Donations',
      description: '',
      amount: '45',
      paymentMethod: 'Cash',
      date: '2026-12-01',
      referenceNumber: 'INC-FAIL',
      notes: '',
    };
    domElements.set('ie-modal-cancel', cancelBtn);
    domElements.set('ie-form', formEl);
    domElements.set('ie-form::submit', submitBtn);

    PaymentsView.openIncomeExpenseModal('income', null, {});
    await formEl.listeners.submit[0]({ preventDefault() {}, target: formEl });

    assert.equal(modalClosed, false, 'modal must stay open when backend save fails');
    assert.equal(rerendered, false, 'view must not re-render on failed save');
    assert.equal(submitBtn.disabled, false, 'submit button must re-enable after failure');
    assert.equal(toasts.some(t => t.type === 'success'), false, 'failed request must NEVER show success toast');
    assert.equal(toasts.some(t => t.type === 'error' && t.msg.includes('Database write failed')), true);
  } finally {
    Object.assign(API.finances.incomes, origIncomes);
    Components.openModal = origOpenModal;
    Components.closeModal = origCloseModal;
    Components.showToast = origShowToast;
    PaymentsView.render = origRender;
  }
});

test('DEP-04: Stale background sync cannot overwrite a newly backend-persisted income record', async () => {
  setupAdminSession();
  const origOverview = API.finances.overview;
  const origIncomes = { ...API.finances.incomes };
  const origExpenses = { ...API.finances.expenses };

  let releaseStaleList;
  const staleListPromise = new Promise(resolve => { releaseStaleList = resolve; });

  API.finances.overview = async () => ({ net_balance: 0 });
  API.finances.incomes.list = () => staleListPromise;
  API.finances.expenses.list = async () => [];
  API.finances.incomes.create = async payload => ({ id: 'inc-fresh-1', ...payload });

  try {
    // Start a slow background financial-summary sync BEFORE the write
    const syncPromise = Data.syncFromBackend(['financial-summary']);

    // Perform a confirmed backend income write while the older sync is in flight
    await Data.addIncome({
      title: 'Fresh Donation',
      category: 'Donations',
      amount: '150',
      paymentMethod: 'Cash',
      date: '2026-12-02',
      referenceNumber: 'INC-FRESH-1',
    });

    // Now the stale sync resolves with an empty list from before the write
    releaseStaleList([]);
    await syncPromise;

    assert.equal(Data.getIncomes().length, 1, 'stale sync must not erase newly saved income');
    assert.equal(Data.getIncomes()[0].id, 'inc-fresh-1');
  } finally {
    API.finances.overview = origOverview;
    Object.assign(API.finances.incomes, origIncomes);
    Object.assign(API.finances.expenses, origExpenses);
  }
});

// =========================================================================
// DEP-05: Password Management (Backend Change Password & Disabled Reset)
// =========================================================================

test('DEP-05: Auth.changePassword calls backend endpoint, never touches localStorage passwords, and propagates errors', async () => {
  setupAdminSession();
  const origChange = API.auth.changePassword;
  const calls = [];

  API.auth.changePassword = async (cur, next, conf) => {
    calls.push({ cur, next, conf });
    if (cur !== 'OldValidPass!2026') {
      throw new ApiError('currentPassword: Current password is incorrect.', 400);
    }
    return { success: true, detail: 'Password updated successfully.' };
  };

  try {
    const badRes = await Auth.changePassword('WrongPass', 'NewStrongPass!2027', 'NewStrongPass!2027');
    assert.equal(badRes.success, false);
    assert.match(badRes.error, /incorrect/i);

    const okRes = await Auth.changePassword('OldValidPass!2026', 'NewStrongPass!2027', 'NewStrongPass!2027');
    assert.equal(okRes.success, true);
    assert.equal(calls.length, 2);

    // Ensure no plaintext password was stored anywhere in localStorage
    const serializedStore = JSON.stringify([...store.entries()]);
    assert.equal(serializedStore.includes('NewStrongPass!2027'), false);
    assert.equal(serializedStore.includes('OldValidPass!2026'), false);
  } finally {
    API.auth.changePassword = origChange;
  }
});

test('DEP-05: Self-service password reset routes strictly through backend API with no localStorage password/token fallback', async () => {
  setupAdminSession();
  Storage.set(Storage.KEYS.USERS, [{ id: 'u-1', email: 'staff@alimaama.edu', role: 'TEACHER' }]);

  const origReq = API.auth.requestPasswordReset;
  const origConfirm = API.auth.confirmPasswordReset;
  const called = [];
  API.auth.requestPasswordReset = async (email) => {
    called.push({ fn: 'request', email });
    return {
      success: true,
      detail: 'If an eligible account exists for this email, password reset instructions will be sent.',
    };
  };
  API.auth.confirmPasswordReset = async (uid, token, newPassword, confirmPassword) => {
    called.push({ fn: 'confirm', uid, token, newPassword, confirmPassword });
    const err = new Error('This password reset link is invalid or has expired.');
    err.status = 400;
    throw err;
  };

  try {
    assert.equal(typeof API.auth.requestPasswordReset, 'function');
    assert.equal(typeof API.auth.confirmPasswordReset, 'function');

    const reqRes = await Auth.requestPasswordReset('staff@alimaama.edu');
    assert.equal(reqRes.success, true);
    assert.match(reqRes.message, /If an eligible account exists/i);

    const resetRes = await Auth.confirmPasswordReset('uid-1', 'bad-token', 'HackedPass!2026', 'HackedPass!2026');
    assert.equal(resetRes.success, false);
    assert.match(resetRes.error, /invalid or has expired/i);

    const users = Storage.get(Storage.KEYS.USERS, []);
    assert.equal(users[0].password, undefined, 'password reset must never write plaintext passwords to localStorage');
    const dumped = JSON.stringify(
      Array.from({ length: localStorage.length }, (_, idx) => {
        const k = localStorage.key(idx);
        return [k, localStorage.getItem(k)];
      })
    );
    assert.equal(dumped.includes('HackedPass!2026'), false);
    assert.equal(dumped.includes('bad-token'), false);
  } finally {
    API.auth.requestPasswordReset = origReq;
    API.auth.confirmPasswordReset = origConfirm;
  }
});

test('DEP-05: Router.openChangePasswordModal awaits backend response and never shows false success on failure', async () => {
  setupAdminSession();
  const origChange = Auth.changePassword;
  const origOpenModal = Components.openModal;
  const origCloseModal = Components.closeModal;
  const origShowToast = Components.showToast;

  const toasts = [];
  let closed = false;
  Components.openModal = () => {};
  Components.closeModal = () => { closed = true; };
  Components.showToast = (msg, type) => { toasts.push({ msg, type }); };

  try {
    domElements.clear();
    const cancelBtn = new MiniElement('pass-cancel-btn');
    const formEl = new MiniElement('change-password-form');
    const errEl = new MiniElement('change-pass-error');
    const submitBtn = new MiniElement('change-pass-submit-btn');
    submitBtn.textContent = 'Update Password';
    errEl.classes.add('hidden');
    formEl._fields = {
      currentPassword: 'WrongPassword!1',
      newPassword: 'ValidNewPassword!2027',
      confirmPassword: 'ValidNewPassword!2027',
    };
    domElements.set('pass-cancel-btn', cancelBtn);
    domElements.set('change-password-form', formEl);
    domElements.set('change-pass-error', errEl);
    domElements.set('change-pass-submit-btn', submitBtn);

    Auth.changePassword = async () => ({ success: false, error: 'Current password is incorrect.' });
    Router.openChangePasswordModal({ email: 'bursar@alimaama.edu', role: 'ADMIN' });
    await formEl.listeners.submit[0]({ preventDefault() {}, target: formEl });

    assert.equal(closed, false, 'modal must stay open when change-password fails');
    assert.equal(toasts.length, 0, 'must not show success toast on failure');
    assert.equal(errEl.classList.contains('hidden'), false);
    assert.equal(errEl.textContent, 'Current password is incorrect.');
    assert.equal(submitBtn.disabled, false);

    // Now simulate backend success
    Auth.changePassword = async () => ({ success: true, message: 'Password updated successfully.' });
    await formEl.listeners.submit[0]({ preventDefault() {}, target: formEl });

    assert.equal(closed, true, 'modal closes on confirmed backend update');
    assert.equal(toasts.length, 1);
    assert.equal(toasts[0].type, 'success');
  } finally {
    Auth.changePassword = origChange;
    Components.openModal = origOpenModal;
    Components.closeModal = origCloseModal;
    Components.showToast = origShowToast;
  }
});

test('DEP-05: SettingsView password form routes through Auth.changePassword, keeps inputs on failure, and clears only on success', async () => {
  setupAdminSession();
  Storage.set(Storage.KEYS.USERS, [
    { id: 'usr-admin-1', email: 'bursar@alimaama.edu', fullName: 'School Bursar', role: 'ADMIN', is_superuser: true },
  ]);

  const origChange = Auth.changePassword;
  const origUpdateUser = Data.updateUser;
  const origShowToast = Components.showToast;

  const toasts = [];
  const updateUserPayloads = [];
  let resetCalled = 0;

  Components.showToast = (msg, type) => { toasts.push({ msg, type }); };
  Data.updateUser = async (id, payload) => {
    updateUserPayloads.push({ id, payload });
    return { id, ...payload };
  };

  try {
    const passForm = new MiniElement('settings-change-password-form');
    passForm.reset = () => { resetCalled++; };
    const errEl = new MiniElement('settings-change-pass-error');
    errEl.classes.add('hidden');
    const submitBtn = new MiniElement('settings-change-pass-submit-btn');
    submitBtn.textContent = 'Update Password';
    const curInput = { value: 'WrongCurrent!1' };
    const newInput = { value: 'NewSettingsPass!2027' };
    const confInput = { value: 'NewSettingsPass!2027' };
    const settingsForm = new MiniElement('settings-form');

    const selectorMap = {
      '#settings-form': settingsForm,
      '#settings-change-password-form': passForm,
      '#settings-change-pass-error': errEl,
      '#settings-change-pass-submit-btn': submitBtn,
      '#settings-current-password': curInput,
      '#settings-new-password': newInput,
      '#settings-confirm-password': confInput,
    };

    const container = {
      innerHTML: '',
      querySelector: sel => selectorMap[sel] || null,
      querySelectorAll: () => [],
    };

    SettingsView.render(container);

    // Verify rendered HTML separates dedicated password form from generic #settings-form
    assert.ok(container.innerHTML.includes('id="settings-change-password-form"'));
    assert.ok(container.innerHTML.includes('name="currentPassword"'));
    assert.ok(container.innerHTML.includes('name="newPassword"'));
    assert.ok(container.innerHTML.includes('name="confirmPassword"'));
    assert.equal(passForm.listeners.submit?.length, 1);

    // 1. Failed backend password change
    passForm._fields = {
      currentPassword: curInput.value,
      newPassword: newInput.value,
      confirmPassword: confInput.value,
    };
    const changeCalls = [];
    Auth.changePassword = async (cur, next, conf) => {
      changeCalls.push({ cur, next, conf });
      return { success: false, error: 'Current password is incorrect.' };
    };

    await passForm.listeners.submit[0]({ preventDefault() {}, target: passForm });

    assert.equal(changeCalls.length, 1);
    assert.equal(updateUserPayloads.length, 0, 'password change must never call Data.updateUser');
    assert.equal(errEl.classList.contains('hidden'), false, 'error box must be visible on failure');
    assert.equal(errEl.textContent, 'Current password is incorrect.');
    assert.equal(resetCalled, 0, 'password inputs must NOT be cleared on failure');
    assert.equal(newInput.value, 'NewSettingsPass!2027');
    assert.equal(submitBtn.disabled, false);
    assert.equal(toasts.some(t => t.type === 'success'), false, 'failed password change must never show success toast');

    // 2. Successful backend password change
    toasts.length = 0;
    curInput.value = 'ValidCurrent!2026';
    passForm._fields.currentPassword = curInput.value;
    Auth.changePassword = async () => ({ success: true, message: 'Password updated successfully.' });

    await passForm.listeners.submit[0]({ preventDefault() {}, target: passForm });

    assert.equal(resetCalled, 1, 'password form resets after confirmed HTTP success');
    assert.equal(curInput.value, '');
    assert.equal(newInput.value, '');
    assert.equal(confInput.value, '');
    assert.equal(toasts.length, 1);
    assert.equal(toasts[0].type, 'success');
    assert.equal(toasts[0].msg.includes('System preferences saved'), false);

    // Verify no plaintext password was stored in localStorage
    const serialized = JSON.stringify([...store.entries()]);
    assert.equal(serialized.includes('NewSettingsPass!2027'), false);
    assert.equal(serialized.includes('ValidCurrent!2026'), false);
  } finally {
    Auth.changePassword = origChange;
    Data.updateUser = origUpdateUser;
    Components.showToast = origShowToast;
  }
});

test('DEP-04: Bursar frontend permissions align with backend income and expenses modules without granting extra permissions', async () => {
  store.clear();
  ApiClient.setTokens('bursar-access', 'bursar-refresh');

  const bursarUser = {
    id: 'usr-bursar-1',
    fullName: 'Institution Bursar',
    email: 'bursar.rbac@alimaama.edu',
    role: 'ADMIN',
    is_superuser: false,
    status: 'Active',
    permissions: {
      fees: { view: true, add: true, edit: true, delete: false, import: false, print: true, export: true },
      payments: { view: true, add: true, edit: false, delete: false, import: false, print: true, export: true },
      income: { view: true, add: true, edit: true, delete: false, import: false, print: true, export: true },
      expenses: { view: true, add: true, edit: true, delete: false, import: false, print: true, export: true },
      reports: { view: true, add: false, edit: false, delete: false, import: false, print: true, export: true },
    },
  };

  Storage.set(Storage.KEYS.SESSION, bursarUser);
  Storage.set(Storage.KEYS.USERS, [bursarUser]);
  Storage.set(Storage.KEYS.INCOMES, [
    { id: 'inc-1', title: 'Waqf', category: 'Donations', amount: 100, paymentMethod: 'Cash', date: '2026-12-01', referenceNumber: 'INC-1' },
  ]);
  Storage.set(Storage.KEYS.EXPENSES, [
    { id: 'exp-1', title: 'Water', category: 'Utilities', amount: 40, paymentMethod: 'Cash', date: '2026-12-01', referenceNumber: 'EXP-1' },
  ]);

  // Existing payment permissions remain unchanged
  assert.equal(Permissions.hasPermission(bursarUser, 'payments', 'view'), true);
  assert.equal(Permissions.hasPermission(bursarUser, 'payments', 'add'), true);
  assert.equal(Permissions.hasPermission(bursarUser, 'payments', 'edit'), false);
  assert.equal(Permissions.hasPermission(bursarUser, 'payments', 'delete'), false);

  // Bursar has income/expenses add & edit, NOT delete
  assert.equal(Permissions.hasPermission(bursarUser, 'income', 'add'), true);
  assert.equal(Permissions.hasPermission(bursarUser, 'income', 'edit'), true);
  assert.equal(Permissions.hasPermission(bursarUser, 'income', 'delete'), false);
  assert.equal(Permissions.hasPermission(bursarUser, 'expenses', 'add'), true);
  assert.equal(Permissions.hasPermission(bursarUser, 'expenses', 'edit'), true);
  assert.equal(Permissions.hasPermission(bursarUser, 'expenses', 'delete'), false);

  const origIncomes = { ...API.finances.incomes };
  const origExpenses = { ...API.finances.expenses };
  let incomeDeleteCalled = false;
  let expenseDeleteCalled = false;

  API.finances.incomes.create = async payload => ({ id: 'inc-2', ...payload });
  API.finances.incomes.update = async (id, payload) => ({ id, ...payload });
  API.finances.incomes.delete = async () => { incomeDeleteCalled = true; };
  API.finances.expenses.create = async payload => ({ id: 'exp-2', ...payload });
  API.finances.expenses.update = async (id, payload) => ({ id, ...payload });
  API.finances.expenses.delete = async () => { expenseDeleteCalled = true; };

  try {
    // 1. Bursar CAN create and edit Income & Expenses
    const incAdded = await Data.addIncome({ title: 'Book Fair', amount: '75', referenceNumber: 'INC-2' });
    assert.equal(incAdded.id, 'inc-2');
    const incUpdated = await Data.updateIncome('inc-1', { title: 'Waqf Updated', amount: '120', referenceNumber: 'INC-1' });
    assert.equal(incUpdated.amount, 120);

    const expAdded = await Data.addExpense({ title: 'Chalk & Markers', amount: '25', referenceNumber: 'EXP-2' });
    assert.equal(expAdded.id, 'exp-2');
    const expUpdated = await Data.updateExpense('exp-1', { title: 'Water Updated', amount: '55', referenceNumber: 'EXP-1' });
    assert.equal(expUpdated.amount, 55);

    // 2. Bursar CANNOT delete Income or Expense (no delete permission granted)
    await assert.rejects(() => Data.deleteIncome('inc-1'), /Permission denied/i);
    await assert.rejects(() => Data.deleteExpense('exp-1'), /Permission denied/i);
    assert.equal(incomeDeleteCalled, false);
    assert.equal(expenseDeleteCalled, false);

    // 3. User WITHOUT income.edit / expenses.edit (even with payments.edit=true) CANNOT edit Income or Expense
    const restrictedAdmin = {
      id: 'usr-restricted-1',
      fullName: 'Payments Only Admin',
      email: 'payments.only@alimaama.edu',
      role: 'ADMIN',
      is_superuser: false,
      status: 'Active',
      permissions: {
        payments: { view: true, add: true, edit: true, delete: false },
        income: { view: true, add: false, edit: false, delete: false },
        expenses: { view: true, add: false, edit: false, delete: false },
      },
    };
    Storage.set(Storage.KEYS.SESSION, restrictedAdmin);
    Storage.set(Storage.KEYS.USERS, [restrictedAdmin]);

    await assert.rejects(() => Data.addIncome({ title: 'Denied', amount: '10' }), /Permission denied/i);
    await assert.rejects(() => Data.updateIncome('inc-1', { title: 'Denied', amount: '10' }), /Permission denied/i);
    await assert.rejects(() => Data.addExpense({ title: 'Denied', amount: '10' }), /Permission denied/i);
    await assert.rejects(() => Data.updateExpense('exp-1', { title: 'Denied', amount: '10' }), /Permission denied/i);

    // 4. PaymentsView Income & Expenses tab renders per-module row edit buttons accurately
    const splitHtml = PaymentsView.renderIncomeExpensesTab(
      { currencySymbol: '$' },
      '$',
      { canEditIncome: true, canDeleteIncome: false, canEditExpense: false, canDeleteExpense: false }
    );
    assert.ok(splitHtml.includes('class="edit-ie-btn'), 'income row renders edit button when canEditIncome is true');
    assert.ok(splitHtml.includes('data-type="income" data-id="inc-1"'));
    assert.equal(splitHtml.includes('data-type="expense" data-id="exp-1"'), false, 'expense row must NOT render edit button when canEditExpense is false');
    assert.equal(splitHtml.includes('delete-ie-btn'), false, 'delete buttons must remain hidden when delete permissions are false');
  } finally {
    Object.assign(API.finances.incomes, origIncomes);
    Object.assign(API.finances.expenses, origExpenses);
  }
});
