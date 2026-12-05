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
if (!globalThis.window) globalThis.window = { location: { hash: '#results' } };

const { Data } = await import('../assets/js/data.js');

function withRankingFixture(students, exams, callback) {
  const originals = {
    getStudentsByClass: Data.getStudentsByClass,
    getSettings: Data.getSettings,
    getSubjectsByClass: Data.getSubjectsByClass,
    getExaminations: Data.getExaminations,
  };
  Data.getStudentsByClass = () => students;
  Data.getSettings = () => ({ resultCalcMethod: 'sum' });
  Data.getSubjectsByClass = () => [];
  Data.getExaminations = ({ examType }) => examType
    ? exams.filter(exam => exam.examType === examType)
    : exams;
  try {
    return callback();
  } finally {
    Object.assign(Data, originals);
  }
}

const admin = { id: 'ranking-test-admin', role: 'ADMIN' };
const student = (id, admissionNumber, fullName) => ({
  id, admissionNumber, fullName, gender: 'Female', classId: 'class-1',
});

test('rankings carry official admission numbers and preserve tied positions', () => {
  const students = [
    student('uuid-a', 'STD-2026-001', 'Muuse'),
    student('uuid-b', 'STD-2026-002', 'Student B'),
    student('uuid-c', 'STD-2026-003', 'Student C'),
    student('uuid-d', 'STD-2026-004', 'Student D'),
  ];
  const exams = [
    { examType: 'Midterm', marks: { 'uuid-a': { total: 10 }, 'uuid-b': { total: 12 }, 'uuid-d': { total: 2 } } },
    { examType: 'Final', marks: { 'uuid-a': { total: 10 }, 'uuid-b': { total: 8 }, 'uuid-d': { total: 2 } } },
  ];

  const result = withRankingFixture(students, exams, () =>
    Data.calculateRankings('class-1', '2026-2027', 'Term 1', admin)
  );
  const muuse = result.results.find(row => row.studentId === 'uuid-a');
  const ungraded = result.results.find(row => row.studentId === 'uuid-c');

  assert.equal(muuse.admissionNumber, 'STD-2026-001');
  assert.equal(muuse.studentId, 'uuid-a'); // UUID remains the internal relation/action key.
  assert.equal(result.results.find(row => row.studentId === 'uuid-a').position, 1);
  assert.equal(result.results.find(row => row.studentId === 'uuid-b').position, 1);
  assert.equal(result.results.find(row => row.studentId === 'uuid-d').position, 3);
  assert.equal(ungraded.hasScores, false);
  assert.equal(ungraded.position, null);
});

test('no qualifying scores leave every position unassigned', () => {
  const students = [student('uuid-a', 'STD-2026-001', 'Muuse')];
  const result = withRankingFixture(students, [], () =>
    Data.calculateRankings('class-1', '2026-2027', 'Term 1', admin)
  );

  assert.equal(result.results[0].hasScores, false);
  assert.equal(result.results[0].position, null);
});
