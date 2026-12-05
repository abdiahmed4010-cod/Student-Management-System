import test from 'node:test';
import assert from 'node:assert/strict';

const storage = new Map();
globalThis.localStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, String(value)),
  removeItem: key => storage.delete(key),
  clear: () => storage.clear(),
};

globalThis.window = {
  location: { hash: '#users' },
  atob: value => Buffer.from(value, 'base64').toString('binary'),
  btoa: value => Buffer.from(value, 'binary').toString('base64'),
  addEventListener() {},
  dispatchEvent() { return true; },
};

const [{ Data }, { ApiClient, API, ApiError }, { Auth }, { Permissions }, { Storage }] = await Promise.all([
  import('../assets/js/data.js'),
  import('../assets/js/api.js'),
  import('../assets/js/auth.js'),
  import('../assets/js/permissions.js'),
  import('../assets/js/storage.js'),
]);

test('Data.addUser persists to backend API and never stores plaintext passwords in localStorage', async () => {
  localStorage.clear();
  Storage.set(Storage.KEYS.SESSION, { id: 'admin-1', role: 'ADMIN', email: 'admin@alimaama.test' });
  ApiClient.setTokens('valid-access', 'valid-refresh');

  const origCreate = API.users.create;
  const origList = API.users.list;
  let capturedPayload = null;

  const backendUser = {
    id: 'usr-teacher-1',
    full_name: 'Ustadh Hassan',
    fullName: 'Ustadh Hassan',
    email: 'hassan@alimaama.test',
    role: 'TEACHER',
    status: 'Active',
    is_active: true,
    teacher: 'tch-1',
    teacherId: 'tch-1',
    created_at: '2026-11-27T10:00:00Z',
  };

  API.users.create = async (payload) => {
    capturedPayload = payload;
    return backendUser;
  };
  API.users.list = async () => [backendUser];

  try {
    const res = await Data.addUser({
      fullName: 'Ustadh Hassan',
      email: 'Hassan@Alimaama.Test',
      role: 'TEACHER',
      status: 'Active',
      teacherId: 'tch-1',
      password: 'TeacherPassword!2026',
    });

    assert.equal(res.success, true);
    assert.equal(capturedPayload.email, 'hassan@alimaama.test');
    assert.equal(capturedPayload.teacher, 'tch-1');
    assert.equal(capturedPayload.password, 'TeacherPassword!2026');

    const storedUsers = JSON.parse(localStorage.getItem(Storage.KEYS.USERS) || '[]');
    assert.equal(storedUsers.length, 1);
    assert.equal(storedUsers[0].id, 'usr-teacher-1');
    assert.equal(storedUsers[0].teacherId, 'tch-1');
    assert.equal('password' in storedUsers[0], false, 'plaintext password must never be stored in localStorage');
  } finally {
    API.users.create = origCreate;
    API.users.list = origList;
  }
});

test('Data.addUser surfaces duplicate teacher 400 error without creating local fallback user', async () => {
  localStorage.clear();
  Storage.set(Storage.KEYS.SESSION, { id: 'admin-1', role: 'ADMIN', email: 'admin@alimaama.test' });
  Storage.set(Storage.KEYS.USERS, []);
  ApiClient.setTokens('valid-access', 'valid-refresh');

  const origCreate = API.users.create;
  API.users.create = async () => {
    throw new ApiError('Validation error', 400, {
      teacherId: ['This teacher already has a linked user account.'],
    });
  };

  try {
    const res = await Data.addUser({
      fullName: 'Duplicate Teacher',
      email: 'dup@alimaama.test',
      role: 'TEACHER',
      teacherId: 'tch-1',
      password: 'TeacherPassword!2026',
    });

    assert.equal(res.success, false);
    assert.match(res.reason, /already has a linked user account/i);
    assert.equal(Data.getUsers().length, 0);
  } finally {
    API.users.create = origCreate;
  }
});

test('Data.updateUser and resetUserPassword call backend API and sync status/is_active', async () => {
  localStorage.clear();
  Storage.set(Storage.KEYS.SESSION, { id: 'admin-1', role: 'ADMIN', email: 'admin@alimaama.test' });
  Storage.set(Storage.KEYS.USERS, [{
    id: 'usr-teacher-1',
    fullName: 'Ustadh Hassan',
    email: 'hassan@alimaama.test',
    role: 'TEACHER',
    status: 'Active',
    teacherId: 'tch-1',
  }]);
  ApiClient.setTokens('valid-access', 'valid-refresh');

  const origUpdate = API.users.update;
  const origList = API.users.list;
  const origReset = API.users.resetPassword;
  let updatePayload = null;
  let resetArgs = null;

  API.users.update = async (_id, payload) => {
    updatePayload = payload;
    return {
      id: 'usr-teacher-1',
      full_name: 'Ustadh Hassan',
      email: 'hassan@alimaama.test',
      role: 'TEACHER',
      status: 'Deactivated',
      is_active: false,
      teacher: 'tch-1',
    };
  };
  API.users.list = async () => [{
    id: 'usr-teacher-1',
    full_name: 'Ustadh Hassan',
    email: 'hassan@alimaama.test',
    role: 'TEACHER',
    status: 'Deactivated',
    is_active: false,
    teacher: 'tch-1',
  }];
  API.users.resetPassword = async (id, pwd) => {
    resetArgs = { id, pwd };
    return { success: true };
  };

  try {
    const updated = await Data.updateUser('usr-teacher-1', { status: 'Deactivated' });
    assert.equal(updatePayload.status, 'Deactivated');
    assert.equal(updatePayload.is_active, false);
    assert.equal(updatePayload.teacher, undefined, 'status-only PATCH preserves server teacher link without resending');
    assert.equal(updated.status, 'Deactivated');
    assert.equal(updated.teacherId, 'tch-1');

    const resetOk = await Data.resetUserPassword('usr-teacher-1', 'NewPass!2026');
    assert.equal(resetOk, true);
    assert.deepEqual(resetArgs, { id: 'usr-teacher-1', pwd: 'NewPass!2026' });
  } finally {
    API.users.update = origUpdate;
    API.users.list = origList;
    API.users.resetPassword = origReset;
  }
});

test('Auth.login does not fall back to local user when backend returns 401 and recognizes TEACHER permissions', async () => {
  localStorage.clear();
  Storage.set(Storage.KEYS.USERS, [{
    id: 'stale-local',
    email: 'teacher@alimaama.test',
    password: 'LocalOnlyPassword!',
    role: 'TEACHER',
    status: 'Active',
  }]);

  const origLogin = API.auth.login;
  API.auth.login = async () => {
    throw new ApiError('No active account found with the given credentials', 401, { detail: 'No active account' });
  };

  try {
    const failed = await Auth.login('teacher@alimaama.test', 'LocalOnlyPassword!');
    assert.equal(failed.success, false);
    assert.equal(Auth.isAuthenticated(), false);

    // Now simulate successful backend login for TEACHER
    API.auth.login = async () => ({
      access: 'jwt-access',
      refresh: 'jwt-refresh',
      user: {
        id: 'usr-teacher-1',
        full_name: 'Ustadh Hassan',
        email: 'teacher@alimaama.test',
        role: 'TEACHER',
        status: 'Active',
        teacherId: 'tch-1',
        effective_permissions: {
          students: { view: true, add: false, edit: false, delete: false, import: false, print: true, export: false },
          attendance: { view: true, add: true, edit: true, delete: false, import: false, print: true, export: false },
          examinations: { view: true, add: true, edit: true, delete: false, import: false, print: true, export: false },
          reports: { view: true, add: false, edit: false, delete: false, import: false, print: true, export: true },
          payments: { view: false, add: false, edit: false, delete: false, import: false, print: false, export: false },
        },
      },
    });

    const ok = await Auth.login('teacher@alimaama.test', 'ValidPass!2026');
    assert.equal(ok.success, true);
    assert.equal(ok.user.role, 'TEACHER');
    assert.equal(ok.user.teacherId, 'tch-1');
    assert.equal(Permissions.isTeacher(ok.user), true);
    assert.equal(Permissions.hasPermission(ok.user, 'attendance', 'add'), true);
    assert.equal(Permissions.hasPermission(ok.user, 'payments', 'view'), false);
    assert.equal(Permissions.canAccessFinances(ok.user), false);
  } finally {
    API.auth.login = origLogin;
  }
});

test('Data._mapTeacherFromApi preserves UUID id and maps teacherCode safely', async () => {
  const mappedWithCode = Data._mapTeacherFromApi({
    id: '3e9ca148-6211-4463-b234-7c2d8ef12c19',
    teacher_code: 'TCH-2026-002',
    full_name: 'ABDIMAJID AHMED MOHAMOUD',
    email: 'abdiahmed4010@gmail.com',
  });
  assert.equal(mappedWithCode.id, '3e9ca148-6211-4463-b234-7c2d8ef12c19');
  assert.equal(mappedWithCode.teacherCode, 'TCH-2026-002');

  const mappedWithoutCode = Data._mapTeacherFromApi({
    id: '3e9ca148-6211-4463-b234-7c2d8ef12c19',
    full_name: 'Legacy Payload',
    email: 'legacy@example.test',
  });
  assert.equal(mappedWithoutCode.teacherCode, '');
});
