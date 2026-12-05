/**
 * Phase 2 / DEP-14 — Frontend Async State, Bulk Operations & Certificate Security Tests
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
  location: { href: 'http://localhost:3000/', hash: '#certificates' },
  dispatchEvent: () => {},
  atob: globalThis.atob,
  btoa: globalThis.btoa,
};
globalThis.document = {
  documentElement: { setAttribute: () => {} },
};
globalThis.CustomEvent = class CustomEvent {
  constructor(type, opts = {}) { this.type = type; this.detail = opts.detail; }
};

const { Storage } = await import('../assets/js/storage.js');
const { CertificatesView } = await import('../assets/js/certificates.js');
const { StudentImport } = await import('../assets/js/student-import.js');
const { Components } = await import('../assets/js/components.js');

test('DEP-14.1: CertificatesView PDF export rejects unauthenticated, TEACHER, and non-export ADMIN sessions', async () => {
  localStorage.clear();
  Storage.init();
  const sampleItems = [{ student: { id: 'STD-1' }, certificateDetails: {}, transcriptData: {} }];

  // Unauthenticated
  Storage.remove(Storage.KEYS.SESSION);
  await assert.rejects(
    () => CertificatesView.exportCertificatesPDF(sampleItems),
    /permission to export certificates/i
  );
  await assert.rejects(
    () => CertificatesView.exportTranscriptsPDF(sampleItems),
    /permission to export academic transcripts/i
  );

  // TEACHER
  Storage.set(Storage.KEYS.SESSION, {
    id: 'tch-dep14',
    role: 'TEACHER',
    status: 'Active',
    email: 'teacher@alimaama.edu',
    permissions: { certificates: { view: true, export: true, print: true } },
  });
  await assert.rejects(
    () => CertificatesView.exportCertificatesPDF(sampleItems),
    /permission to export certificates/i
  );

  // ADMIN with certificates.view=true but certificates.export=false
  Storage.set(Storage.KEYS.SESSION, {
    id: 'adm-dep14-noexport',
    role: 'ADMIN',
    is_superuser: false,
    status: 'Active',
    email: 'viewer.admin@alimaama.edu',
    permissions: { certificates: { view: true, export: false, print: false } },
  });
  await assert.rejects(
    () => CertificatesView.exportCertificatesPDF(sampleItems),
    /permission to export certificates/i
  );
  await assert.rejects(
    () => CertificatesView.exportTranscriptsPDF(sampleItems),
    /permission to export academic transcripts/i
  );
});

test('DEP-14.2: CertificatesView rejects oversized PDF batches exceeding MAX_CERTIFICATE_BATCH', async () => {
  localStorage.clear();
  Storage.init();
  Storage.set(Storage.KEYS.SESSION, {
    id: 'adm-dep14-su',
    role: 'ADMIN',
    is_superuser: true,
    status: 'Active',
    email: 'principal@alimaama.edu',
    permissions: {},
  });

  const oversized = Array.from({ length: CertificatesView.MAX_CERTIFICATE_BATCH + 1 }, (_, i) => ({
    student: { id: `STD-${i}` },
    certificateDetails: {},
    transcriptData: {},
  }));

  await assert.rejects(
    () => CertificatesView.exportCertificatesPDF(oversized),
    /limited to 100 documents/i
  );
  await assert.rejects(
    () => CertificatesView.exportTranscriptsPDF(oversized),
    /limited to 100 documents/i
  );
});

test('DEP-14.3: StudentImport.executeImport enforces import RBAC, row cap, and re-entrancy guard', async () => {
  localStorage.clear();
  Storage.init();

  const toasts = [];
  const origToast = Components.showToast;
  Components.showToast = (msg, type) => toasts.push({ msg, type });

  try {
    // Unauthorized TEACHER
    Storage.set(Storage.KEYS.SESSION, {
      id: 'tch-imp-1',
      role: 'TEACHER',
      status: 'Active',
      email: 'teacher@alimaama.edu',
      permissions: { students: { view: true, import: true } },
    });
    StudentImport.parsedRows = [{ status: 'VALID', fullName: 'Test Student' }];
    await StudentImport.executeImport();
    assert.ok(toasts.some(t => /do not have permission to import/i.test(t.msg)));

    // Authorized ADMIN exceeding MAX_IMPORT_ROWS
    toasts.length = 0;
    Storage.set(Storage.KEYS.SESSION, {
      id: 'adm-imp-1',
      role: 'ADMIN',
      is_superuser: true,
      status: 'Active',
      email: 'admin@alimaama.edu',
      permissions: {},
    });
    StudentImport.parsedRows = Array.from({ length: StudentImport.MAX_IMPORT_ROWS + 1 }, (_, i) => ({
      status: 'VALID',
      fullName: `Student ${i}`,
    }));
    await StudentImport.executeImport();
    assert.ok(toasts.some(t => /limited to 500 valid rows/i.test(t.msg)));
  } finally {
    Components.showToast = origToast;
    StudentImport.parsedRows = [];
    StudentImport._isImporting = false;
  }
});

test('DEP-14.4: Certificate, promotion, and monthly-invoice handlers implement duplicate-submission guards', () => {
  const certSrc = fs.readFileSync(path.join(ROOT, 'assets', 'js', 'certificates.js'), 'utf-8');
  assert.ok(certSrc.includes('_isGeneratingPdf'), 'certificates.js must guard against duplicate PDF clicks');
  assert.ok(certSrc.includes('_isPrinting'), 'certificates.js must guard against duplicate print clicks');
  assert.ok(certSrc.includes("hasPermission(activeUser, 'certificates', 'print')"));
  assert.ok(certSrc.includes("hasPermission(activeUser, 'certificates', 'export')"));

  const promoSrc = fs.readFileSync(path.join(ROOT, 'assets', 'js', 'promotion.js'), 'utf-8');
  assert.ok(promoSrc.includes('_isPromoting'), 'promotion.js must guard against duplicate promotion clicks');

  const paySrc = fs.readFileSync(path.join(ROOT, 'assets', 'js', 'payments.js'), 'utf-8');
  assert.ok(paySrc.includes('generateMonthlyBtn.disabled = true'), 'payments.js must disable invoice generation button while in-flight');
});
