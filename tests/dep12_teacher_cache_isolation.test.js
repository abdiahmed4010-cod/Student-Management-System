/**
 * DEP-12: Frontend Teacher Cache Isolation & Null-Safe Student PII Display Tests.
 */
import test from 'node:test';
import assert from 'node:assert/strict';

function createMemoryStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    clear: () => map.clear(),
  };
}

globalThis.localStorage = createMemoryStorage();
globalThis.sessionStorage = createMemoryStorage();
globalThis.window = {
  localStorage: globalThis.localStorage,
  sessionStorage: globalThis.sessionStorage,
  location: { hash: '#students', href: 'http://localhost:5173/#students' },
  atob: globalThis.atob,
  btoa: globalThis.btoa,
  navigator: { userAgent: 'node-dep12' },
  addEventListener() {},
  dispatchEvent() { return true; },
};
globalThis.document = {
  documentElement: { setAttribute: () => {} },
  getElementById: () => null,
};

const [{ ApiClient }, { Auth }, { Storage }, { Data }, { StudentsView }] = await Promise.all([
  import('../assets/js/api.js'),
  import('../assets/js/auth.js'),
  import('../assets/js/storage.js'),
  import('../assets/js/data.js'),
  import('../assets/js/students.js'),
]);

function makeJsonResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: String(status),
    headers: { get: (n) => (String(n).toLowerCase() === 'content-type' ? 'application/json' : null) },
    json: async () => body,
    text: async () => JSON.stringify(body),
  };
}

test('DEP-12: Switching between Teacher A and Teacher B clears all cached academic records', async () => {
  localStorage.clear();
  ApiClient.clearTokens();

  // Seed Teacher A cached academic records
  Storage.set(Storage.KEYS.STUDENTS, [{ id: 'stu-a1', fullName: 'Teacher A Student', classId: 'cls-a' }]);
  Storage.set(Storage.KEYS.CLASSES, [{ id: 'cls-a', name: 'Class A' }]);
  Storage.set(Storage.KEYS.SUBJECTS, [{ id: 'sub-a', name: 'Quran', classId: 'cls-a' }]);
  Storage.set(Storage.KEYS.ATTENDANCE, [{ id: 'att-a', classId: 'cls-a', status: 'Present' }]);
  Storage.set(Storage.KEYS.EXAMINATIONS, [{ id: 'ex-a', classId: 'cls-a' }]);

  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    makeJsonResponse(200, {
      access: 'teacher-b-access-token',
      user: {
        id: 'usr-tb',
        full_name: 'Teacher B',
        email: 'tb@alimaama.edu',
        role: 'TEACHER',
        status: 'Active',
        teacherId: 'tch-b',
        effective_permissions: {
          students: { view: true },
          attendance: { view: true, add: true, edit: true },
        },
      },
    });

  try {
    const loginRes = await Auth.login('tb@alimaama.edu', 'TeacherB!Pass2026');
    assert.equal(loginRes.success, true);
    assert.equal(Storage.get(Storage.KEYS.STUDENTS, null), null, 'Teacher A students cache must be cleared');
    assert.equal(Storage.get(Storage.KEYS.CLASSES, null), null, 'Teacher A classes cache must be cleared');
    assert.equal(Storage.get(Storage.KEYS.SUBJECTS, null), null, 'Teacher A subjects cache must be cleared');
    assert.equal(Storage.get(Storage.KEYS.ATTENDANCE, null), null, 'Teacher A attendance cache must be cleared');
    assert.equal(Storage.get(Storage.KEYS.EXAMINATIONS, null), null, 'Teacher A examinations cache must be cleared');

    // Logout also clears academic cache
    Storage.set(Storage.KEYS.STUDENTS, [{ id: 'stu-b1', fullName: 'Teacher B Student', classId: 'cls-b' }]);
    globalThis.fetch = async () => makeJsonResponse(200, { success: true, revoked: true });
    await Auth.logout();
    assert.equal(Storage.get(Storage.KEYS.STUDENTS, null), null);
  } finally {
    globalThis.fetch = originalFetch;
    localStorage.clear();
    ApiClient.clearTokens();
  }
});

test('DEP-12: StudentsView renders cleanly when parentPhone is omitted for TEACHER sessions', () => {
  localStorage.clear();
  Storage.set(Storage.KEYS.SESSION, {
    id: 'usr-ta',
    role: 'TEACHER',
    email: 'ta@alimaama.edu',
    teacherId: 'tch-a',
    permissions: { students: { view: true } },
  });
  Storage.set(Storage.KEYS.TEACHERS, [{ id: 'tch-a', email: 'ta@alimaama.edu', assignedClassIds: ['cls-a'] }]);
  Storage.set(Storage.KEYS.CLASSES, [{ id: 'cls-a', name: 'Class A', teacherId: 'tch-a' }]);
  Storage.set(Storage.KEYS.STUDENTS, [
    { id: 'stu-a1', admissionNumber: 'STD-2026-1', fullName: 'Yusuf Alpha', gender: 'Male', classId: 'cls-a' },
  ]);

  const container = {
    innerHTML: '',
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  StudentsView.render(container);
  assert.ok(container.innerHTML.includes('Yusuf Alpha'));
  assert.ok(!container.innerHTML.includes('undefined'));
});
