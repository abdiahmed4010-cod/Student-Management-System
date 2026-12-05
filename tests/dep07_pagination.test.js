import test from 'node:test';
import assert from 'node:assert/strict';

const store = new Map();
globalThis.localStorage = {
  getItem: key => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
  removeItem: key => store.delete(key),
  clear: () => store.clear(),
};

globalThis.window = {
  location: { hash: '#students', href: 'https://school.example.test/#students' },
  atob: value => Buffer.from(value, 'base64').toString('binary'),
  btoa: value => Buffer.from(value, 'binary').toString('base64'),
  addEventListener() {},
  dispatchEvent() { return true; },
};

const [{ Data }, { Storage }, { ApiClient, API }] = await Promise.all([
  import('../assets/js/data.js'),
  import('../assets/js/storage.js'),
  import('../assets/js/api.js'),
]);

test('DEP-07: Data.syncFromBackend follows DRF multi-page pagination without truncating records', async () => {
  store.clear();
  ApiClient.setTokens('access-dep07', 'refresh-dep07');
  Storage.set(Storage.KEYS.SESSION, {
    id: 'usr-admin-1',
    fullName: 'Admin',
    email: 'admin@alimaama.edu',
    role: 'ADMIN',
    is_superuser: true,
    status: 'Active',
  });

  const origStudentsList = API.students.list;
  const origApiGet = ApiClient.get;
  const requestedPages = [];

  API.students.list = async () => ({
    count: 3,
    next: 'https://school.example.test/api/v1/students/?page=2&page_size=2',
    previous: null,
    results: [
      { id: 'st-1', admission_number: 'STD-2026-001', full_name: 'Student One', classroom: 'cls-1' },
      { id: 'st-2', admission_number: 'STD-2026-002', full_name: 'Student Two', classroom: 'cls-1' },
    ],
  });

  ApiClient.get = async (endpoint) => {
    requestedPages.push(endpoint);
    if (endpoint === '/students/?page=2&page_size=2') {
      return {
        count: 3,
        next: null,
        previous: 'https://school.example.test/api/v1/students/?page=1&page_size=2',
        results: [
          { id: 'st-3', admission_number: 'STD-2026-003', full_name: 'Student Three', classroom: 'cls-1' },
        ],
      };
    }
    throw new Error(`Unexpected endpoint: ${endpoint}`);
  };

  try {
    const ok = await Data.syncFromBackend(['students']);
    assert.equal(ok, true);
    assert.deepEqual(requestedPages, ['/students/?page=2&page_size=2']);
    const cached = Data.getStudents();
    assert.equal(cached.length, 3, 'all records across pages must be preserved without silent truncation');
    assert.deepEqual(cached.map(s => s.id), ['st-1', 'st-2', 'st-3']);
  } finally {
    API.students.list = origStudentsList;
    ApiClient.get = origApiGet;
  }
});

test('DEP-07: _collectPaginatedList supports plain arrays, single-page envelopes, and stops duplicate next loops', async () => {
  const plain = await Data._collectPaginatedList(async () => [{ id: 'a' }, { id: 'b' }]);
  assert.equal(plain.length, 2);

  const single = await Data._collectPaginatedList(async () => ({
    count: 1,
    next: null,
    previous: null,
    results: [{ id: 'single-1' }],
  }));
  assert.deepEqual(single, [{ id: 'single-1' }]);

  const origApiGet = ApiClient.get;
  let calls = 0;
  ApiClient.get = async () => {
    calls++;
    return {
      count: 2,
      next: 'https://school.example.test/api/v1/students/?page=2',
      previous: null,
      results: [{ id: 'loop-item' }],
    };
  };
  try {
    const guarded = await Data._collectPaginatedList(async () => ({
      count: 2,
      next: 'https://school.example.test/api/v1/students/?page=2',
      previous: null,
      results: [{ id: 'first-item' }],
    }));
    assert.equal(calls, 1, 'duplicate next URL must terminate loop safely');
    assert.equal(guarded.length, 2);
  } finally {
    ApiClient.get = origApiGet;
  }
});
