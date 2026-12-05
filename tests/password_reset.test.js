/**
 * Automated Frontend Tests for Email-Based Forgot Password & Reset Password
 *
 * Covers:
 * - API.auth.requestPasswordReset & API.auth.confirmPasswordReset
 * - #forgot-password form rendering, validation, loading state, generic success
 * - #reset-password token parsing, missing-token invalid notice, URL scrubbing
 *   via history.replaceState, password confirmation, error handling
 * - Zero localStorage/sessionStorage persistence of passwords or reset tokens
 * - Existing login behavior remains intact
 */

import test from 'node:test';
import assert from 'node:assert/strict';

function createMemoryStorage() {
  const store = new Map();
  return {
    getItem(k) { return store.has(k) ? store.get(k) : null; },
    setItem(k, v) { store.set(k, String(v)); },
    removeItem(k) { store.delete(k); },
    clear() { store.clear(); },
    key(i) { return Array.from(store.keys())[i] ?? null; },
    get length() { return store.size; },
    _dump() { return JSON.stringify(Object.fromEntries(store.entries())); },
  };
}

class MiniClassList {
  constructor() { this._set = new Set(); }
  add(...c) { c.forEach(x => this._set.add(x)); }
  remove(...c) { c.forEach(x => this._set.delete(x)); }
  contains(c) { return this._set.has(c); }
}

class MiniElement {
  constructor(id = '') {
    this.id = id;
    this.innerHTML = '';
    this.textContent = '';
    this.value = '';
    this.type = 'password';
    this.disabled = false;
    this.checked = false;
    this.classList = new MiniClassList();
    this._listeners = new Map();
  }
  addEventListener(evt, fn) {
    if (!this._listeners.has(evt)) this._listeners.set(evt, []);
    this._listeners.get(evt).push(fn);
  }
  async dispatch(evt, payload = {}) {
    const list = this._listeners.get(evt) || [];
    for (const fn of list) {
      await fn({ preventDefault() {}, target: this, ...payload });
    }
  }
  remove() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
}

const domMap = new Map();
const replaceStateCalls = [];

const localStore = createMemoryStorage();
const sessionStore = createMemoryStorage();

globalThis.localStorage = localStore;
globalThis.sessionStorage = sessionStore;
globalThis.window = {
  atob: globalThis.atob.bind(globalThis),
  btoa: globalThis.btoa.bind(globalThis),
  location: {
    pathname: '/',
    search: '',
    hash: '',
    href: 'https://portal.alimaama.edu/',
  },
  history: {
    replaceState(state, title, url) {
      replaceStateCalls.push({ state, title, url });
      if (typeof url === 'string' && url.includes('#')) {
        globalThis.window.location.hash = '#' + url.split('#')[1];
      }
    },
  },
  addEventListener() {},
  scrollTo() {},
  dispatchEvent() {},
};
globalThis.document = {
  body: { style: {} },
  documentElement: { dir: 'ltr', lang: 'en', setAttribute() {} },
  getElementById(id) { return domMap.get(id) || null; },
  querySelectorAll() { return []; },
  addEventListener() {},
};

const { API, ApiClient } = await import('../assets/js/api.js');
const { Auth } = await import('../assets/js/auth.js');
const { Router } = await import('../assets/js/router.js');

function resetEnv() {
  localStore.clear();
  sessionStore.clear();
  domMap.clear();
  replaceStateCalls.length = 0;
  window.location.hash = '';
  ApiClient.clearTokens();
}

test('API.auth.requestPasswordReset sends POST /auth/password-reset/ with skipAuth', async () => {
  resetEnv();
  const calls = [];
  const origPost = ApiClient.post;
  ApiClient.post = async (endpoint, body, opts) => {
    calls.push({ endpoint, body, opts });
    return {
      success: true,
      detail: 'If an eligible account exists for this email, password reset instructions will be sent.',
    };
  };
  try {
    const res = await API.auth.requestPasswordReset('admin@alimaama.edu');
    assert.equal(calls.length, 1);
    assert.equal(calls[0].endpoint, '/auth/password-reset/');
    assert.deepEqual(calls[0].body, { email: 'admin@alimaama.edu' });
    assert.equal(calls[0].opts.skipAuth, true);
    assert.equal(res.success, true);
  } finally {
    ApiClient.post = origPost;
  }
});

test('API.auth.confirmPasswordReset sends POST /auth/password-reset/confirm/ with snake_case fields and skipAuth', async () => {
  resetEnv();
  const calls = [];
  const origPost = ApiClient.post;
  ApiClient.post = async (endpoint, body, opts) => {
    calls.push({ endpoint, body, opts });
    return { success: true, detail: 'Your password has been reset successfully.' };
  };
  try {
    const res = await API.auth.confirmPasswordReset('uid-123', 'tok-456', 'NewStrong!2027', 'NewStrong!2027');
    assert.equal(calls.length, 1);
    assert.equal(calls[0].endpoint, '/auth/password-reset/confirm/');
    assert.deepEqual(calls[0].body, {
      uid: 'uid-123',
      token: 'tok-456',
      new_password: 'NewStrong!2027',
      confirm_password: 'NewStrong!2027',
    });
    assert.equal(calls[0].opts.skipAuth, true);
    assert.equal(res.success, true);
  } finally {
    ApiClient.post = origPost;
  }
});

test('Forgot Password screen renders form, submits email, and displays generic success message', async () => {
  resetEnv();
  const appRoot = new MiniElement('app-root');
  const formEl = new MiniElement('forgot-password-form');
  const emailEl = new MiniElement('forgot-email');
  const errEl = new MiniElement('forgot-error-msg');
  const successEl = new MiniElement('forgot-success-msg');
  const submitBtn = new MiniElement('forgot-submit-btn');
  submitBtn.textContent = 'Send Reset Link';
  errEl.classList.add('hidden');
  successEl.classList.add('hidden');

  domMap.set('app-root', appRoot);
  domMap.set('forgot-password-form', formEl);
  domMap.set('forgot-email', emailEl);
  domMap.set('forgot-error-msg', errEl);
  domMap.set('forgot-success-msg', successEl);
  domMap.set('forgot-submit-btn', submitBtn);

  const origReq = API.auth.requestPasswordReset;
  let capturedEmail = null;
  API.auth.requestPasswordReset = async (email) => {
    capturedEmail = email;
    return {
      success: true,
      detail: 'If an eligible account exists for this email, password reset instructions will be sent.',
    };
  };

  try {
    Router.renderAuthScreen('forgot-password');
    assert.ok(appRoot.innerHTML.includes('id="forgot-password-form"'), 'forgot password form rendered');
    assert.ok(appRoot.innerHTML.includes('id="forgot-email"'), 'email input rendered');
    assert.ok(appRoot.innerHTML.includes('href="#login"'), 'back to login link rendered');

    emailEl.value = '  Teacher@Alimaama.edu  ';
    await formEl.dispatch('submit');

    assert.equal(capturedEmail, 'teacher@alimaama.edu');
    assert.equal(successEl.classList.contains('hidden'), false);
    assert.match(successEl.textContent, /If an eligible account exists/i);
    assert.equal(errEl.classList.contains('hidden'), true);
    assert.equal(submitBtn.disabled, false);
  } finally {
    API.auth.requestPasswordReset = origReq;
  }
});

test('Reset Password screen parses uid/token, scrubs URL via history.replaceState, and never persists secrets', async () => {
  resetEnv();
  const appRoot = new MiniElement('app-root');
  const formEl = new MiniElement('reset-password-form');
  const newPassEl = new MiniElement('reset-new-password');
  const confPassEl = new MiniElement('reset-confirm-password');
  const errEl = new MiniElement('reset-error-msg');
  const successEl = new MiniElement('reset-success-msg');
  const successTextEl = new MiniElement('reset-success-text');
  const submitBtn = new MiniElement('reset-submit-btn');
  submitBtn.textContent = 'Reset Password';
  errEl.classList.add('hidden');
  successEl.classList.add('hidden');

  domMap.set('app-root', appRoot);
  domMap.set('reset-password-form', formEl);
  domMap.set('reset-new-password', newPassEl);
  domMap.set('reset-confirm-password', confPassEl);
  domMap.set('reset-error-msg', errEl);
  domMap.set('reset-success-msg', successEl);
  domMap.set('reset-success-text', successTextEl);
  domMap.set('reset-submit-btn', submitBtn);

  const origConfirm = API.auth.confirmPasswordReset;
  const submitted = [];
  API.auth.confirmPasswordReset = async (uid, token, newPassword, confirmPassword) => {
    submitted.push({ uid, token, newPassword, confirmPassword });
    return {
      success: true,
      detail: 'Your password has been reset successfully. You can now sign in with your new password.',
    };
  };

  try {
    window.location.hash = '#reset-password?uid=dXNlci0x&token=secret-tok-999';
    Router.renderAuthScreen('reset-password', 'uid=dXNlci0x&token=secret-tok-999');

    // URL scrubbed immediately
    assert.equal(replaceStateCalls.length, 1);
    assert.equal(replaceStateCalls[0].url, '/#reset-password');
    assert.equal(window.location.hash, '#reset-password');

    // Token must never be rendered into DOM HTML or persisted to storage
    assert.equal(appRoot.innerHTML.includes('secret-tok-999'), false);
    assert.equal(appRoot.innerHTML.includes('dXNlci0x'), false);
    assert.ok(appRoot.innerHTML.includes('id="reset-password-form"'));

    // Mismatched password validation
    newPassEl.value = 'ValidNewPass!2027';
    confPassEl.value = 'DifferentPass!2027';
    await formEl.dispatch('submit');
    assert.equal(submitted.length, 0);
    assert.equal(errEl.classList.contains('hidden'), false);
    assert.match(errEl.textContent, /do not match/i);

    // Valid password confirmation
    confPassEl.value = 'ValidNewPass!2027';
    await formEl.dispatch('submit');
    assert.equal(submitted.length, 1);
    assert.deepEqual(submitted[0], {
      uid: 'dXNlci0x',
      token: 'secret-tok-999',
      newPassword: 'ValidNewPass!2027',
      confirmPassword: 'ValidNewPass!2027',
    });
    assert.equal(successEl.classList.contains('hidden'), false);
    assert.equal(formEl.classList.contains('hidden'), true);
    assert.match(successTextEl.textContent, /reset successfully/i);

    // Zero localStorage/sessionStorage persistence of passwords or tokens
    const dumpedLocal = localStore._dump();
    const dumpedSession = sessionStore._dump();
    assert.equal(dumpedLocal.includes('secret-tok-999'), false);
    assert.equal(dumpedLocal.includes('ValidNewPass!2027'), false);
    assert.equal(dumpedSession.includes('secret-tok-999'), false);
    assert.equal(dumpedSession.includes('ValidNewPass!2027'), false);
  } finally {
    API.auth.confirmPasswordReset = origConfirm;
  }
});

test('Reset Password screen without uid/token renders invalid-link notice and no form', () => {
  resetEnv();
  const appRoot = new MiniElement('app-root');
  domMap.set('app-root', appRoot);

  Router.renderAuthScreen('reset-password', '');
  assert.ok(appRoot.innerHTML.includes('id="reset-link-invalid-notice"'));
  assert.equal(appRoot.innerHTML.includes('id="reset-password-form"'), false);
  assert.ok(appRoot.innerHTML.includes('href="#forgot-password"'));
  assert.ok(appRoot.innerHTML.includes('href="#login"'));
});

test('Reset Password handles expired/invalid backend token error cleanly without exposing token', async () => {
  resetEnv();
  const origConfirm = API.auth.confirmPasswordReset;
  API.auth.confirmPasswordReset = async () => {
    const err = new Error('This password reset link is invalid or has expired. Please request a new password reset.');
    err.status = 400;
    throw err;
  };
  try {
    const res = await Auth.confirmPasswordReset('uid-1', 'expired-tok-secret', 'StrongPass!2027', 'StrongPass!2027');
    assert.equal(res.success, false);
    assert.match(res.error, /invalid or has expired/i);
    assert.equal(res.error.includes('expired-tok-secret'), false);
  } finally {
    API.auth.confirmPasswordReset = origConfirm;
  }
});

test('Existing login behavior remains intact and still uses backend JWT authentication', async () => {
  resetEnv();
  const origLogin = API.auth.login;
  API.auth.login = async (email, password) => {
    assert.equal(email, 'admin@alimaama.edu');
    assert.equal(password, 'ValidLoginPass!2026');
    return {
      access: 'jwt-access-token-sample',
      user: {
        id: 'u-admin-1',
        email: 'admin@alimaama.edu',
        full_name: 'Admin User',
        role: 'ADMIN',
        status: 'Active',
        is_active: true,
        is_superuser: true,
        effective_permissions: {},
      },
    };
  };
  try {
    const res = await Auth.login('admin@alimaama.edu', 'ValidLoginPass!2026', false);
    assert.equal(res.success, true);
    assert.equal(res.user.role, 'ADMIN');
    assert.equal(ApiClient.getAccessToken(), 'jwt-access-token-sample');
  } finally {
    API.auth.login = origLogin;
  }
});
