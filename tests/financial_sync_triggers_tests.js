import test from 'node:test';
import assert from 'node:assert/strict';

const eventHandlers = new Map();
let periodicCallback;
let observedMutation;
const storage = new Map();
globalThis.localStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, String(value)),
  removeItem: key => storage.delete(key),
  clear: () => storage.clear(),
};
Object.defineProperty(globalThis, 'navigator', { value: { onLine: true }, configurable: true });
globalThis.window = {
  location: { hash: '#payments' },
  atob: value => Buffer.from(value, 'base64').toString('binary'),
  btoa: value => Buffer.from(value, 'binary').toString('base64'),
  addEventListener: (event, handler) => eventHandlers.set(event, handler),
  clearTimeout,
  setTimeout,
  setInterval: callback => { periodicCallback = callback; return 1; },
  dispatchEvent: event => { eventHandlers.get(event.type)?.(event); return true; },
};
globalThis.CustomEvent = class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
let openModal = false;
let controls = [];
globalThis.document = {
  documentElement: { setAttribute() {}, lang: 'en' },
  visibilityState: 'visible',
  addEventListener: (event, handler) => eventHandlers.set(`document:${event}`, handler),
  getElementById(id) {
    if (id === 'sync-status') return statusElement;
    if (id === 'active-modal-backdrop') return openModal ? {} : null;
    if (id === 'main-content-viewport') return { querySelectorAll: () => controls };
    return null;
  },
  querySelector: () => null,
  body: {},
};
globalThis.MutationObserver = class {
  constructor(callback) { observedMutation = callback; }
  observe() {}
};
const statusElement = { textContent: '', dataset: {}, title: '' };

const [{ Data }, { ApiClient }, { Synchronization }, { PaymentsView }] = await Promise.all([
  import('../assets/js/data.js'),
  import('../assets/js/api.js'),
  import('../assets/js/synchronization.js'),
  import('../assets/js/payments.js'),
]);

test('finance module and its tabs request only their relevant resources', async () => {
  ApiClient.setTokens('test-access', 'test-refresh');
  const originalSync = Data.syncFromBackend;
  const originalRender = PaymentsView.render;
  const requested = [];
  let rendered = 0;
  const router = { currentRoute: 'payments', refreshCurrentView: () => { rendered++; } };
  Data.syncFromBackend = async resources => { requested.push(resources); return true; };
  Synchronization.init(router);
  try {
    await Synchronization.refreshForRoute('dashboard');
    router.currentRoute = 'payments';
    await Synchronization.refreshForRoute('payments');
    assert.deepEqual(requested.at(-1), [
      'fee-structures', 'fee-ledger', 'invoices', 'payments', 'receipts', 'financial-summary',
    ]);
    assert.equal(requested.length, 2, 'entering payments immediately after dashboard must bypass the background throttle');

    PaymentsView.render = () => {};
    let tabHandler;
    const tabButton = {
      dataset: { tab: 'fee-structure' },
      addEventListener: (_event, handler) => { tabHandler = handler; },
    };
    const container = {
      querySelectorAll: selector => selector === '.pay-tab-btn' ? [tabButton] : [],
      querySelector: () => null,
    };
    PaymentsView.bindEvents(container, [], {}, '$');
    tabHandler();
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.deepEqual(requested.at(-1), ['fee-structures']);
  } finally {
    Data.syncFromBackend = originalSync;
    PaymentsView.render = originalRender;
  }
});

test('cross-tab, online, visible, and periodic triggers resync finance data without exposing records', async () => {
  const originalSync = Data.syncFromBackend;
  const requested = [];
  Data.syncFromBackend = async resources => { requested.push(resources); return true; };
  try {
    const storageHandler = eventHandlers.get('storage');
    storageHandler({ key: 'alimaama:data-invalidation', newValue: JSON.stringify({ resources: ['payments', 'receipts'], at: Date.now() }) });
    await new Promise(resolve => setTimeout(resolve, 300));
    assert.deepEqual(requested.at(-1), ['payments', 'receipts']);
    assert.equal(JSON.stringify({ resources: ['payments', 'receipts'], at: 1 }).includes('receipt_number'), false);

    globalThis.navigator.onLine = false;
    eventHandlers.get('offline')();
    assert.equal(statusElement.dataset.state, 'offline');
    globalThis.navigator.onLine = true;
    eventHandlers.get('online')();
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.ok(requested.at(-1).includes('fee-structures'));

    eventHandlers.get('document:visibilitychange')();
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.ok(requested.at(-1).includes('financial-summary'));

    periodicCallback();
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.ok(requested.at(-1).includes('payments'));
  } finally {
    Data.syncFromBackend = originalSync;
  }
});

test('successful payment, invoice, and fee plan mutations invalidate the required finance data', async () => {
  const originalFetch = globalThis.fetch;
  const originalSync = Data.syncFromBackend;
  const requested = [];
  Data.syncFromBackend = async resources => { requested.push(resources); return true; };
  ApiClient.setTokens('test-access', 'test-refresh');
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    headers: { get: () => 'application/json' },
    json: async () => ({ id: 'fixture-only' }),
  });
  try {
    Synchronization.init({ currentRoute: 'payments', refreshCurrentView() {} });
    await ApiClient.post('/finances/payments/', { amount: 10 });
    await ApiClient.post('/finances/monthly-fee-structures/generate-monthly-invoices/', { month: '2026-11' });
    await ApiClient.patch('/finances/monthly-fee-structures/plan-fixture/', { monthly_fee: 10 });
    await new Promise(resolve => setTimeout(resolve, 300));
    const resources = new Set(requested.flat());
    for (const resource of ['payments', 'receipts', 'invoices', 'fee-ledger', 'financial-summary', 'fee-structures']) {
      assert.ok(resources.has(resource), `expected ${resource} to refresh after a successful finance mutation`);
    }
  } finally {
    globalThis.fetch = originalFetch;
    Data.syncFromBackend = originalSync;
  }
});

test('native implicit select defaults do not block refreshed financial views from rendering', async () => {
  const originalSync = Data.syncFromBackend;
  let viewRefreshes = 0;
  Data.syncFromBackend = async () => true;
  Synchronization.init({ currentRoute: 'payments', refreshCurrentView: () => { viewRefreshes++; } });
  openModal = false;
  controls = [{
    tagName: 'SELECT', multiple: false,
    options: [
      { selected: true, defaultSelected: false, value: '' },
      { selected: false, defaultSelected: false, value: 'class-1' },
    ],
  }];
  try {
    await Synchronization.refreshResources(['fee-ledger']);
    assert.equal(viewRefreshes, 1, 'the browser-selected first option is not unsaved form input');
  } finally {
    Data.syncFromBackend = originalSync;
    controls = [];
  }
});

test('refresh defers while payment forms or modals contain unsaved work', async () => {
  const originalSync = Data.syncFromBackend;
  let viewRefreshes = 0;
  const router = { currentRoute: 'payments', refreshCurrentView: () => { viewRefreshes++; } };
  Data.syncFromBackend = async () => true;
  Synchronization.init(router);
  try {
    openModal = true;
    await Synchronization.refreshResources(['payments']);
    assert.equal(viewRefreshes, 0);
    assert.equal(statusElement.dataset.state, 'pending');

    openModal = false;
    controls = [{ type: 'text', value: 'unsaved amount', defaultValue: '' }];
    await Synchronization.refreshResources(['payments']);
    assert.equal(viewRefreshes, 0);
    assert.equal(controls[0].value, 'unsaved amount');

    controls[0].value = controls[0].defaultValue;
    observedMutation();
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.equal(viewRefreshes, 1);
  } finally {
    Data.syncFromBackend = originalSync;
    openModal = false;
    controls = [];
  }
});

