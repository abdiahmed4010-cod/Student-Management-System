import test from 'node:test';
import assert from 'node:assert/strict';

if (!globalThis.localStorage) {
  const store = new Map();
  globalThis.localStorage = {
    getItem: key => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: key => store.delete(key),
    clear: () => store.clear(),
  };
}
if (!globalThis.window) {
  globalThis.window = {
    location: { hash: '#examinations' },
    confirm: () => true,
  };
}
globalThis.window.confirm ||= () => true;
globalThis.window.atob ||= (str) => Buffer.from(str, 'base64').toString('binary');
globalThis.window.btoa ||= (bin) => Buffer.from(bin, 'binary').toString('base64');
globalThis.document ||= {
  documentElement: { setAttribute: () => {}, lang: 'en', dir: 'ltr' },
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
};

const [{ ExaminationsView }, { Data }, { Auth }] = await Promise.all([
  import('../assets/js/examinations.js'),
  import('../assets/js/data.js'),
  import('../assets/js/auth.js'),
]);

const adminUser = { id: 'admin-uuid', role: 'ADMIN', fullName: 'Administrator' };
const classGrade1 = { id: 'class-g1', name: 'Grade 1', academicYear: '2026-2027' };
const mathSubject = { id: 'sub-math', classId: 'class-g1', name: 'Mathematics', code: 'MTH-1', maxMarks: 100 };
const englishSubject = { id: 'sub-eng', classId: 'class-g1', name: 'English', code: 'ENG-1', maxMarks: 50 };
const quranSubject = { id: 'sub-quran', classId: 'class-g1', name: 'Quran Studies', code: 'QRN-1', maxMarks: 100 };

const student1 = { id: 'stu-uuid-1', admissionNumber: 'STD-2026-001', fullName: 'Amina Warsame', classId: 'class-g1' };
const student2 = { id: 'stu-uuid-2', admissionNumber: 'STD-2026-002', fullName: 'Bilal Farah', classId: 'class-g1' };

function setupMockData() {
  localStorage.clear();
  Auth.getCurrentUser = () => adminUser;
  Data.getClasses = () => [classGrade1];
  Data.getClassById = (id) => (id === 'class-g1' ? classGrade1 : null);
  Data.getSubjects = () => [mathSubject, englishSubject, quranSubject];
  Data.getSubjectsByClass = (clsId) => (clsId === 'class-g1' ? [mathSubject, englishSubject, quranSubject] : []);
  Data.getStudents = () => [student1, student2];
  Data.getStudentsByClass = (clsId) => (clsId === 'class-g1' ? [student1, student2] : []);
  Data.getSettings = () => ({ academicYear: '2026-2027', resultCalcMethod: 'sum' });
}

test('Examinations UI: Single-subject selection and table structure (No All Subjects, No Term)', () => {
  setupMockData();
  ExaminationsView.bindEvents = () => {};
  const container = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  ExaminationsView.selectClass('class-g1');
  ExaminationsView.selectSubject('sub-math');
  ExaminationsView.render(container);

  const html = container.innerHTML;

  // 1. Term selection is completely absent
  assert.equal(html.includes('id="exam-term-select"'), false, 'Term select must not exist in examinations UI');
  assert.equal(html.includes('Term 1'), false, 'Term 1 option must not exist');

  // 2. "All Subjects" option is completely absent
  assert.equal(html.includes('All Subjects'), false, '"All Subjects" option must be removed');

  // 3. Subject dropdown contains single subjects
  assert.equal(html.includes('id="exam-subject-select"'), true, 'Subject dropdown must exist');
  assert.match(html, /Mathematics \(Max: 100\)/);
  assert.match(html, /English \(Max: 50\)/);

  // 4. Examination Types: Midterm, Final, Other
  assert.match(html, /value="Midterm"/);
  assert.match(html, /value="Final"/);
  assert.match(html, /value="Other"/);

  // 5. Table displays official student admission numbers (STD-YYYY-NNN) and never raw UUID
  assert.match(html, /STD-2026-001/);
  assert.match(html, /STD-2026-002/);
  assert.equal(html.includes('stu-uuid-1</td>'), false, 'Must never display student UUID in table cell');

  // 6. Table columns: #, Student ID, Full Name, Marks (single subject)
  assert.match(html, /Student ID/);
  assert.match(html, /Full Name/);
  assert.match(html, /Mathematics/);
  assert.match(html, /Max: 100/);
});

test('Examinations: Other Examination dynamically requires Examination Name', async () => {
  setupMockData();
  const container = { innerHTML: '' };
  ExaminationsView.selectClass('class-g1');
  ExaminationsView.selectSubject('sub-math');

  // Attempting to save Other without examName fails validation
  const failRes = await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-math',
    examType: 'Other',
    examName: '',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 80 },
  }, adminUser);
  assert.equal(failRes.success, false);
  assert.match(failRes.error, /Examination Name is required/);

  // Providing custom examName succeeds
  const passRes = await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-math',
    examType: 'Other',
    examName: 'Monthly Test 1',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 88 },
  }, adminUser);
  assert.equal(passRes.success, true);
  assert.equal(passRes.examName, 'Monthly Test 1');
  assert.equal(passRes.examType, 'Other');
});

test('Examinations: Saving Subject A does not overwrite Subject B marks', async () => {
  setupMockData();

  // 1. Save Mathematics Midterm marks
  const mathRes = await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-math',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: {
      'stu-uuid-1': 75,
      'stu-uuid-2': 90,
    },
  }, adminUser);
  assert.equal(mathRes.success, true);

  // 2. Save English Midterm marks
  const engRes = await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-eng',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: {
      'stu-uuid-1': 40,
      'stu-uuid-2': 48,
    },
  }, adminUser);
  assert.equal(engRes.success, true);

  // 3. Save Quran Studies Midterm marks
  const quranRes = await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-quran',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: {
      'stu-uuid-1': 95,
      'stu-uuid-2': 85,
    },
  }, adminUser);
  assert.equal(quranRes.success, true);

  // 4. Query each subject individually
  const storedMath = Data.getExaminations({ classId: 'class-g1', subjectId: 'sub-math', examType: 'Midterm' });
  assert.equal(storedMath.length, 1);
  assert.equal(storedMath[0].marks['stu-uuid-1']['sub-math'], 75);
  assert.equal(storedMath[0].marks['stu-uuid-2']['sub-math'], 90);

  const storedEng = Data.getExaminations({ classId: 'class-g1', subjectId: 'sub-eng', examType: 'Midterm' });
  assert.equal(storedEng.length, 1);
  assert.equal(storedEng[0].marks['stu-uuid-1']['sub-eng'], 40);
  assert.equal(storedEng[0].marks['stu-uuid-2']['sub-eng'], 48);

  const storedQuran = Data.getExaminations({ classId: 'class-g1', subjectId: 'sub-quran', examType: 'Midterm' });
  assert.equal(storedQuran.length, 1);
  assert.equal(storedQuran[0].marks['stu-uuid-1']['sub-quran'], 95);
  assert.equal(storedQuran[0].marks['stu-uuid-2']['sub-quran'], 85);
});

test('Examinations: Validation rejects negative marks and marks exceeding max marks', async () => {
  setupMockData();

  // Negative mark
  const negRes = await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-eng',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': -5 },
  }, adminUser);
  assert.equal(negRes.success, false);
  assert.match(negRes.error, /must be between 0 and 50/);

  // Exceeding maxMarks (English max is 50)
  const overRes = await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-eng',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 55 },
  }, adminUser);
  assert.equal(overRes.success, false);
  assert.match(overRes.error, /must be between 0 and 50/);
});

test('Results & Ranking: Correctly aggregates marks from separate single-subject examinations', async () => {
  setupMockData();

  // Student 1: Math 75/100, English 40/50, Quran 90/100 -> Midterm Total = 205
  // Student 2: Math 80/100, English 45/50, Quran 85/100 -> Midterm Total = 210
  await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-math',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 75, 'stu-uuid-2': 80 },
  }, adminUser);

  await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-eng',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 40, 'stu-uuid-2': 45 },
  }, adminUser);

  await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-quran',
    examType: 'Midterm',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 90, 'stu-uuid-2': 85 },
  }, adminUser);

  // Final Examination:
  // Student 1: Math 85/100, English 42/50, Quran 95/100 -> Final Total = 222
  // Student 2: Math 70/100, English 40/50, Quran 80/100 -> Final Total = 190
  await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-math',
    examType: 'Final',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 85, 'stu-uuid-2': 70 },
  }, adminUser);

  await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-eng',
    examType: 'Final',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 42, 'stu-uuid-2': 40 },
  }, adminUser);

  await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-quran',
    examType: 'Final',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 95, 'stu-uuid-2': 80 },
  }, adminUser);

  // Other Examination: (Must NOT be combined into Midterm or Final)
  await Data.saveExaminationRecord({
    classId: 'class-g1',
    subjectId: 'sub-quran',
    examType: 'Other',
    examName: 'Quran Competition',
    academicYear: '2026-2027',
    marks: { 'stu-uuid-1': 100, 'stu-uuid-2': 98 },
  }, adminUser);

  // Calculate Rankings
  const rankings = Data.calculateRankings('class-g1', '2026-2027', adminUser);
  assert.equal(rankings.midtermExists, true);
  assert.equal(rankings.finalExists, true);
  assert.equal(rankings.otherExamsSummary.length, 1);
  assert.equal(rankings.otherExamsSummary[0].examName, 'Quran Competition');

  const s1Result = rankings.results.find(r => r.studentId === 'stu-uuid-1');
  const s2Result = rankings.results.find(r => r.studentId === 'stu-uuid-2');

  // S1: Midterm = 75 + 40 + 90 = 205. Final = 85 + 42 + 95 = 222. Combined = 427.
  assert.equal(s1Result.midtermTotal, 205);
  assert.equal(s1Result.finalTotal, 222);
  assert.equal(s1Result.combinedTotal, 427);

  // S2: Midterm = 80 + 45 + 85 = 210. Final = 70 + 40 + 80 = 190. Combined = 400.
  assert.equal(s2Result.midtermTotal, 210);
  assert.equal(s2Result.finalTotal, 190);
  assert.equal(s2Result.combinedTotal, 400);

  // Ranking position: S1 is #1 (427 pts), S2 is #2 (400 pts)
  assert.equal(s1Result.position, 1);
  assert.equal(s2Result.position, 2);
});
