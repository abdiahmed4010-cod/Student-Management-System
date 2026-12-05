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
if (!globalThis.window) globalThis.window = { location: { hash: '#academic-years' } };

const [{ Data }, { Storage }] = await Promise.all([
  import('../assets/js/data.js'),
  import('../assets/js/storage.js'),
]);

test('academic year dropdown retains historical promotion and monthly-fee years', () => {
  Storage.set(Storage.KEYS.ACADEMIC_YEARS, [{ id: 'year-1', name: '2026-2027' }]);
  Storage.set(Storage.KEYS.SETTINGS, { academicYear: '2026-2027' });
  Storage.set(Storage.KEYS.CLASSES, [{ academicYear: '2025-2026' }]);
  Storage.set(Storage.KEYS.EXAMINATIONS, [{ academicYear: '2024-2025' }]);
  Storage.set(Storage.KEYS.PROMOTIONS, [
    { academicYear: '2023-2024' },
    { academic_year: '2022-2023' },
  ]);
  Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, [
    { academicYear: '2021-2022' },
    { academic_year: '2020-2021' },
  ]);

  const years = Data.getAcademicYears();
  for (const year of [
    '2026-2027', '2025-2026', '2024-2025', '2023-2024',
    '2022-2023', '2021-2022', '2020-2021',
  ]) {
    assert.ok(years.includes(year), `expected dropdown to retain ${year}`);
  }
});
