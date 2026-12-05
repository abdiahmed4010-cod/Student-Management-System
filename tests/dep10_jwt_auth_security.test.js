/**
 * DEP-10: Frontend JWT Token Storage, HttpOnly Cookie Refresh, Missing-Profile Fail-Closed & Logout Tests.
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
    get length() {
      return map.size;
    },
    key: (i) => Array.from(map.keys())[i] ?? null,
    _entries: () => Array.from(map.entries()),
  };
}

globalThis.localStorage = createMemoryStorage();
globalThis.sessionStorage = createMemoryStorage();
globalThis.window = {
  localStorage: globalThis.localStorage,
  sessionStorage: globalThis.sessionStorage,
  location: { hash: '#dashboard', href: 'http://localhost:5173/#dashboard' },
  atob: globalThis.atob,
  btoa: globalThis.btoa,
  navigator: { userAgent: 'node-dep10' },
  addEventListener() {},
  dispatchEvent() { return true; },
};
globalThis.document = {
  documentElement: { setAttribute: () => {} },
  getElementById: () => null,
};

// Seed legacy token keys BEFORE importing api.js to prove proactive purge on load
localStorage.setItem('alimaama_access_token', 'legacy-access-secret');
localStorage.setItem('alimaama_refresh_token', 'legacy-refresh-secret');
sessionStorage.setItem('alimaama_access_token', 'legacy-session-access');
sessionStorage.setItem('alimaama_refresh_token', 'legacy-session-refresh');

const [{ ApiClient, API, ApiError }, { Auth }, { Permissions }, { Storage }] = await Promise.all([
  import('../assets/js/api.js'),
  import('../assets/js/auth.js'),
  import('../assets/js/permissions.js'),
  import('../assets/js/storage.js'),
]);

function makeJsonResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: String(status),
    headers: {
      get: (name) => (String(name).toLowerCase() === 'content-type' ? 'application/json' : null),
    },
    json: async () => body,
    text: async () => JSON.stringify(body),
  };
}

function resetState() {
  ApiClient.clearTokens();
  localStorage.clear();
  sessionStorage.clear();
  window.location.hash = '#dashboard';
}

test('DEP-10.1: Access token is memory-only, refresh token never accessible in JS, and legacy storage tokens are purged', () => {
  // Proactive purge on module import cleared all legacy keys
  assert.equal(localStorage.getItem('alimaama_access_token'), null);
  assert.equal(localStorage.getItem('alimaama_refresh_token'), null);
  assert.equal(sessionStorage.getItem('alimaama_access_token'), null);
  assert.equal(sessionStorage.getItem('alimaama_refresh_token'), null);

  ApiClient.setTokens('mem-access-jwt-123', 'should-never-be-stored-refresh');
  assert.equal(ApiClient.getAccessToken(), 'mem-access-jwt-123');
  assert.equal(ApiClient.getRefreshToken(), null, 'Refresh token must remain HttpOnly cookie-only');
  assert.equal(ApiClient.hasToken(), true);

  // Neither token appears anywhere in localStorage or sessionStorage
  const allLocal = JSON.stringify(localStorage._entries());
  const allSession = JSON.stringify(sessionStorage._entries());
  assert.ok(!allLocal.includes('mem-access-jwt-123'));
  assert.ok(!allLocal.includes('should-never-be-stored-refresh'));
  assert.ok(!allSession.includes('mem-access-jwt-123'));
  assert.ok(!allSession.includes('should-never-be-stored-refresh'));

  ApiClient.clearTokens();
  assert.equal(ApiClient.getAccessToken(), null);
  assert.equal(ApiClient.hasToken(), false);
});

test('DEP-10.2: Login sends cookie transport headers and never stores tokens or passwords in browser storage', async () => {
  resetState();
  const originalFetch = globalThis.fetch;
  const captured = [];

  globalThis.fetch = async (url, config) => {
    captured.push({ url, config });
    return makeJsonResponse(200, {
      access: 'fresh-access-jwt-999',
      user: {
        id: 'usr-teacher-99',
        full_name: 'Ustadh Bilal',
        email: 'bilal@alimaama.edu',
        role: 'TEACHER',
        status: 'Active',
        is_superuser: false,
        effective_permissions: {
          students: { can_view: true, can_add: false, can_edit: false, can_delete: false },
        },
      },
    });
  };

  try {
    const result = await Auth.login('Bilal@Alimaama.edu', 'SuperSecretPass!2026', false);
    assert.equal(result.success, true);
    assert.equal(result.user.role, 'TEACHER');
    assert.equal(ApiClient.getAccessToken(), 'fresh-access-jwt-999');
    assert.equal(ApiClient.getRefreshToken(), null);

    // Verify cookie transport & CSRF headers
    assert.equal(captured.length, 1);
    assert.equal(captured[0].config.credentials, 'same-origin');
    assert.equal(captured[0].config.headers['X-Auth-Transport'], 'cookie');
    assert.equal(captured[0].config.headers['X-Requested-With'], 'XMLHttpRequest');

    // Verify neither access token nor password appears anywhere in localStorage/sessionStorage
    const allLocal = JSON.stringify(localStorage._entries());
    const allSession = JSON.stringify(sessionStorage._entries());
    assert.ok(!allLocal.includes('fresh-access-jwt-999'), 'Access token must never be written to localStorage');
    assert.ok(!allLocal.includes('SuperSecretPass!2026'), 'Password must never be written to localStorage');
    assert.ok(!allSession.includes('fresh-access-jwt-999'));
    assert.ok(!allSession.includes('SuperSecretPass!2026'));
  } finally {
    globalThis.fetch = originalFetch;
    resetState();
  }
});

test('DEP-10.3: Missing profile, invalid role, or deactivated profile during login fails closed and NEVER defaults to ADMIN', async () => {
  resetState();
  const originalFetch = globalThis.fetch;

  const scenarios = [
    {
      name: 'missing tokenData.user and failing /auth/me/',
      handler: async (url) => {
        if (url.endsWith('/auth/token/')) return makeJsonResponse(200, { access: 'tok-missing-prof' });
        return makeJsonResponse(500, { detail: 'Server error' });
      },
    },
    {
      name: 'invalid role string',
      handler: async () =>
        makeJsonResponse(200, {
          access: 'tok-bad-role',
          user: { id: 'u-bad', email: 'bad@alimaama.edu', role: 'SUPERADMIN', status: 'Active' },
        }),
    },
    {
      name: 'missing role field',
      handler: async () =>
        makeJsonResponse(200, {
          access: 'tok-no-role',
          user: { id: 'u-norole', email: 'norole@alimaama.edu', status: 'Active' },
        }),
    },
    {
      name: 'deactivated user profile',
      handler: async () =>
        makeJsonResponse(200, {
          access: 'tok-deact',
          user: { id: 'u-deact', email: 'deact@alimaama.edu', role: 'ADMIN', status: 'Deactivated', is_active: false },
        }),
    },
  ];

  try {
    for (const scenario of scenarios) {
      resetState();
      globalThis.fetch = scenario.handler;
      const res = await Auth.login('user@alimaama.edu', 'Password!2026');
      assert.equal(res.success, false, `Expected fail-closed for: ${scenario.name}`);
      assert.equal(ApiClient.getAccessToken(), null, `Access token must be cleared on failure: ${scenario.name}`);
      assert.equal(Auth.getCurrentUser(), null, `Session must not be created: ${scenario.name}`);
      assert.equal(Storage.get(Storage.KEYS.SESSION, null), null);
    }
  } finally {
    globalThis.fetch = originalFetch;
    resetState();
  }
});

test('DEP-10.4: Incomplete permission profile, invalid role, and hardcoded usr-1 ID fail closed in Permissions engine', () => {
  resetState();

  // 1. Unprovisioned non-superuser ADMIN with explicit empty permissions object -> all false (no ADMIN fallback)
  const unprovisionedAdmin = {
    id: 'usr-1', // Previously bypassed permissions via hardcoded usr-1 check!
    email: 'limited@alimaama.edu',
    role: 'ADMIN',
    is_superuser: false,
    permissions: {},
  };
  assert.equal(Permissions.hasPermission(unprovisionedAdmin, 'students', 'view'), false);
  assert.equal(Permissions.hasPermission(unprovisionedAdmin, 'payments', 'view'), false);
  assert.equal(Permissions.hasPermission(unprovisionedAdmin, 'fees', 'view'), false);
  assert.equal(Permissions.hasPermission(unprovisionedAdmin, 'income', 'view'), false);
  assert.equal(Permissions.hasPermission(unprovisionedAdmin, 'expenses', 'view'), false);
  assert.equal(Permissions.hasPermission(unprovisionedAdmin, 'settings', 'edit'), false);

  // 2. Invalid/missing role -> all false
  const invalidRoleUser = { id: 'usr-2', email: 'x@alimaama.edu', role: 'GUEST', is_superuser: true };
  assert.equal(Permissions.hasPermission(invalidRoleUser, 'students', 'view'), false);
  assert.equal(Permissions.hasPermission(invalidRoleUser, 'payments', 'view'), false);

  // 3. Explicit superuser ADMIN retains full permissions
  const realSuperAdmin = {
    id: 'usr-super',
    email: 'super@alimaama.edu',
    role: 'ADMIN',
    is_superuser: true,
    permissions: {},
  };
  assert.equal(Permissions.hasPermission(realSuperAdmin, 'students', 'view'), true);
  assert.equal(Permissions.hasPermission(realSuperAdmin, 'payments', 'view'), true);
});

test('DEP-10.5: Concurrent 401 requests trigger exactly one HttpOnly cookie refresh and retry cleanly without infinite loops', async () => {
  resetState();
  const originalFetch = globalThis.fetch;
  ApiClient.setAccessToken('expired-access-token');

  let refreshCount = 0;
  let refreshConfig = null;
  const endpointAttempts = { '/students/': 0, '/academics/classes/': 0, '/academics/academic-years/': 0 };

  globalThis.fetch = async (url, config) => {
    if (url.endsWith('/auth/token/refresh/')) {
      refreshCount += 1;
      refreshConfig = config;
      // Delay slightly to guarantee all 3 concurrent 401s queue behind the single refresh promise
      await new Promise((resolve) => setTimeout(resolve, 25));
      return makeJsonResponse(200, { access: 'refreshed-access-token-2' });
    }

    const key = Object.keys(endpointAttempts).find((k) => url.endsWith(k));
    assert.ok(key, `Unexpected URL: ${url}`);
    endpointAttempts[key] += 1;
    const authHeader = config.headers['Authorization'];
    if (authHeader === 'Bearer expired-access-token') {
      return makeJsonResponse(401, { detail: 'Given token not valid for any token type' });
    }
    if (authHeader === 'Bearer refreshed-access-token-2') {
      return makeJsonResponse(200, { ok: true, endpoint: key });
    }
    return makeJsonResponse(401, { detail: 'Unexpected token' });
  };

  try {
    const [r1, r2, r3] = await Promise.all([
      ApiClient.get('/students/'),
      ApiClient.get('/academics/classes/'),
      ApiClient.get('/academics/academic-years/'),
    ]);

    assert.equal(refreshCount, 1, 'Concurrent 401s must coalesce into a single refresh request');
    assert.equal(refreshConfig.credentials, 'same-origin');
    assert.equal(refreshConfig.headers['X-Requested-With'], 'XMLHttpRequest');
    assert.equal(refreshConfig.headers['X-Auth-Transport'], 'cookie');
    assert.equal(refreshConfig.body, JSON.stringify({}), 'Cookie refresh must not send refresh token in body');

    assert.equal(ApiClient.getAccessToken(), 'refreshed-access-token-2');
    assert.equal(r1.ok, true);
    assert.equal(r2.ok, true);
    assert.equal(r3.ok, true);
    assert.deepEqual(endpointAttempts, {
      '/students/': 2,
      '/academics/classes/': 2,
      '/academics/academic-years/': 2,
    });

    // Repeated 401 even after refresh must stop after 1 retry (no infinite loop)
    let persistent401Calls = 0;
    let secondRefreshCount = 0;
    globalThis.fetch = async (url) => {
      if (url.endsWith('/auth/token/refresh/')) {
        secondRefreshCount += 1;
        return makeJsonResponse(200, { access: 'still-rejected-token' });
      }
      persistent401Calls += 1;
      return makeJsonResponse(401, { detail: 'Unauthorized' });
    };

    await assert.rejects(
      () => ApiClient.get('/students/'),
      (err) => err instanceof ApiError && err.status === 401
    );
    assert.equal(secondRefreshCount, 1, 'Must refresh at most once per request');
    assert.equal(persistent401Calls, 2, 'Must attempt original + max 1 retry (no infinite loop)');
  } finally {
    globalThis.fetch = originalFetch;
    resetState();
  }
});

test('DEP-10.6: Failed refresh clears tokens, session, and sensitive caches and redirects to #login', async () => {
  resetState();
  const originalFetch = globalThis.fetch;

  ApiClient.setAccessToken('expired-token');
  Storage.set(Storage.KEYS.SESSION, {
    id: 'usr-admin-5',
    role: 'ADMIN',
    email: 'admin@alimaama.edu',
    permissions: {},
  });
  Storage.set(Storage.KEYS.PAYMENTS, [{ id: 'p-1', amountPaid: 500 }]);
  Storage.set(Storage.KEYS.INCOMES, [{ id: 'i-1', amount: 100 }]);
  Storage.set(Storage.KEYS.ACADEMIC_YEARS, [{ id: 'ay-1', name: '2026-2027' }]);

  globalThis.fetch = async (url) => {
    if (url.endsWith('/auth/token/refresh/')) {
      return makeJsonResponse(401, { detail: 'Refresh token revoked' });
    }
    return makeJsonResponse(401, { detail: 'Access token expired' });
  };

  try {
    await assert.rejects(() => ApiClient.get('/students/'), (err) => err instanceof ApiError);
    assert.equal(ApiClient.getAccessToken(), null);
    assert.equal(Storage.get(Storage.KEYS.SESSION, null), null);
    assert.equal(Storage.get(Storage.KEYS.PAYMENTS, null), null);
    assert.equal(Storage.get(Storage.KEYS.INCOMES, null), null);
    assert.equal(Storage.get(Storage.KEYS.ACADEMIC_YEARS, null), null);
    assert.equal(window.location.hash, '#login');
  } finally {
    globalThis.fetch = originalFetch;
    resetState();
  }
});

test('DEP-10.7: Auth.restoreSession recovers in-memory token from HttpOnly cookie and clears stale session on failure', async () => {
  resetState();
  const originalFetch = globalThis.fetch;

  Storage.set(Storage.KEYS.SESSION, {
    id: 'usr-admin-9',
    role: 'ADMIN',
    email: 'admin9@alimaama.edu',
    permissions: {},
  });

  // 1. Successful reload recovery
  globalThis.fetch = async (url) => {
    if (url.endsWith('/auth/token/refresh/')) {
      return makeJsonResponse(200, { access: 'restored-access-token' });
    }
    if (url.endsWith('/auth/me/')) {
      return makeJsonResponse(200, {
        id: 'usr-admin-9',
        full_name: 'Admin Nine',
        email: 'admin9@alimaama.edu',
        role: 'ADMIN',
        status: 'Active',
        is_superuser: false,
        effective_permissions: { students: { can_view: true } },
      });
    }
    return makeJsonResponse(404, {});
  };

  try {
    const ok = await Auth.restoreSession();
    assert.equal(ok, true);
    assert.equal(ApiClient.getAccessToken(), 'restored-access-token');
    assert.equal(Auth.getCurrentUser().fullName, 'Admin Nine');

    // 2. Failed reload recovery clears stale session
    ApiClient.clearTokens();
    globalThis.fetch = async () => makeJsonResponse(401, { detail: 'Expired cookie' });
    const fail = await Auth.restoreSession();
    assert.equal(fail, false);
    assert.equal(ApiClient.getAccessToken(), null);
    assert.equal(Storage.get(Storage.KEYS.SESSION, null), null);
  } finally {
    globalThis.fetch = originalFetch;
    resetState();
  }
});

test('DEP-10.8: Logout clears local state, reports server revocation status honestly, and user switch purges cached data', async () => {
  resetState();
  const originalFetch = globalThis.fetch;

  // 1. Successful logout
  ApiClient.setAccessToken('active-access-1');
  Storage.set(Storage.KEYS.SESSION, { id: 'u1', role: 'ADMIN', email: 'a@alimaama.edu', permissions: {} });
  Storage.set(Storage.KEYS.PAYMENTS, [{ id: 'p-1', amountPaid: 200 }]);
  Storage.set(Storage.KEYS.ACADEMIC_YEARS, [{ id: 'ay-1', name: '2026-2027' }]);

  let logoutConfig = null;
  globalThis.fetch = async (url, config) => {
    if (url.endsWith('/auth/logout/')) {
      logoutConfig = config;
      return makeJsonResponse(200, { success: true, revoked: true });
    }
    return makeJsonResponse(404, {});
  };

  try {
    const resOk = await Auth.logout();
    assert.equal(resOk.success, true);
    assert.equal(resOk.serverRevoked, true);
    assert.equal(logoutConfig.credentials, 'same-origin');
    assert.equal(logoutConfig.headers['X-Requested-With'], 'XMLHttpRequest');
    assert.equal(logoutConfig.headers['X-Auth-Transport'], 'cookie');
    assert.equal(ApiClient.getAccessToken(), null);
    assert.equal(Storage.get(Storage.KEYS.SESSION, null), null);
    assert.equal(Storage.get(Storage.KEYS.PAYMENTS, null), null);
    assert.equal(Storage.get(Storage.KEYS.ACADEMIC_YEARS, null), null);

    // 2. Logout when server fails reports serverRevoked: false honestly while still clearing local state
    ApiClient.setAccessToken('active-access-2');
    Storage.set(Storage.KEYS.SESSION, { id: 'u1', role: 'ADMIN', email: 'a@alimaama.edu', permissions: {} });
    globalThis.fetch = async () => makeJsonResponse(503, { detail: 'Service unavailable' });

    const resWarn = await Auth.logout();
    assert.equal(resWarn.success, true);
    assert.equal(resWarn.serverRevoked, false);
    assert.ok(resWarn.warning);
    assert.equal(ApiClient.getAccessToken(), null);
    assert.equal(Storage.get(Storage.KEYS.SESSION, null), null);

    // 3. Switching user clears prior user's financial & academic-year caches
    Storage.set(Storage.KEYS.PAYMENTS, [{ id: 'prev-admin-payment', amountPaid: 999 }]);
    Storage.set(Storage.KEYS.ACADEMIC_YEARS, [{ id: 'prev-ay', name: '2025-2026' }]);
    globalThis.fetch = async () =>
      makeJsonResponse(200, {
        access: 'teacher-token',
        user: {
          id: 'u-teacher',
          full_name: 'Teacher One',
          email: 'teacher@alimaama.edu',
          role: 'TEACHER',
          status: 'Active',
          effective_permissions: {},
        },
      });

    const switchRes = await Auth.login('teacher@alimaama.edu', 'TeacherPass!2026');
    assert.equal(switchRes.success, true);
    assert.equal(Storage.get(Storage.KEYS.PAYMENTS, null), null);
    assert.equal(Storage.get(Storage.KEYS.ACADEMIC_YEARS, null), null);
  } finally {
    globalThis.fetch = originalFetch;
    resetState();
  }
});
