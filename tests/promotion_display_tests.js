import test from 'node:test';
import assert from 'node:assert/strict';

if (!globalThis.localStorage) {
  const values = new Map();
  globalThis.localStorage = {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
    clear: () => values.clear(),
  };
}
if (!globalThis.window) globalThis.window = { location: { hash: '#promotion' } };
globalThis.window.atob ||= globalThis.atob?.bind(globalThis);
globalThis.window.btoa ||= globalThis.btoa?.bind(globalThis);

const [{ PromotionView }, { Data }, { Auth }] = await Promise.all([
  import('../assets/js/promotion.js'),
  import('../assets/js/data.js'),
  import('../assets/js/auth.js'),
]);

test('promotion roster and archived history show admission numbers but retain UUID references', () => {
  const original = {
    getCurrentUser: Auth.getCurrentUser,
    getClasses: Data.getClasses,
    getStudentsByClass: Data.getStudentsByClass,
    getStudentById: Data.getStudentById,
    getPromotionHistory: Data.getPromotionHistory,
    checkPromotionEligibility: Data.checkPromotionEligibility,
    bindEvents: PromotionView.bindEvents,
  };
  const id = '6dd013fd-cafb-4d12-addc-a71c2bcfdfdd';
  const student = {
    id,
    admissionNumber: 'STD-2026-001',
    fullName: 'Muuse',
    classId: 'class-current',
  };
  let historyLookupId;
  Auth.getCurrentUser = () => ({ id: 'admin', role: 'ADMIN', fullName: 'Admin' });
  Data.getClasses = () => [
    { id: 'class-current', name: 'Grade 1', academicYear: '2026-2027' },
    { id: 'class-next', name: 'Grade 2', academicYear: '2027-2028' },
  ];
  Data.getStudentsByClass = () => [student];
  Data.getStudentById = lookupId => {
    historyLookupId = lookupId;
    return lookupId === id ? student : null;
  };
  Data.getPromotionHistory = () => [{
    id: 'promotion-1',
    studentId: id,
    previousClassId: 'class-current',
    newClassId: 'class-next',
    academicYear: '2026-2027',
    promotedDate: '2027-06-01',
    promotedBy: 'Admin',
  }];
  Data.checkPromotionEligibility = () => ({ eligible: true });
  PromotionView.bindEvents = () => {};

  try {
    const container = { innerHTML: '' };
    PromotionView.render(container);

    assert.equal(container.innerHTML.match(/STD-2026-001/g)?.length, 2);
    assert.match(container.innerHTML, new RegExp(`data-id="${id}"`));
    assert.equal(historyLookupId, id);
    assert.doesNotMatch(container.innerHTML, new RegExp(`<td[^>]*>${id}</td>`));
    assert.match(container.innerHTML, /Muuse/);
  } finally {
    Auth.getCurrentUser = original.getCurrentUser;
    Data.getClasses = original.getClasses;
    Data.getStudentsByClass = original.getStudentsByClass;
    Data.getStudentById = original.getStudentById;
    Data.getPromotionHistory = original.getPromotionHistory;
    Data.checkPromotionEligibility = original.checkPromotionEligibility;
    PromotionView.bindEvents = original.bindEvents;
  }
});
