/**
 * Phase 2 / DEP-13 — Frontend Demo Controls, Automatic Seeding & Fallback Safety Tests
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '..');

function createMockStorage() {
  const store = new Map();
  return {
    getItem(k) { return store.has(k) ? store.get(k) : null; },
    setItem(k, v) { store.set(k, String(v)); },
    removeItem(k) { store.delete(k); },
    clear() { store.clear(); },
    key(i) { return Array.from(store.keys())[i] ?? null; },
    get length() { return store.size; },
  };
}

globalThis.localStorage = createMockStorage();
globalThis.sessionStorage = createMockStorage();
globalThis.window = {
  location: { href: 'http://localhost:3000/', hash: '#login' },
  dispatchEvent: () => {},
};
globalThis.CustomEvent = class CustomEvent {
  constructor(type, opts = {}) { this.type = type; this.detail = opts.detail; }
};

const { Storage } = await import('../assets/js/storage.js');
const { Data } = await import('../assets/js/data.js');
const { Auth } = await import('../assets/js/auth.js');

test('DEP-13.1: Storage.init() initializes empty collections and NEVER auto-seeds demo users, students, or teachers', () => {
  localStorage.clear();
  delete globalThis.__ALIMAAMA_ENV__;
  delete globalThis.__ALIMAAMA_ALLOW_DEMO_SEED__;

  Storage.init();

  assert.deepEqual(Storage.get(Storage.KEYS.USERS, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.STUDENTS, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.TEACHERS, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.CLASSES, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.SUBJECTS, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.ATTENDANCE, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.EXAMINATIONS, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.PAYMENTS, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.INCOMES, []), []);
  assert.deepEqual(Storage.get(Storage.KEYS.EXPENSES, []), []);

  const settings = Storage.get(Storage.KEYS.SETTINGS, {});
  assert.equal(settings.institutionName, 'MADARASATUL AL-IMAAM');
  assert.equal(settings.contactEmail, '');
  assert.ok(!String(settings.contactEmail).includes('demo'));
});

test('DEP-13.2: Storage.isDemoModeEnabled() is false by default and Storage.resetToSeed() fails closed', () => {
  localStorage.clear();
  delete globalThis.__ALIMAAMA_ENV__;
  delete globalThis.__ALIMAAMA_ALLOW_DEMO_SEED__;

  assert.equal(Storage.isDemoModeEnabled(), false);
  assert.throws(() => Storage.resetToSeed(), /disabled by default/i);

  // Even with explicit opt-in, production mode strictly refuses seeding
  globalThis.__ALIMAAMA_ENV__ = 'production';
  assert.equal(Storage.isDemoModeEnabled(), false);
  assert.throws(
    () => Storage.resetToSeed({ allowDemoSeed: true }),
    /prohibited in production/i
  );
  delete globalThis.__ALIMAAMA_ENV__;
});

test('DEP-13.3: Storage.init() strips legacy demo contactEmail while preserving real institution settings', () => {
  localStorage.clear();
  Storage.set(Storage.KEYS.SETTINGS, {
    institutionName: 'MADARASATUL AL-IMAAM',
    contactEmail: 'admin@alimaama.demo',
    contactPhone: '063-4129440',
  });

  Storage.init();
  const updated = Storage.get(Storage.KEYS.SETTINGS);
  assert.equal(updated.contactEmail, '');
  assert.equal(updated.contactPhone, '063-4129440');

  // Legitimate non-demo email is preserved
  Storage.set(Storage.KEYS.SETTINGS, { ...updated, contactEmail: 'office@alimaama.edu' });
  Storage.init();
  assert.equal(Storage.get(Storage.KEYS.SETTINGS).contactEmail, 'office@alimaama.edu');
});

test('DEP-13.4: Data._checkPermission() and Data.getDashboardMetrics() fail closed when unauthenticated', () => {
  localStorage.clear();
  Storage.init();
  Storage.remove(Storage.KEYS.SESSION);

  assert.equal(Data._checkPermission('students', 'add'), false);
  assert.equal(Data._checkPermission('payments', 'view'), false);
  assert.equal(Data._checkPermission('settings', 'edit'), false);

  const metrics = Data.getDashboardMetrics();
  assert.equal(metrics.totalStudents, 0);
  assert.equal(metrics.totalTeachers, 0);
  assert.equal(metrics.totalRevenue ?? null, null);
  assert.equal(metrics.totalExpenses ?? null, null);
});

test('DEP-13.5: Production Settings UI and User Management UI expose zero demo reset controls or hardcoded demo passwords', () => {
  const settingsSrc = fs.readFileSync(path.join(ROOT, 'assets', 'js', 'settings.js'), 'utf-8');
  assert.ok(!settingsSrc.includes('reset-demo-btn'), 'settings.js must not expose #reset-demo-btn');
  assert.ok(!settingsSrc.includes('resetToSeed'), 'settings.js must not invoke Storage.resetToSeed()');
  assert.ok(!settingsSrc.includes("targetUser.id === 'usr-1'"), 'settings.js must not hardcode usr-1 as super-admin');

  const usersSrc = fs.readFileSync(path.join(ROOT, 'assets', 'js', 'users.js'), 'utf-8');
  assert.ok(!usersSrc.includes('DemoPass123!'), 'users.js must not hardcode DemoPass123!');
  assert.ok(!usersSrc.includes('Demo123!'), 'users.js must not hardcode Demo123!');
  assert.ok(!usersSrc.includes('alimaama.demo'), 'users.js must not use .demo placeholders');

  const teachersSrc = fs.readFileSync(path.join(ROOT, 'assets', 'js', 'teachers.js'), 'utf-8');
  assert.ok(!teachersSrc.includes('alimaama.demo'), 'teachers.js must not use .demo placeholders');
});

test('DEP-13.6: No localStorage authentication fallback or fake ADMIN role assignment', () => {
  localStorage.clear();
  Storage.init();
  // Malformed or invalid-role session in localStorage must fail closed
  Storage.set(Storage.KEYS.SESSION, { id: 'fake-1', email: 'anon@example.com', role: 'UNKNOWN' });
  assert.equal(Auth.getCurrentUser(), null);
  assert.equal(Auth.isAuthenticated(), false);
});
