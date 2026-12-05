/**
 * AL-IMAAMA Behavioral Security Regression Test Suite (SEC-01 & SEC-05)
 * Verifies actual rendered HTML/DOM output across UI modules and inspects
 * production build/archive boundaries without mutating any database records.
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import * as XLSX from 'xlsx';
import { jsPDF } from 'jspdf';

// ---------------------------------------------------------------------------
// Minimal in-memory DOM + browser globals harness (no external deps required)
// ---------------------------------------------------------------------------
const storageMap = new Map();
globalThis.localStorage = {
  getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
  setItem: (k, v) => storageMap.set(k, String(v)),
  removeItem: (k) => storageMap.delete(k),
  clear: () => storageMap.clear(),
};

class StubClassList {
  constructor() { this.set = new Set(); }
  add(...cls) { cls.forEach((c) => this.set.add(c)); }
  remove(...cls) { cls.forEach((c) => this.set.delete(c)); }
  toggle(c) { if (this.set.has(c)) { this.set.delete(c); return false; } this.set.add(c); return true; }
  contains(c) { return this.set.has(c); }
}

class StubElement {
  constructor(tag = 'div', id = '') {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.className = '';
    this.classList = new StubClassList();
    this.style = {};
    this.dataset = {};
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this._innerHTML = '';
    this.textContent = '';
    this.value = '';
    this.checked = false;
    this.disabled = false;
    this.parentNode = null;
  }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(val) { this._innerHTML = String(val); }
  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  remove() {
    if (this.parentNode) {
      this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
    }
  }
  contains(child) { return this.children.includes(child); }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] ?? null; }
  addEventListener(evt, fn) {
    if (!this.listeners[evt]) this.listeners[evt] = [];
    this.listeners[evt].push(fn);
  }
  dispatchEvent(evt) {
    const fns = this.listeners[evt.type] || [];
    for (const fn of fns) fn(evt);
    return true;
  }
  querySelector(sel) {
    if (sel === '#modal-close-btn' || sel === '.modal-backdrop') return new StubElement('button');
    return null;
  }
  querySelectorAll() { return []; }
  focus() {}
  scrollIntoView() {}
}

const domRegistry = new Map();
const bodyEl = new StubElement('body');
const docEl = new StubElement('html');

globalThis.document = {
  body: bodyEl,
  documentElement: docEl,
  activeElement: null,
  createElement(tag) { return new StubElement(tag); },
  getElementById(id) {
    if (domRegistry.has(id)) return domRegistry.get(id);
    if (id === 'modal-close-btn') return new StubElement('button', 'modal-close-btn');
    return null;
  },
  querySelector(sel) {
    if (sel === '#modal-close-btn' || sel === '.modal-backdrop') return new StubElement('button');
    return null;
  },
  querySelectorAll() { return []; },
  addEventListener() {},
};

globalThis.window = {
  __API_BASE_URL__: '/api/v1',
  location: { hash: '#dashboard', reload() {} },
  innerWidth: 1280,
  addEventListener() {},
  dispatchEvent() { return true; },
  scrollTo() {},
  print() {},
  atob: (str) => Buffer.from(str, 'base64').toString('binary'),
  btoa: (str) => Buffer.from(str, 'binary').toString('base64'),
};
globalThis.history = { pushState() {} };

// Dynamic imports after globals are configured
const { Components, escapeHtml, trustedHtml, isTrustedHtml, renderSafeHtml, sanitizeUrl, neutralizeSpreadsheetFormula } = await import('../assets/js/components.js');
const { Data } = await import('../assets/js/data.js');
const { Auth } = await import('../assets/js/auth.js');
const { Permissions } = await import('../assets/js/permissions.js');
const { DashboardView } = await import('../assets/js/dashboard.js');
const { StudentsView } = await import('../assets/js/students.js');
const { TeachersView } = await import('../assets/js/teachers.js');
const { UsersView } = await import('../assets/js/users.js');
const { AttendanceView } = await import('../assets/js/attendance.js');
const { ExaminationsView } = await import('../assets/js/examinations.js');
const { PaymentsView } = await import('../assets/js/payments.js');
const { ReportsView } = await import('../assets/js/reports.js');
const { SettingsView } = await import('../assets/js/settings.js');
const { AcademicYearsView } = await import('../assets/js/academic-years.js');
const { StudentImport } = await import('../assets/js/student-import.js');
const { LandingView } = await import('../assets/js/landing.js');
const { Router } = await import('../assets/js/router.js');

// Capture rendered modal HTML via Components.openModal without mutating production logic
let lastModal = null;
const origOpenModal = Components.openModal.bind(Components);
Components.openModal = function (contentHtml, title = '', options = {}) {
  const modal = origOpenModal(contentHtml, title, options);
  lastModal = {
    title,
    contentHtml,
    fullHtml: modal.innerHTML,
  };
  return modal;
};

// Reusable XSS test payloads
const IMG_XSS = '<img src=x onerror=alert("XSS_IMG")>';
const SVG_XSS = '<svg/onload=alert("XSS_SVG")>';
const SCRIPT_XSS = '<script>alert("XSS_SCRIPT")</script>';
const ATTR_BREAKOUT = '" autofocus onfocus="alert(1)" x="';

function assertNeutralized(html, rawNeedle, escapedNeedle, label) {
  assert.ok(
    !html.includes(rawNeedle),
    `${label}: unescaped XSS marker "${rawNeedle}" leaked into rendered HTML`
  );
  if (escapedNeedle) {
    assert.ok(
      html.includes(escapedNeedle),
      `${label}: expected escaped content "${escapedNeedle}" to be present in rendered HTML`
    );
  }
}

function withPatched(obj, overrides, fn) {
  const originals = {};
  for (const key of Object.keys(overrides)) {
    originals[key] = obj[key];
    obj[key] = overrides[key];
  }
  try {
    return fn();
  } finally {
    for (const key of Object.keys(overrides)) {
      obj[key] = originals[key];
    }
  }
}

// ===========================================================================
// SEC-01 — Production Source Exposure Checks
// ===========================================================================
test('SEC-01: No static ZIP source archive exists in public/ and vite.config.ts excludes backend/backup files', () => {
  assert.equal(
    fs.existsSync('public/AL-IMAAMA-Complete-Project.zip'),
    false,
    'public/AL-IMAAMA-Complete-Project.zip must not exist'
  );

  // Recursively ensure no .zip archives exist under public/
  const walk = (dir) => {
    const results = [];
    if (!fs.existsSync(dir)) return results;
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) results.push(...walk(full));
      else results.push(full);
    }
    return results;
  };
  const publicZips = walk('public').filter((f) => /\.zip$/i.test(f));
  assert.deepEqual(publicZips, [], `Unexpected ZIP archives in public/: ${publicZips.join(', ')}`);

  const viteConfig = fs.readFileSync('vite.config.ts', 'utf8');
  assert.ok(viteConfig.includes("'backend'"), 'EXCLUDED_DIRS must exclude backend/');
  assert.ok(viteConfig.includes(".endsWith('.py')"), 'Archive filter must exclude .py files');
  assert.ok(viteConfig.includes('\\.bak\\d*$'), 'Archive filter must exclude .bak and .bak2 backup files');
  assert.ok(viteConfig.includes('alimaamaProductionDistSanitizerPlugin'), 'Production dist sanitizer plugin must be present');
  assert.ok(viteConfig.includes('configurePreviewServer'), 'Preview server must explicitly return 404 for forbidden archive/source paths');
});

// ===========================================================================
// SEC-05 — Shared Components (confirmDialog, showToast, emptyState, showReceiptModal, sanitizeUrl)
// ===========================================================================
test('SEC-05: Components.confirmDialog escapes raw message, title, and button labels', () => {
  domRegistry.clear();
  const confirmBtn = new StubElement('button', 'confirm-action-btn');
  const cancelBtn = new StubElement('button', 'confirm-cancel-btn');
  domRegistry.set('confirm-action-btn', confirmBtn);
  domRegistry.set('confirm-cancel-btn', cancelBtn);

  Components.confirmDialog({
    title: `Delete ${IMG_XSS}`,
    message: `<strong>Unsafe</strong> ${SVG_XSS}`,
    confirmText: `Confirm ${IMG_XSS}`,
    cancelText: `Cancel ${SCRIPT_XSS}`,
    onConfirm: () => {},
  });

  assert.ok(lastModal, 'confirmDialog must invoke openModal');
  assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'confirmDialog title/confirmText');
  assertNeutralized(lastModal.fullHtml, '<svg/onload=', '&lt;svg/onload=', 'confirmDialog raw message');
  assertNeutralized(lastModal.fullHtml, '<strong>Unsafe</strong>', '&lt;strong&gt;Unsafe&lt;/strong&gt;', 'confirmDialog raw HTML in message');
  assertNeutralized(lastModal.fullHtml, '<script>', '&lt;script&gt;', 'confirmDialog cancelText');

  // Verify genuine trustedHtml tagged template preserves trusted wrapper while auto-escaping payload
  Components.confirmDialog({
    title: 'Confirm Action',
    messageHtml: trustedHtml`Remove <strong>${IMG_XSS}</strong>?`,
    onConfirm: () => {},
  });
  assert.ok(lastModal.fullHtml.includes('<strong>&lt;img src=x'), 'trustedHtml should preserve trusted wrapper while auto-escaping interpolated payload');
  assert.ok(!lastModal.fullHtml.includes('<img src=x'), 'trustedHtml must not allow raw payload');
});

test('SEC-05 (FIX 1): trustedHtml cannot be forged by strings, JSON objects, or cloned tokens', () => {
  domRegistry.clear();
  domRegistry.set('confirm-action-btn', new StubElement('button', 'confirm-action-btn'));
  domRegistry.set('confirm-cancel-btn', new StubElement('button', 'confirm-cancel-btn'));

  // 1. Direct function invocation with arbitrary strings or non-template arrays must throw
  assert.throws(() => trustedHtml(IMG_XSS), TypeError, 'Direct string call to trustedHtml must throw');
  assert.throws(() => trustedHtml([IMG_XSS]), TypeError, 'Unfrozen array call to trustedHtml must throw');

  // 2. Genuine token passes isTrustedHtml and renders safely
  const genuine = trustedHtml`<span class="badge">${IMG_XSS}</span>`;
  assert.equal(isTrustedHtml(genuine), true);
  assert.equal(renderSafeHtml(genuine), `<span class="badge">${escapeHtml(IMG_XSS)}</span>`);

  // 3. Ordinary strings starting with '<' are escaped
  assert.equal(isTrustedHtml(IMG_XSS), false);
  assert.equal(renderSafeHtml(IMG_XSS), escapeHtml(IMG_XSS));

  // 4. Forged JSON-deserialized objects and cloned tokens are rejected and escaped
  const forgedJson = JSON.parse('{"__trustedHtml":true,"html":"<img src=x onerror=alert(1)>"}');
  const forgedClone = { ...genuine, __trustedHtml: true, html: SVG_XSS };
  const forgedProto = Object.create(genuine);
  for (const fake of [forgedJson, forgedClone, forgedProto]) {
    assert.equal(isTrustedHtml(fake), false, 'Forged object must fail isTrustedHtml');
    const rendered = renderSafeHtml(fake);
    assert.ok(!rendered.includes('<img') && !rendered.includes('<svg'), 'Forged object must not emit raw HTML');
  }

  // 5. Forged object passed to confirmDialog cannot inject HTML
  Components.confirmDialog({
    title: 'Forged Confirm',
    messageHtml: forgedJson,
    onConfirm: () => {},
  });
  assert.ok(!lastModal.fullHtml.includes('<img src=x onerror=alert(1)>'), 'confirmDialog must reject forged messageHtml object');

  // 6. Forged report cell object in student/class data cannot inject HTML into ReportsView
  const container = new StubElement('div');
  const adminUser = { id: 'u1', fullName: 'Admin', email: 'admin@test.edu', role: 'ADMIN' };
  withPatched(Auth, { getCurrentUser: () => adminUser }, () =>
    withPatched(Permissions, {
      isAdmin: () => true,
      canAccessReport: () => true,
      canAccessSubReport: () => true,
      getAllowedClassesForUser: () => [{ id: 'c1', name: forgedJson, academicYear: '2026-2027' }],
    }, () =>
      withPatched(Data, {
        getSettings: () => ({ institutionName: 'School', address: 'Hargeisa', contactPhone: '063-4129440', academicYear: '2026-2027', currencySymbol: '$' }),
        getClasses: () => [{ id: 'c1', name: forgedJson, academicYear: '2026-2027', section: 'A' }],
        getStudents: () => [{
          id: 's1',
          admissionNumber: 'ADM-1',
          fullName: forgedJson,
          gender: 'Male',
          dateOfBirth: '2014-01-01',
          parentPhone: '+252 63 000000',
          classId: 'c1',
          registrationDate: '2026-09-01',
          status: 'Active',
        }],
        getTeachers: () => [],
        getSubjects: () => [],
        getAttendance: () => [],
        getExams: () => [],
        getPayments: () => [],
        getPromotions: () => [],
        getIncome: () => [],
        getExpenses: () => [],
        getMonthlyFeeLedger: () => [],
        getFinancialSummary: () => ({ totalIncome: 0, totalExpenses: 0, netBalance: 0 }),
        getAcademicYears: () => ['2026-2027'],
      }, () => {
        ReportsView.render(container);
      })
    )
  );
  assert.ok(!container.innerHTML.includes('<img src=x onerror=alert(1)>'), 'ReportsView must not execute forged report cell objects');
});

test('SEC-05: Components.showToast escapes toast messages and emptyState escapes title/description', () => {
  domRegistry.clear();
  const toastContainer = new StubElement('div', 'toast-container');
  domRegistry.set('toast-container', toastContainer);

  Components.showToast(`Saved ${IMG_XSS} & ${SCRIPT_XSS}`, 'success', 0);
  assert.equal(toastContainer.children.length, 1);
  const toastHtml = toastContainer.children[0].innerHTML;
  assertNeutralized(toastHtml, '<img src=x', '&lt;img src=x', 'showToast img');
  assertNeutralized(toastHtml, '<script>', '&lt;script&gt;', 'showToast script');

  const emptyHtml = Components.emptyState(IMG_XSS, SVG_XSS);
  assertNeutralized(emptyHtml, '<img src=x', '&lt;img src=x', 'emptyState title');
  assertNeutralized(emptyHtml, '<svg/onload=', '&lt;svg/onload=', 'emptyState description');
});

test('SEC-05: Components.showReceiptModal escapes institution settings, currency, student/payment fields, and recordedBy', () => {
  domRegistry.clear();
  domRegistry.set('receipt-print-btn', new StubElement('button', 'receipt-print-btn'));
  domRegistry.set('receipt-pdf-btn', new StubElement('button', 'receipt-pdf-btn'));

  Components.showReceiptModal(
    {
      transactionRef: `TX-${IMG_XSS}`,
      paymentDate: '2026-10-01',
      feeCategory: `Tuition ${SVG_XSS}`,
      paymentMethod: `Cash ${SCRIPT_XSS}`,
      month: 'October 2026',
      amountDue: 50,
      amountPaid: 50,
      recordedBy: `Admin ${IMG_XSS}`,
    },
    {
      fullName: `Student ${IMG_XSS}`,
      admissionNumber: `ADM-${SVG_XSS}`,
      parentPhone: `+252 ${ATTR_BREAKOUT}`,
    },
    { name: `Grade 1 ${IMG_XSS}` },
    {
      institutionName: `School ${SCRIPT_XSS}`,
      address: `Campus ${IMG_XSS}`,
      contactPhone: `063-${SVG_XSS}`,
      currencySymbol: `$${IMG_XSS}`,
    }
  );

  assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'showReceiptModal img');
  assertNeutralized(lastModal.fullHtml, '<svg/onload=', '&lt;svg/onload=', 'showReceiptModal svg');
  assertNeutralized(lastModal.fullHtml, '<script>', '&lt;script&gt;', 'showReceiptModal script');
});

test('SEC-05 (FIX 2): sanitizeUrl enforces strict protocol allowlist and closes backslash/control-char bypasses', () => {
  // Unsafe schemes
  assert.equal(sanitizeUrl('javascript:alert(1)'), '#');
  assert.equal(sanitizeUrl('  JaVaScRiPt:alert(1)'), '#');
  assert.equal(sanitizeUrl('javascript://%0aalert(1)'), '#');
  assert.equal(sanitizeUrl('data:text/html,<script>alert(1)</script>'), '#');
  assert.equal(sanitizeUrl('vbscript:msgbox(1)'), '#');
  assert.equal(sanitizeUrl('ftp://files.example/secret'), '#');

  // Protocol-relative & backslash bypasses
  assert.equal(sanitizeUrl('//evil.example/steal'), '#');
  assert.equal(sanitizeUrl('/\\evil.com'), '#');
  assert.equal(sanitizeUrl('\\\\evil.com'), '#');
  assert.equal(sanitizeUrl('/students\\..\\evil'), '#');

  // Control characters & attribute/quote breakouts
  assert.equal(sanitizeUrl('https://alimaama.edu/\x00evil'), '#');
  assert.equal(sanitizeUrl('https://alimaama.edu/\r\nSet-Cookie:a=1'), '#');
  assert.equal(sanitizeUrl('https://alimaama.edu/?x=" onclick="alert(1)'), '#');
  assert.equal(sanitizeUrl('#dashboard" onclick="alert(1)'), '#');
  assert.equal(sanitizeUrl('tel:063" onclick="alert(1)', ['tel:']), '#');
  assert.equal(sanitizeUrl('mailto:info@school.org" onclick="alert(1)', ['mailto:']), '#');

  // Legitimate URLs and same-origin relative paths
  assert.equal(sanitizeUrl('https://alimaama.edu/about'), 'https://alimaama.edu/about');
  assert.equal(sanitizeUrl('http://localhost:3000/app'), 'http://localhost:3000/app');
  assert.equal(sanitizeUrl('tel:+252-63-4129440', ['tel:']), 'tel:+252-63-4129440');
  assert.equal(sanitizeUrl('tel:+252 63 412 9440', ['tel:']), 'tel:+252634129440');
  assert.equal(sanitizeUrl('mailto:info@alimaama.edu', ['mailto:']), 'mailto:info@alimaama.edu');
  assert.equal(sanitizeUrl('#dashboard'), '#dashboard');
  assert.equal(sanitizeUrl('/students'), '/students');
  assert.equal(sanitizeUrl('/assets/logo.png'), '/assets/logo.png');
});

test('SEC-05 (FIX 3): CSV, Excel, and PDF exports unwrap trustedHtml cleanly, decode entities, and never execute untrusted HTML', async () => {
  const readableName = "O'Brien & Sons <2026>";
  const styledName = trustedHtml`<span class="font-semibold text-slate-900">${readableName}</span>`;
  const statusBadge = trustedHtml`<span class="inline-flex px-2 py-0.5 rounded">Present</span>`;
  const xssPayload = '<img src=x onerror="globalThis.__exportXssExecuted=true">SafeLabel';
  const styledXss = trustedHtml`<span class="font-bold">${xssPayload}</span>`;

  globalThis.__exportXssExecuted = false;

  // 1. stripHtml preserves readable plain text for both trustedHtml and plain strings
  assert.equal(Components.stripHtml(styledName), "O'Brien & Sons <2026>");
  assert.equal(Components.stripHtml(statusBadge), 'Present');
  assert.equal(Components.stripHtml(readableName), "O'Brien & Sons <2026>");
  assert.equal(Components.stripHtml('<strong>Paid</strong>'), 'Paid');
  assert.equal(Components.stripHtml(xssPayload), 'SafeLabel');
  assert.equal(Components.stripHtml(styledXss), xssPayload);

  // 2. CSV export unwraps trustedHtml (never outputs [object Object]) and decodes entities
  const origDoc = globalThis.document;
  globalThis.document = undefined;
  let csvOutput = '';
  try {
    csvOutput = Components.exportToCSV(
      'audit_test.csv',
      ['Student Name', 'Status', 'Plain Name', 'Raw Tag'],
      [[styledName, statusBadge, readableName, xssPayload]]
    );
  } finally {
    globalThis.document = origDoc;
  }
  assert.ok(!csvOutput.includes('[object Object]'), `CSV must not contain [object Object]: ${csvOutput}`);
  assert.ok(!csvOutput.includes('&#39;') && !csvOutput.includes('&amp;') && !csvOutput.includes('&lt;'), `CSV must decode HTML entities: ${csvOutput}`);
  assert.ok(csvOutput.includes("O'Brien & Sons <2026>"), `CSV must preserve readable name: ${csvOutput}`);
  assert.ok(csvOutput.includes('Present'), `CSV must preserve badge text: ${csvOutput}`);
  assert.ok(csvOutput.includes('SafeLabel') && !csvOutput.includes('<img'), `CSV must strip untrusted HTML tags while keeping text: ${csvOutput}`);

  // 3. Excel (.xlsx) export writes readable values to a real workbook (in OS temp dir, cleaned up immediately)
  const tmpXlsx = path.join(os.tmpdir(), `alimaama_export_test_${Date.now()}.xlsx`);
  if (typeof XLSX.set_fs === 'function') XLSX.set_fs(fs);
  const origDocXlsx = globalThis.document;
  globalThis.document = undefined;
  try {
    Components.exportToExcel(
      tmpXlsx,
      'AuditSheet',
      [{ label: 'Student Name' }, { label: 'Status' }, { label: 'Plain Name' }],
      [[styledName, statusBadge, readableName]]
    );
    const wb = XLSX.read(fs.readFileSync(tmpXlsx), { type: 'buffer' });
    const rows = XLSX.utils.sheet_to_json(wb.Sheets['AuditSheet'], { header: 1 });
    assert.deepEqual(rows[0], ['Student Name', 'Status', 'Plain Name']);
    assert.deepEqual(rows[1], ["O'Brien & Sons <2026>", 'Present', "O'Brien & Sons <2026>"]);
  } finally {
    globalThis.document = origDocXlsx;
    if (fs.existsSync(tmpXlsx)) fs.unlinkSync(tmpXlsx);
  }

  // 4. PDF export preserves readable values and never executes HTML (intercept jsPDF.API.save)
  const origSave = jsPDF.API.save;
  const origLoadLogo = Components._loadLogoDataUrl;
  let capturedPdfRaw = '';
  jsPDF.API.save = function () {
    capturedPdfRaw = this.output();
  };
  Components._loadLogoDataUrl = async () => null;
  try {
    await Components.exportToPDF({
      filename: 'audit_test.pdf',
      reportTitle: 'Export Regression Check',
      headers: [{ label: 'Student Name' }, { label: 'Status' }],
      rows: [[styledName, statusBadge]],
      summaryItems: [{ label: 'Sample', value: styledName }],
    });
  } finally {
    jsPDF.API.save = origSave;
    Components._loadLogoDataUrl = origLoadLogo;
  }
  assert.ok(capturedPdfRaw.includes("O'Brien & Sons <2026>"), 'PDF output must contain readable decoded text');
  assert.ok(capturedPdfRaw.includes('Present'), 'PDF output must contain badge text');
  assert.ok(!capturedPdfRaw.includes('[object Object]'), 'PDF output must not contain [object Object]');
  assert.ok(!capturedPdfRaw.includes('&amp;') && !capturedPdfRaw.includes('&#39;'), 'PDF output must not contain encoded HTML entities');
  assert.equal(globalThis.__exportXssExecuted, false, 'Untrusted HTML must never execute during export');
});

test('CWE-1236: CSV and Excel exports neutralize formula injection while preserving numbers, dates, and rich text', () => {
  const sampleDate = new Date('2026-10-01T00:00:00.000Z');
  const unicodeRichText = 'O\'Brien & Sons, "Hargeisa" — العربية <2026>';
  const multilineText = 'Transferred, class "A"\nand continuing';
  const trustedFormula = trustedHtml`<span class="font-bold">${'=1+1'}</span>`;
  const trustedUnicode = trustedHtml`<span>${unicodeRichText}</span>`;

  // Unit checks on neutralizeSpreadsheetFormula helper
  assert.equal(neutralizeSpreadsheetFormula('=1+1'), "'=1+1");
  assert.equal(neutralizeSpreadsheetFormula('+SUM(A1:A2)'), "'+SUM(A1:A2)");
  assert.equal(neutralizeSpreadsheetFormula('-1+2'), "'-1+2");
  assert.equal(neutralizeSpreadsheetFormula('@SUM(A1:A2)'), "'@SUM(A1:A2)");
  assert.equal(neutralizeSpreadsheetFormula('   =1+1'), "'   =1+1");
  assert.equal(neutralizeSpreadsheetFormula('\t=1+1'), "'\t=1+1");
  assert.equal(neutralizeSpreadsheetFormula('\r\n+SUM(A1:A2)'), "'\r\n+SUM(A1:A2)");
  assert.equal(neutralizeSpreadsheetFormula('\x00=1+1'), "'\x00=1+1");
  assert.equal(neutralizeSpreadsheetFormula('\x07@SUM(A1:A2)'), "'\x07@SUM(A1:A2)");
  assert.equal(neutralizeSpreadsheetFormula('\tLeadingTab'), "'\tLeadingTab");
  assert.equal(neutralizeSpreadsheetFormula('Amina Yusuf'), 'Amina Yusuf');
  assert.equal(neutralizeSpreadsheetFormula('2026-10-01'), '2026-10-01');
  assert.equal(neutralizeSpreadsheetFormula(unicodeRichText), unicodeRichText);

  const headers = [
    'FormulaEq', 'FormulaPlus', 'FormulaMinusText', 'FormulaAt',
    'LeadSpaceFormula', 'LeadTabFormula', 'LeadCtrlFormula', 'EntityFormula',
    'TrustedFormula', 'NegNum', 'PosNum', 'Zero',
    'DateObj', 'DateStr', 'OrdinaryText', 'UnicodeRich', 'Multiline', 'TrustedUnicode'
  ];
  const row = [
    '=1+1', '+SUM(A1:A2)', '-1+2', '@SUM(A1:A2)',
    '   =1+1', '\t=1+1', '\x00=1+1', '&#61;1+1',
    trustedFormula, -42.5, 123.45, 0,
    sampleDate, '2026-10-01', 'Amina Yusuf', unicodeRichText, multilineText, trustedUnicode
  ];

  // 1. Verify actual generated CSV output
  const origDoc = globalThis.document;
  globalThis.document = undefined;
  let csvOut = '';
  try {
    csvOut = Components.exportToCSV('cwe1236.csv', headers, [row], null, {
      institutionName: '=EVIL_INST()',
      reportTitle: '+ReportTitle',
    });
  } finally {
    globalThis.document = origDoc;
  }

  // Metadata formula headers neutralized
  assert.ok(csvOut.includes("'=EVIL_INST() — AL-IMAAMA"), `CSV meta institution must be neutralized: ${csvOut}`);
  assert.ok(csvOut.includes("'+ReportTitle"), `CSV meta title must be neutralized: ${csvOut}`);

  // All formula triggers neutralized
  assert.ok(csvOut.includes("'=1+1"), 'CSV must neutralize =1+1');
  assert.ok(csvOut.includes("'+SUM(A1:A2)"), 'CSV must neutralize +SUM(A1:A2)');
  assert.ok(csvOut.includes("'-1+2"), 'CSV must neutralize -1+2 text');
  assert.ok(csvOut.includes("'@SUM(A1:A2)"), 'CSV must neutralize @SUM(A1:A2)');
  assert.ok(csvOut.includes("'   =1+1"), 'CSV must neutralize leading spaces before formula');
  assert.ok(csvOut.includes("'\t=1+1"), 'CSV must neutralize leading tab before formula');
  assert.ok(csvOut.includes("'\x00=1+1"), 'CSV must neutralize leading control char before formula');

  // Numbers, zero, dates, ordinary text, commas/quotes/Unicode/multiline preserved
  assert.ok(csvOut.includes(',-42.5,123.45,0,2026-10-01T00:00:00.000Z,2026-10-01,Amina Yusuf,'), `CSV must preserve numbers, zero, dates, ordinary text: ${csvOut}`);
  assert.ok(csvOut.includes('"O\'Brien & Sons, ""Hargeisa"" — العربية <2026>"'), 'CSV must preserve commas, quotes, Unicode, and angle text');
  assert.ok(csvOut.includes('"Transferred, class ""A""\nand continuing"'), 'CSV must preserve multiline quoted text');

  // 2. Verify actual generated XLSX workbook by re-importing and inspecting cell types (t), values (v), and formulas (f)
  const tmpXlsx = path.join(os.tmpdir(), `alimaama_cwe1236_${Date.now()}.xlsx`);
  const origDocXlsx = globalThis.document;
  globalThis.document = undefined;
  try {
    Components.exportToExcel(tmpXlsx, 'FormulaAudit', headers, [row], null, {
      institutionName: '=EVIL_INST()',
      reportTitle: '+ReportTitle',
    });
    const wb = XLSX.read(fs.readFileSync(tmpXlsx), { type: 'buffer', cellDates: true });
    const ws = wb.Sheets['FormulaAudit'];
    assert.ok(ws, 'Worksheet FormulaAudit must exist');

    // Every single cell in the entire worksheet must have NO executable formula (cell.f === undefined)
    for (const [addr, cell] of Object.entries(ws)) {
      if (addr.startsWith('!')) continue;
      assert.equal(cell.f, undefined, `Cell ${addr} must NOT contain an executable formula (found f=${cell.f})`);
    }

    // Metadata rows (row 1 = inst, row 2 = title, row 3 = blank, row 4 = headers, row 5 = data)
    assert.equal(ws['A1'].t, 's');
    assert.equal(ws['A1'].v, "'=EVIL_INST() — AL-IMAAMA");
    assert.equal(ws['A2'].t, 's');
    assert.equal(ws['A2'].v, "'+ReportTitle");

    // Data row is row 5 (A5..R5)
    assert.equal(ws['A5'].t, 's'); assert.equal(ws['A5'].v, "'=1+1");
    assert.equal(ws['B5'].t, 's'); assert.equal(ws['B5'].v, "'+SUM(A1:A2)");
    assert.equal(ws['C5'].t, 's'); assert.equal(ws['C5'].v, "'-1+2");
    assert.equal(ws['D5'].t, 's'); assert.equal(ws['D5'].v, "'@SUM(A1:A2)");
    assert.equal(ws['E5'].t, 's'); assert.equal(ws['E5'].v, "'   =1+1");
    assert.equal(ws['F5'].t, 's'); assert.equal(ws['F5'].v, "'\t=1+1");
    assert.equal(ws['G5'].t, 's'); assert.equal(ws['G5'].v, "'\x00=1+1");
    assert.equal(ws['H5'].t, 's'); assert.equal(ws['H5'].v, "'=1+1");
    assert.equal(ws['I5'].t, 's'); assert.equal(ws['I5'].v, "'=1+1");

    // Negative number, positive number, zero preserved as true numeric cells (t === 'n')
    assert.equal(ws['J5'].t, 'n'); assert.equal(ws['J5'].v, -42.5);
    assert.equal(ws['K5'].t, 'n'); assert.equal(ws['K5'].v, 123.45);
    assert.equal(ws['L5'].t, 'n'); assert.equal(ws['L5'].v, 0);

    // Date object preserved as date/number (not formula, not quote-prefixed) and date string preserved
    assert.ok(ws['M5'].t === 'd' || ws['M5'].t === 'n', `Date cell should be date/numeric, got t=${ws['M5'].t}`);
    assert.equal(ws['N5'].t, 's'); assert.equal(ws['N5'].v, '2026-10-01');

    // Ordinary text, Unicode/quotes/commas, multiline, and trustedHtml Unicode preserved untouched
    assert.equal(ws['O5'].t, 's'); assert.equal(ws['O5'].v, 'Amina Yusuf');
    assert.equal(ws['P5'].t, 's'); assert.equal(ws['P5'].v, unicodeRichText);
    assert.equal(ws['Q5'].t, 's'); assert.equal(ws['Q5'].v, multilineText);
    assert.equal(ws['R5'].t, 's'); assert.equal(ws['R5'].v, unicodeRichText);
  } finally {
    globalThis.document = origDocXlsx;
    if (fs.existsSync(tmpXlsx)) fs.unlinkSync(tmpXlsx);
  }

  // 3. Verify StudentsView.exportToCSV and StudentImport.downloadErrorReport also neutralize formulas
  const capturedLinks = [];
  const origCreateEl = globalThis.document.createElement;
  globalThis.document.createElement = (tag) => {
    const el = origCreateEl(tag);
    el.click = () => capturedLinks.push(el.attributes.href || '');
    return el;
  };
  try {
    withPatched(Data, {
      getClasses: () => [{ id: 'c1', name: '+EvilClass' }],
    }, () => {
      StudentsView.exportToCSV([{
        id: 's1',
        admissionNumber: '=ADM1',
        fullName: '  =HYPERLINK("http://evil")',
        gender: 'Male',
        dateOfBirth: '2014-01-01',
        parentPhone: '+252 63 4129440',
        classId: 'c1',
        registrationDate: '2026-09-01',
      }]);
    });
    StudentImport.downloadErrorReport([{
      rowNum: 2,
      studentId: '@BAD',
      fullName: '-1+2',
      className: '\t=1+1',
      status: 'INVALID',
      errors: ['=CMD()'],
    }]);
  } finally {
    globalThis.document.createElement = origCreateEl;
  }

  assert.equal(capturedLinks.length, 2, 'Both direct CSV exports must trigger download');
  const studentsCsv = decodeURI(capturedLinks[0]);
  const importErrCsv = decodeURI(capturedLinks[1]);
  assert.ok(studentsCsv.includes('"\'=ADM1"'), 'StudentsView CSV must neutralize admissionNumber');
  assert.ok(studentsCsv.includes('"\'  =HYPERLINK(""http://evil"")"'), 'StudentsView CSV must neutralize leading-space formula');
  assert.ok(studentsCsv.includes('"\'+252 63 4129440"'), 'StudentsView CSV must neutralize +-prefixed phone');
  assert.ok(studentsCsv.includes('"\'+EvilClass"'), 'StudentsView CSV must neutralize class name');
  assert.ok(importErrCsv.includes('"\'@BAD"') && importErrCsv.includes('"\'-1+2"') && importErrCsv.includes('"\'\t=1+1"') && importErrCsv.includes('"\'=CMD()"'), 'StudentImport error CSV must neutralize all formula cells');
});

// ===========================================================================
// SEC-05 — ReportsView (removes startsWith('<') bypass)
// ===========================================================================
test('SEC-05: ReportsView neutralizes report cell values beginning with "<" while preserving trusted styled cells', () => {
  const container = new StubElement('div');
  const adminUser = { id: 'u1', fullName: 'Admin', email: 'admin@test.edu', role: 'ADMIN' };

  withPatched(Auth, { getCurrentUser: () => adminUser }, () =>
    withPatched(Permissions, {
      isAdmin: () => true,
      canAccessReport: () => true,
      canAccessSubReport: () => true,
      getAllowedClassesForUser: () => [{ id: 'c1', name: SVG_XSS, academicYear: '2026-2027' }],
    }, () =>
      withPatched(Data, {
        getSettings: () => ({
          institutionName: `School ${SCRIPT_XSS}`,
          address: `Addr ${IMG_XSS}`,
          contactPhone: '063-4129440',
          academicYear: '2026-2027',
          currencySymbol: `$${IMG_XSS}`,
        }),
        getClasses: () => [{ id: 'c1', name: SVG_XSS, academicYear: '2026-2027', section: 'A' }],
        getStudents: () => [{
          id: 's1',
          admissionNumber: IMG_XSS,
          fullName: IMG_XSS, // Starts directly with "<"!
          gender: 'Male',
          dateOfBirth: '2014-01-01',
          parentPhone: '+252 63 000000',
          classId: 'c1',
          registrationDate: '2026-09-01',
          status: 'Active',
        }],
        getTeachers: () => [],
        getSubjects: () => [],
        getAttendance: () => [],
        getExams: () => [],
        getPayments: () => [],
        getPromotions: () => [],
        getIncome: () => [],
        getExpenses: () => [],
        getMonthlyFeeLedger: () => [],
        getFinancialSummary: () => ({ totalIncome: 0, totalExpenses: 0, netBalance: 0 }),
        getAcademicYears: () => ['2026-2027'],
      }, () => {
        ReportsView.render(container);
      })
    )
  );

  assertNeutralized(container.innerHTML, '<img src=x', '&lt;img src=x', 'ReportsView "<"-prefixed student name');
  assertNeutralized(container.innerHTML, '<svg/onload=', '&lt;svg/onload=', 'ReportsView "<"-prefixed class name');
  assertNeutralized(container.innerHTML, '<script>', '&lt;script&gt;', 'ReportsView letterhead institutionName');
  // Confirm trustedHtml styled badges still render actual HTML tags
  assert.ok(container.innerHTML.includes('<span class="inline-block px-2 py-0.5'), 'Trusted status badge span must still render');
});

// ===========================================================================
// SEC-05 — Student, Class, Subject, Teacher, Attendance Excuse, Payment & Settings Modules
// ===========================================================================
test('SEC-05: StudentsView renders escaped student names, class names, and attendance excuse reasons', () => {
  const container = new StubElement('div');
  const adminUser = { id: 'u1', fullName: 'Admin', role: 'ADMIN' };
  const student = {
    id: 's1',
    admissionNumber: `ADM-${IMG_XSS}`,
    fullName: `Student ${IMG_XSS}`,
    gender: 'Female',
    dateOfBirth: '2015-05-05',
    parentPhone: `+252 ${ATTR_BREAKOUT}`,
    classId: 'c1',
    registrationDate: '2026-09-01',
    status: 'Active',
  };

  withPatched(Auth, { getCurrentUser: () => adminUser }, () =>
    withPatched(Permissions, {
      isAdmin: () => true,
      hasPermission: () => true,
      getAllowedClassesForUser: () => [{ id: 'c1', name: `Class ${SVG_XSS}` }],
    }, () =>
      withPatched(Data, {
        getStudents: () => [student],
        getStudentById: () => student,
        getClasses: () => [{ id: 'c1', name: `Class ${SVG_XSS}`, academicYear: '2026-2027' }],
        getSubjects: () => [{ id: 'sub1', name: `Subject ${SCRIPT_XSS}`, classId: 'c1', maxMarks: 100 }],
        getAttendance: () => [{ studentId: 's1', date: '2026-10-01', status: 'Excused', excusedReason: `Medical ${IMG_XSS}` }],
        getExaminations: () => [{
          id: 'ex1',
          classId: 'c1',
          examType: `Midterm ${SCRIPT_XSS}`,
          term: 'Term 1',
          academicYear: '2026-2027',
          marks: { s1: { sub1: 90, total: 90, average: 90 } },
        }],
        getExams: () => [{ studentId: 's1', subjectId: 'sub1', examType: 'Midterm', term: 'Term 1', academicYear: '2026-2027', marks: 90 }],
        getPayments: () => [{ studentId: 's1', paymentDate: '2026-10-01', feeCategory: `Tuition ${SVG_XSS}`, paymentMethod: 'Cash', amountPaid: 50 }],
        getPromotions: () => [{ studentId: 's1', academicYear: '2026-2027', previousClassId: 'c1', newClassId: 'c1', promotedDate: '2026-09-01' }],
        getSettings: () => ({ currencySymbol: `$${IMG_XSS}` }),
      }, () => {
        StudentsView.render(container);
        assertNeutralized(container.innerHTML, '<img src=x', '&lt;img src=x', 'StudentsView table student name');
        assertNeutralized(container.innerHTML, '<svg/onload=', '&lt;svg/onload=', 'StudentsView table class name');

        StudentsView.openStudentProfile('s1');
        assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'StudentsView profile excuse/student');
        assertNeutralized(lastModal.fullHtml, '<svg/onload=', '&lt;svg/onload=', 'StudentsView profile class/fee');
        assertNeutralized(lastModal.fullHtml, '<script>', '&lt;script&gt;', 'StudentsView profile subject');
      })
    )
  );
});

test('SEC-05: AttendanceView escapes excuse reasons and student/class names in history view', () => {
  const html = withPatched(Data, {
    getAttendance: () => [{
      id: 'att-1',
      studentId: 's1',
      classId: 'c1',
      date: '2026-10-01',
      status: 'Excused',
      excusedReason: `Doctor note ${IMG_XSS} ${ATTR_BREAKOUT}`,
      recordedAt: '2026-10-01T08:00:00Z',
    }],
    getStudents: () => [{ id: 's1', admissionNumber: 'ADM-1', fullName: `Pupil ${SVG_XSS}` }],
    getClasses: () => [{ id: 'c1', name: `Class ${SCRIPT_XSS}` }],
  }, () => AttendanceView.renderHistoryView('c1', '2026-10-01', true));

  assertNeutralized(html, '<img src=x', '&lt;img src=x', 'AttendanceView excuse reason');
  assertNeutralized(html, '<svg/onload=', '&lt;svg/onload=', 'AttendanceView student name');
  assertNeutralized(html, '<script>', '&lt;script&gt;', 'AttendanceView class name');
});

test('SEC-05: TeachersView and UsersView escape teacher names, emails, and attribute breakout attempts', () => {
  const teacher = {
    id: 't1',
    teacherCode: `TCH-${IMG_XSS}`,
    fullName: `Ustadh ${IMG_XSS}`,
    email: `teacher@test.edu${ATTR_BREAKOUT}`,
    phone: `+252 ${SVG_XSS}`,
    specialization: `Fiqh ${SCRIPT_XSS}`,
    assignedClassIds: ['c1'],
    assignedSubjectIds: ['sub1'],
    accountStatus: 'Active',
  };
  const cls = { id: 'c1', name: `Class ${SVG_XSS}`, academicYear: '2026-2027', room: `Room ${IMG_XSS}` };
  const sub = { id: 'sub1', name: `Subject ${SCRIPT_XSS}`, classId: 'c1' };
  const userObj = {
    id: 'u2',
    fullName: `Staff ${ATTR_BREAKOUT}`,
    email: `staff@test.edu${ATTR_BREAKOUT}`,
    role: 'TEACHER',
    status: 'Active',
    teacherId: 't1',
    createdAt: '2026-01-01',
  };

  domRegistry.clear();
  domRegistry.set('modal-cancel-tch', new StubElement('button', 'modal-cancel-tch'));
  domRegistry.set('teacher-form', new StubElement('form', 'teacher-form'));
  domRegistry.set('modal-cancel-usr', new StubElement('button', 'modal-cancel-usr'));
  domRegistry.set('user-form', new StubElement('form', 'user-form'));

  const container = new StubElement('div');
  withPatched(Auth, { getCurrentUser: () => ({ id: 'u1', role: 'ADMIN' }) }, () =>
    withPatched(Permissions, { isAdmin: () => true }, () =>
      withPatched(Data, {
        getTeachers: () => [teacher],
        getTeacherById: () => teacher,
        getClasses: () => [cls],
        getSubjects: () => [sub],
        getStudents: () => [],
        getUsers: () => [userObj],
      }, () => {
        TeachersView.openTeacherModal(teacher, container);
        assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'TeachersView modal fullName');
        assertNeutralized(lastModal.fullHtml, '<svg/onload=', '&lt;svg/onload=', 'TeachersView modal class checkbox');
        assertNeutralized(lastModal.fullHtml, '<script>', '&lt;script&gt;', 'TeachersView modal subject checkbox');
        assertNeutralized(lastModal.fullHtml, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'TeachersView modal attr breakout');

        UsersView.openUserModal(userObj, container);
        assertNeutralized(lastModal.fullHtml, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'UsersView modal attr breakout');
        assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'UsersView modal linked teacher');
      })
    )
  );
});

test('SEC-05: PaymentsView escapes notes, descriptions, and double-quote attribute breakouts', () => {
  domRegistry.clear();
  domRegistry.set('ie-modal-cancel', new StubElement('button', 'ie-modal-cancel'));
  domRegistry.set('ie-form', new StubElement('form', 'ie-form'));
  const container = new StubElement('div');

  withPatched(Data, {
    getSettings: () => ({ currencySymbol: `$${IMG_XSS}` }),
    getIncome: () => [{ category: `Cat ${ATTR_BREAKOUT}` }],
    getExpenses: () => [],
  }, () => {
    PaymentsView.openIncomeExpenseModal(
      'income',
      {
        id: 'inc-1',
        title: `Title ${ATTR_BREAKOUT}`,
        category: `Books ${SVG_XSS}`,
        description: `Desc ${IMG_XSS}`,
        amount: 100,
        date: '2026-10-01',
        referenceNumber: `REF-${ATTR_BREAKOUT}`,
        notes: `Notes ${SCRIPT_XSS} ${ATTR_BREAKOUT}`,
      },
      container
    );
  });

  assertNeutralized(lastModal.fullHtml, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'PaymentsView modal attr breakout');
  assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'PaymentsView modal description/currency');
  assertNeutralized(lastModal.fullHtml, '<svg/onload=', '&lt;svg/onload=', 'PaymentsView modal category');
  assertNeutralized(lastModal.fullHtml, '<script>', '&lt;script&gt;', 'PaymentsView modal notes');
});

test('SEC-05: DashboardView, SettingsView, ExaminationsView, and AcademicYearsView escape untrusted records', () => {
  const adminUser = { id: 'u1', fullName: `Admin ${IMG_XSS}`, email: 'admin@test.edu', role: 'ADMIN' };
  const container = new StubElement('div');

  withPatched(Auth, { getCurrentUser: () => adminUser }, () =>
    withPatched(Permissions, {
      isAdmin: () => true,
      hasPermission: () => true,
      summarizeUserPermissions: () => `Perms ${SVG_XSS}`,
      getAllowedClassesForUser: () => [{ id: 'c1', name: `Class ${SVG_XSS}`, academicYear: '2026-2027' }],
      getAllowedSubjectsForUser: () => [{ id: 'sub1', name: `Subject ${SCRIPT_XSS}`, classId: 'c1', maxMarks: 100 }],
      canEditSubjectMarks: () => true,
    }, () =>
      withPatched(Data, {
        getDashboardMetrics: () => ({
          totalStudents: 1,
          totalClasses: 1,
          totalTeachers: 1,
          attendancePercentage: 100,
          attendanceToday: { present: 1, absent: 0, excused: 0, total: 1 },
          monthlyFeesCollected: 50,
          totalFeeObligation: 50,
          outstandingFees: 0,
          recentStudents: [{ fullName: `Student ${IMG_XSS}`, admissionNumber: 'ADM-1', className: `Class ${SVG_XSS}`, registrationDate: '2026-09-01' }],
          recentTransactions: [{ studentName: `Student ${IMG_XSS}`, feeCategory: `Fee ${SCRIPT_XSS}`, paymentDate: '2026-09-01', amountPaid: 50 }],
          classDistribution: [{ name: `Class ${SVG_XSS}`, count: 1 }],
        }),
        getExaminations: () => [{ id: 'ex1', studentId: 's1', subjectId: 'sub1', examType: 'Midterm', score: 90, marks: 90, date: '2026-10-01' }],
        getSettings: () => ({
          institutionName: `Inst ${ATTR_BREAKOUT}`,
          address: `Addr ${IMG_XSS}`,
          contactPhone: `063-${SVG_XSS}`,
          contactEmail: `info@school.edu${ATTR_BREAKOUT}`,
          academicYear: '2026-2027',
          currentTerm: 'Term 1',
          resultCalcMethod: 'sum',
          classFeeMonthly: 45,
          schoolFeeMonthly: 35,
          currencySymbol: `$${IMG_XSS}`,
        }),
        getClasses: () => [{ id: 'c1', name: `Class ${SVG_XSS}`, academicYear: '2026-2027' }],
        getSubjects: () => [{ id: 'sub1', name: `Subject ${SCRIPT_XSS}`, classId: 'c1', maxMarks: 100 }],
        getStudents: () => [{ id: 's1', fullName: `Student ${IMG_XSS}`, admissionNumber: 'ADM-1', classId: 'c1' }],
        getStudentsByClass: () => [{ id: 's1', fullName: `Student ${IMG_XSS}`, admissionNumber: 'ADM-1', classId: 'c1' }],
        getExams: () => [],
        getUsers: () => [{ id: 'u1', fullName: `Admin ${IMG_XSS}`, email: `a@b.c${SVG_XSS}`, role: 'ADMIN', status: 'Active' }],
        getAcademicYears: () => ['2026-2027'],
        getActiveAcademicYear: () => '2026-2027',
        getAcademicYearRecords: () => [{
          id: 'ay1',
          name: `2026-2027 ${IMG_XSS} ${ATTR_BREAKOUT}`,
          startDate: '2026-09-01',
          endDate: '2027-06-30',
          status: 'ACTIVE',
          isCurrent: true,
          classesCount: 1,
          examinationsCount: 0,
        }],
        getCurrentAcademicYearRecord: () => ({
          id: 'ay1',
          name: `2026-2027 ${IMG_XSS} ${ATTR_BREAKOUT}`,
          startDate: '2026-09-01',
          endDate: '2027-06-30',
          status: 'ACTIVE',
          isCurrent: true,
          classesCount: 1,
          examinationsCount: 0,
        }),
      }, () => {
        DashboardView.renderAdminDashboard(container, adminUser, Data.getDashboardMetrics());
        assertNeutralized(container.innerHTML, '<img src=x', '&lt;img src=x', 'DashboardView student/currency');
        assertNeutralized(container.innerHTML, '<svg/onload=', '&lt;svg/onload=', 'DashboardView class');
        assertNeutralized(container.innerHTML, '<script>', '&lt;script&gt;', 'DashboardView transaction');

        SettingsView.render(container);
        assertNeutralized(container.innerHTML, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'SettingsView attr breakout');
        assertNeutralized(container.innerHTML, '<img src=x', '&lt;img src=x', 'SettingsView address/user');
        assertNeutralized(container.innerHTML, '<svg/onload=', '&lt;svg/onload=', 'SettingsView class/perms');
        assertNeutralized(container.innerHTML, '<script>', '&lt;script&gt;', 'SettingsView subject');

        ExaminationsView.render(container);
        assertNeutralized(container.innerHTML, '<img src=x', '&lt;img src=x', 'ExaminationsView student');
        assertNeutralized(container.innerHTML, '<svg/onload=', '&lt;svg/onload=', 'ExaminationsView class');
        assertNeutralized(container.innerHTML, '<script>', '&lt;script&gt;', 'ExaminationsView subject');

        AcademicYearsView.container = container;
        AcademicYearsView.renderContent();
        assertNeutralized(container.innerHTML, '<img src=x', '&lt;img src=x', 'AcademicYearsView name');
        assertNeutralized(container.innerHTML, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'AcademicYearsView data-name attr');
      })
    )
  );
});

test('SEC-05: StudentImport.renderPreviewStep escapes CSV/XLSX filenames, cells, and title error attributes', () => {
  domRegistry.clear();
  StudentImport.selectedFile = { name: `import_${IMG_XSS}.csv` };
  StudentImport.validationSummary = { total: 1, valid: 0, invalid: 1, duplicate: 0 };
  StudentImport.parsedRows = [{
    rowNum: 2,
    studentId: `STU-${SVG_XSS}`,
    fullName: `CSV Student ${IMG_XSS}`,
    gender: `Male ${SCRIPT_XSS}`,
    dateOfBirth: 'bad-date',
    parentPhone: `+252 ${ATTR_BREAKOUT}`,
    className: `Unknown ${SVG_XSS}`,
    registrationDate: '2026-09-01',
    status: 'INVALID',
    errors: [`Class "${ATTR_BREAKOUT}" ${IMG_XSS} not found`],
  }];

  StudentImport.renderPreviewStep();
  assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'StudentImport filename/name/error');
  assertNeutralized(lastModal.fullHtml, '<svg/onload=', '&lt;svg/onload=', 'StudentImport studentId/class');
  assertNeutralized(lastModal.fullHtml, '<script>', '&lt;script&gt;', 'StudentImport gender');
  assertNeutralized(lastModal.fullHtml, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'StudentImport title attr breakout');
});

test('SEC-05: LandingView and Router escape settings, user profile, rememberedEmail, and enforce safe URL protocols', async () => {
  const container = new StubElement('div');
  const maliciousUser = {
    id: 'u1',
    fullName: `User ${IMG_XSS} ${ATTR_BREAKOUT}`,
    email: `user@test.edu${ATTR_BREAKOUT}`,
    role: `ADMIN${SVG_XSS}`,
    teacherDetails: { assignedClassIds: ['c1'], assignedSubjectIds: ['sub1'] },
  };

  withPatched(Auth, {
    isAuthenticated: () => true,
    getCurrentUser: () => maliciousUser,
    getRememberedEmail: () => `saved@test.edu${ATTR_BREAKOUT}`,
    requestPasswordReset: async () => ({ success: true, message: `Reset sent ${IMG_XSS}` }),
  }, () =>
    withPatched(Data, {
      getSettings: () => ({
        institutionName: `School ${IMG_XSS} ${ATTR_BREAKOUT}`,
        address: `Hargeisa ${SVG_XSS}`,
        contactPhone: `javascript:alert(1)" onclick="alert(2)`,
        contactEmail: `contact@school.org" onclick="alert(3)`,
        academicYear: `2026${SCRIPT_XSS}`,
        currentTerm: `Term 1 ${IMG_XSS}`,
      }),
      getClasses: () => [{ id: 'c1', name: `Class ${SVG_XSS}` }],
      getSubjects: () => [{ id: 'sub1', name: `Subject ${SCRIPT_XSS}` }],
      getTeachers: () => [],
    }, () => {
      LandingView.render(container);
      assertNeutralized(container.innerHTML, '<img src=x', '&lt;img src=x', 'LandingView institutionName/term');
      assertNeutralized(container.innerHTML, '<svg/onload=', null, 'LandingView svg');
      assertNeutralized(container.innerHTML, '<script>', '&lt;script&gt;', 'LandingView academicYear');
      assert.ok(!container.innerHTML.includes('href="tel:javascript:'), 'LandingView must block unsafe tel: href');
      assert.ok(!container.innerHTML.includes('onclick="alert('), 'LandingView must prevent href attribute breakout');
      assert.ok(container.innerHTML.includes('&lt;img src=x'), 'LandingView must render escaped institutionName');

      // Router app shell
      domRegistry.clear();
      const appRoot = new StubElement('div', 'app-root');
      domRegistry.set('app-root', appRoot);
      Router.ensureAppShellMounted(maliciousUser);
      assertNeutralized(appRoot.innerHTML, '<img src=x', '&lt;img src=x', 'Router shell user.fullName');
      assertNeutralized(appRoot.innerHTML, '<svg/onload=', '&lt;svg/onload=', 'Router shell user.role');
      assertNeutralized(appRoot.innerHTML, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'Router shell attr breakout');

      // Router profile modal
      domRegistry.set('profile-cancel-btn', new StubElement('button', 'profile-cancel-btn'));
      domRegistry.set('my-profile-form', new StubElement('form', 'my-profile-form'));
      Router.openMyProfileModal(maliciousUser);
      assertNeutralized(lastModal.fullHtml, '<img src=x', '&lt;img src=x', 'Router profile modal fullName');
      assertNeutralized(lastModal.fullHtml, '<svg/onload=', '&lt;svg/onload=', 'Router profile modal class');
      assertNeutralized(lastModal.fullHtml, '<script>', '&lt;script&gt;', 'Router profile modal subject');
      assertNeutralized(lastModal.fullHtml, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'Router profile modal attr breakout');

      // Router login screen rememberedEmail attribute breakout
      Router.renderAuthScreen('login');
      assertNeutralized(appRoot.innerHTML, '" autofocus onfocus="', '&quot; autofocus onfocus=&quot;', 'Router login rememberedEmail');
    })
  );

  // Router forgot-password and reset-password XSS & token-exposure safety
  domRegistry.clear();
  const appRoot = new StubElement('div', 'app-root');
  domRegistry.set('app-root', appRoot);
  Router.renderAuthScreen('forgot-password');
  assert.ok(
    appRoot.innerHTML.includes('id="forgot-password-form"'),
    'forgot-password screen must render backend-backed recovery form'
  );
  Router.renderAuthScreen('reset-password', '');
  assert.ok(
    appRoot.innerHTML.includes('id="reset-link-invalid-notice"'),
    'reset-password screen without uid/token must show invalid-link notice'
  );
  assert.equal(
    appRoot.innerHTML.includes('id="reset-password-form"'),
    false,
    'reset-password screen without uid/token must not render password form'
  );
  Router.renderAuthScreen('reset-password', 'uid=<img src=x onerror=alert(1)>&token=secret-tok-xss');
  assert.equal(
    appRoot.innerHTML.includes('secret-tok-xss'),
    false,
    'reset-password screen must never reflect reset token into DOM HTML'
  );
  assert.equal(
    appRoot.innerHTML.includes('<img src=x onerror=alert(1)>'),
    false,
    'reset-password screen must never reflect raw uid into DOM HTML'
  );
});
