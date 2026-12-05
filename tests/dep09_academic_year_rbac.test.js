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
  location: { hash: '#academic-years', href: 'http://localhost:5173/#academic-years' },
  atob: globalThis.atob,
  btoa: globalThis.btoa,
  navigator: { userAgent: 'node' },
};
globalThis.document = {
  documentElement: { setAttribute: () => {} },
  getElementById: () => null,
};

const { Storage } = await import('../assets/js/storage.js');
const { Permissions } = await import('../assets/js/permissions.js');
const { Data } = await import('../assets/js/data.js');
const { Auth } = await import('../assets/js/auth.js');
const { API, ApiClient, ApiError } = await import('../assets/js/api.js');
const { AcademicYearsView } = await import('../assets/js/academic-years.js');

function makeContainer() {
  return {
    innerHTML: '',
    querySelector: () => null,
    querySelectorAll: () => [],
  };
}

test('DEP-09.7: Permissions helpers enforce granular settings & classes boundaries for ADMIN and TEACHER', () => {
  localStorage.clear();
  Storage.init();

  const superAdmin = { id: 'usr-sup', role: 'ADMIN', is_superuser: true };
  assert.equal(Permissions.canViewAcademicYears(superAdmin), true);
  assert.equal(Permissions.canCreateAcademicYears(superAdmin), true);
  assert.equal(Permissions.canEditAcademicYears(superAdmin), true);
  assert.equal(Permissions.canSetCurrentAcademicYear(superAdmin), true);
  assert.equal(Permissions.canCloseAcademicYear(superAdmin), true);
  assert.equal(Permissions.canDeleteAcademicYears(superAdmin), true);

  const registrar = {
    id: 'usr-reg',
    role: 'ADMIN',
    permissions: { classes: { view: true }, settings: { view: false, add: false, edit: false, delete: false } },
  };
  assert.equal(Permissions.canViewAcademicYears(registrar), true);
  assert.equal(Permissions.canCreateAcademicYears(registrar), false);
  assert.equal(Permissions.canEditAcademicYears(registrar), false);
  assert.equal(Permissions.canSetCurrentAcademicYear(registrar), false);
  assert.equal(Permissions.canCloseAcademicYear(registrar), false);
  assert.equal(Permissions.canDeleteAcademicYears(registrar), false);

  const bursar = {
    id: 'usr-bur',
    role: 'ADMIN',
    permissions: { payments: { view: true }, fees: { view: true } },
  };
  assert.equal(Permissions.canViewAcademicYears(bursar), false);
  assert.equal(Permissions.canManageAcademicYears(bursar), false);

  const teacherWithClasses = {
    id: 'usr-tch1',
    role: 'TEACHER',
    permissions: { classes: { view: true }, settings: { view: true, add: true, edit: true, delete: true } },
  };
  // Teacher safety ceiling blocks settings even if spoofed in localStorage
  assert.equal(Permissions.canViewAcademicYears(teacherWithClasses), true);
  assert.equal(Permissions.canCreateAcademicYears(teacherWithClasses), false);
  assert.equal(Permissions.canEditAcademicYears(teacherWithClasses), false);
  assert.equal(Permissions.canSetCurrentAcademicYear(teacherWithClasses), false);
  assert.equal(Permissions.canCloseAcademicYear(teacherWithClasses), false);
  assert.equal(Permissions.canDeleteAcademicYears(teacherWithClasses), false);

  const teacherNoPerms = {
    id: 'usr-tch2',
    role: 'TEACHER',
    permissions: { attendance: { view: true }, classes: { view: false } },
  };
  assert.equal(Permissions.canViewAcademicYears(teacherNoPerms), false);
});

test('DEP-09.7: AcademicYearsView hides unauthorized actions, blocks edit on COMPLETED years, and handles 403/401', async () => {
  localStorage.clear();
  Storage.init();
  const originalList = API.academicYears.list;
  const originalSyncFromBackend = Data.syncFromBackend;
  const originalGetUser = Auth.getCurrentUser;

  const sampleYears = [
    { id: 'y-curr', name: '2026-2027', start_date: '2026-09-01', end_date: '2027-06-30', status: 'ACTIVE', is_current: true, classes_count: 2, examinations_count: 1 },
    { id: 'y-plan', name: '2027-2028', start_date: '2027-09-01', end_date: '2028-06-30', status: 'PLANNED', is_current: false, classes_count: 0, examinations_count: 0 },
    { id: 'y-done', name: '2024-2025', start_date: '2024-09-01', end_date: '2025-06-30', status: 'COMPLETED', is_current: false, classes_count: 1, examinations_count: 2 },
  ];

  try {
    Data.syncFromBackend = async () => true;
    API.academicYears.list = async () => ({ results: sampleYears });

    // 1. Read-only ADMIN (classes.view only) -> no Create/Edit/Set-Current/Close/Delete buttons
    const readOnlyAdmin = {
      id: 'adm-ro',
      role: 'ADMIN',
      fullName: 'Registrar',
      permissions: { classes: { view: true } },
    };
    Auth.getCurrentUser = () => readOnlyAdmin;
    Storage.set(Storage.KEYS.SESSION, readOnlyAdmin);
    const c1 = makeContainer();
    await AcademicYearsView.render(c1);
    assert.ok(c1.innerHTML.includes('data-academic-years-mode="read-only"'));
    assert.ok(c1.innerHTML.includes('2026-2027'));
    assert.ok(!c1.innerHTML.includes('id="btn-create-academic-year"'));
    assert.ok(!c1.innerHTML.includes('data-action="set-current"'));
    assert.ok(!c1.innerHTML.includes('data-action="close"'));
    assert.ok(!c1.innerHTML.includes('data-action="edit"'));
    assert.ok(!c1.innerHTML.includes('data-action="delete"'));

    // 2. Full ADMIN -> management buttons shown for open years, Edit/Set-Current/Close hidden on COMPLETED year
    const fullAdmin = {
      id: 'adm-full',
      role: 'ADMIN',
      is_superuser: true,
      fullName: 'Super Admin',
    };
    Auth.getCurrentUser = () => fullAdmin;
    Storage.set(Storage.KEYS.SESSION, fullAdmin);
    const c2 = makeContainer();
    await AcademicYearsView.render(c2);
    assert.ok(c2.innerHTML.includes('data-academic-years-mode="manage"'));
    assert.ok(c2.innerHTML.includes('id="btn-create-academic-year"'));
    assert.ok(c2.innerHTML.includes('data-action="set-current" data-id="y-plan"'));
    assert.ok(!c2.innerHTML.includes('data-action="edit" data-id="y-done"'), 'Closed COMPLETED year must not expose Edit button');
    assert.ok(!c2.innerHTML.includes('data-action="set-current" data-id="y-done"'), 'Closed COMPLETED year must not expose Set Current button');
    assert.ok(!c2.innerHTML.includes('data-action="close" data-id="y-done"'), 'Closed COMPLETED year must not expose Close button');

    // 3. Backend returns 403 -> clears cache and renders access-denied panel
    API.academicYears.list = async () => {
      throw new ApiError('Forbidden', 403, { detail: 'Permission denied' });
    };
    const c3 = makeContainer();
    await AcademicYearsView.render(c3);
    assert.ok(c3.innerHTML.includes('data-academic-years-state="no-permission"'));
    assert.equal(Storage.get(Storage.KEYS.ACADEMIC_YEARS, null), null);

    // 4. Backend returns 401 -> clears cache and renders unauthenticated panel
    API.academicYears.list = async () => {
      throw new ApiError('Unauthorized', 401, { detail: 'Token expired' });
    };
    const c4 = makeContainer();
    await AcademicYearsView.render(c4);
    assert.ok(c4.innerHTML.includes('data-academic-years-state="unauthenticated"'));
  } finally {
    API.academicYears.list = originalList;
    Data.syncFromBackend = originalSyncFromBackend;
    Auth.getCurrentUser = originalGetUser;
  }
});

test('DEP-09.7: Rejected backend mutations do not mutate local state and logout/revocation clear stale cache', async () => {
  localStorage.clear();
  Storage.init();
  ApiClient.setAccessToken('mock-token');

  const originalSetCurrent = API.academicYears.setCurrent;
  const originalClose = API.academicYears.close;
  const originalDelete = API.academicYears.delete;
  const originalAuthLogout = API.auth.logout;
  const originalGetMe = API.auth.getCurrentUser;

  try {
    const initialRecords = [
      { id: 'y1', name: '2026-2027', status: 'ACTIVE', isCurrent: true },
      { id: 'y2', name: '2027-2028', status: 'PLANNED', isCurrent: false },
    ];
    Storage.set(Storage.KEYS.ACADEMIC_YEARS, initialRecords);
    Storage.set(Storage.KEYS.SETTINGS, { academicYear: '2026-2027' });

    API.academicYears.setCurrent = async () => { throw new ApiError('Forbidden', 403, { detail: 'Forbidden' }); };
    API.academicYears.close = async () => { throw new ApiError('Forbidden', 403, { detail: 'Forbidden' }); };
    API.academicYears.delete = async () => { throw new ApiError('Forbidden', 403, { detail: 'Forbidden' }); };

    await assert.rejects(() => Data.setCurrentAcademicYear('y2'), /Forbidden/);
    await assert.rejects(() => Data.closeAcademicYear('y1', { replacement_year_id: 'y2' }), /Forbidden/);
    await assert.rejects(() => Data.deleteAcademicYear('y2'), /Forbidden/);

    // Local cache & settings remained untouched after 403 rejections
    assert.deepEqual(Storage.get(Storage.KEYS.ACADEMIC_YEARS, []), initialRecords);
    assert.equal(Storage.get(Storage.KEYS.SETTINGS, {}).academicYear, '2026-2027');

    // Permission revocation via refreshCurrentUser purges Academic Year cache
    Storage.set(Storage.KEYS.SESSION, { id: 'adm-1', role: 'ADMIN', permissions: { settings: { view: true } } });
    API.auth.getCurrentUser = async () => ({
      id: 'adm-1',
      full_name: 'Revoked Admin',
      email: 'revoked@test.com',
      role: 'ADMIN',
      status: 'Active',
      effective_permissions: { settings: { view: false }, classes: { view: false } },
    });
    await Auth.refreshCurrentUser();
    assert.equal(Storage.get(Storage.KEYS.ACADEMIC_YEARS, null), null);

    // Logout clears Academic Year cache
    Storage.set(Storage.KEYS.ACADEMIC_YEARS, initialRecords);
    API.auth.logout = async () => ({});
    await Auth.logout();
    assert.equal(Storage.get(Storage.KEYS.ACADEMIC_YEARS, null), null);
  } finally {
    API.academicYears.setCurrent = originalSetCurrent;
    API.academicYears.close = originalClose;
    API.academicYears.delete = originalDelete;
    API.auth.logout = originalAuthLogout;
    API.auth.getCurrentUser = originalGetMe;
  }
});
