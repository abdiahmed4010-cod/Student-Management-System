/**
 * AL-IMAAMA - Examinations & Single-Subject Marks Entry
 * Single-subject marks entry workflow for Midterm, Final, and Other Examinations.
 * Supports decimal marks, keyboard navigation, live totals/percentages, and backend persistence.
 */

import { Data } from './data.js';
import { Auth } from './auth.js';
import { Permissions } from './permissions.js';
import { Components } from './components.js';
import { I18n } from './i18n.js';

let currentClassId = '';
let currentSubjectId = '';
let currentExamType = 'Midterm'; // 'Midterm' | 'Final' | 'Other'
let currentExamName = '';
let currentAcademicYear = null;
let spreadsheetSearch = '';
let marksState = {}; // { [studentId]: number | null }
let invalidCells = {}; // { [studentId]: string }
let hasUnsavedChanges = false;
let isSaving = false;

function formatNumber(val) {
  if (val === null || val === undefined || Number.isNaN(val)) return '0';
  const rounded = Math.round(Number(val) * 100) / 100;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(2).replace(/\.?0+$/, '');
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export const ExaminationsView = {
  selectClass(classId) {
    const user = Auth.getCurrentUser();
    if (user && !Permissions.canAccessClassMarks(user, classId)) {
      Components.showToast('Access denied: This class or its subjects are not assigned to your teaching profile.', 'warning', 3500);
      return false;
    }
    currentClassId = classId;
    currentSubjectId = '';
    marksState = {};
    invalidCells = {};
    hasUnsavedChanges = false;
    return true;
  },

  selectSubject(subjectId) {
    if (!subjectId) return false;
    const user = Auth.getCurrentUser();
    if (user && !Permissions.canAccessSubjectMarks(user, currentClassId, subjectId)) {
      Components.showToast('Access denied: This subject is not assigned to your teaching profile.', 'warning', 3500);
      return false;
    }
    currentSubjectId = subjectId;
    marksState = {};
    invalidCells = {};
    hasUnsavedChanges = false;
    return true;
  },

  resetExamType(defaultType = 'Midterm') {
    if (!hasUnsavedChanges) {
      currentExamType = defaultType || 'Midterm';
      if (currentExamType !== 'Other') {
        currentExamName = '';
      }
    }
  },

  getExamTypeDisplayLabel(examType, examName = '') {
    if (examType === 'Midterm') return I18n.t('examinations.midterm', 'Midterm Examination');
    if (examType === 'Final') return I18n.t('examinations.final', 'Final Examination');
    return examName ? `Other Examination — ${examName}` : 'Other Examination';
  },

  render(container) {
    const user = Auth.getCurrentUser();
    if (!Permissions.hasPermission(user, 'examinations', 'view')) {
      container.innerHTML = `
        <div class="p-8 max-w-lg mx-auto text-center space-y-3 bg-white rounded-xl border border-slate-200 shadow-xs">
          <div class="w-12 h-12 rounded-xl bg-rose-50 text-rose-600 flex items-center justify-center mx-auto">
            ${Components.icon('lock', 'w-6 h-6')}
          </div>
          <h2 class="text-base font-bold text-slate-900">Access Restricted</h2>
          <p class="text-xs text-slate-500">Your account does not currently have permission to view examination marks.</p>
        </div>
      `;
      return;
    }

    const isAdmin = Permissions.isAdmin(user);
    const classes = Data.getClasses();
    const configuredYears = Data.getAcademicYears();
    if (!currentAcademicYear) {
      currentAcademicYear = Data.getActiveAcademicYear();
    }
    const yearOptions = [...configuredYears];
    if (currentAcademicYear && !yearOptions.includes(currentAcademicYear)) {
      yearOptions.unshift(currentAcademicYear);
    }
    const settings = Data.getSettings();
    if (!currentAcademicYear && settings.academicYear) {
      currentAcademicYear = settings.academicYear;
    }

    let availableClasses = classes;
    if (!isAdmin) {
      availableClasses = classes.filter(c => Permissions.canAccessClassMarks(user, c.id));
    }

    if (!isAdmin && availableClasses.length === 0) {
      container.innerHTML = `
        <div class="p-8 max-w-lg mx-auto text-center space-y-3 bg-white rounded-xl border border-slate-200 shadow-xs">
          <div class="w-12 h-12 rounded-xl bg-amber-50 text-amber-600 flex items-center justify-center mx-auto">
            ${Components.icon('book-open', 'w-6 h-6')}
          </div>
          <h2 class="text-base font-bold text-slate-900">No Assigned Subjects for Marks Entry</h2>
          <p class="text-xs text-slate-500">You do not currently have any classes and subjects assigned for examination grading. Please contact the school administrator.</p>
        </div>
      `;
      return;
    }

    if (!currentClassId && availableClasses.length > 0) {
      currentClassId = availableClasses[0].id;
    } else if (availableClasses.length > 0 && !availableClasses.some(c => c.id === currentClassId)) {
      currentClassId = availableClasses[0].id;
    }

    const currentClass = classes.find(c => c.id === currentClassId) || null;
    const allClassSubjects = currentClassId ? Data.getSubjectsByClass(currentClassId) : [];
    let scopedSubjects = allClassSubjects;
    if (!isAdmin) {
      const assignedSubs = Permissions.getTeacherAssignedSubjectIds(user);
      scopedSubjects = allClassSubjects.filter(s => assignedSubs.includes(s.id));
    }

    // Single subject only: auto-select first available subject if none or invalid
    if (!currentSubjectId || !scopedSubjects.some(s => s.id === currentSubjectId)) {
      currentSubjectId = scopedSubjects.length > 0 ? scopedSubjects[0].id : '';
      marksState = {};
      invalidCells = {};
      hasUnsavedChanges = false;
    }

    const selectedSubject = scopedSubjects.find(s => s.id === currentSubjectId) || null;
    const maxMarks = selectedSubject ? (parseFloat(selectedSubject.maxMarks) || 100) : 100;

    const canEditSelectedSubject = Boolean(
      selectedSubject &&
      (Permissions.hasPermission(user, 'examinations', 'add') || Permissions.hasPermission(user, 'examinations', 'edit')) &&
      (isAdmin || Permissions.canEditSubjectMarks(user, currentClassId, selectedSubject.id))
    );

    const allClassStudents = currentClassId && (isAdmin || Permissions.canAccessClassMarks(user, currentClassId))
      ? Data.getStudentsByClass(currentClassId)
      : [];

    // Sync marksState against full class roster so search filtering never drops unsaved edits
    this.syncMarksState(currentClassId, currentSubjectId, currentExamType, currentExamName, currentAcademicYear, allClassStudents, user);

    let visibleStudents = allClassStudents;
    if (spreadsheetSearch) {
      const q = spreadsheetSearch.trim().toLowerCase();
      visibleStudents = allClassStudents.filter(s =>
        (s.fullName || '').toLowerCase().includes(q) ||
        (s.admissionNumber || '').toLowerCase().includes(q)
      );
    }

    const summary = this.computeExamSummary(allClassStudents, maxMarks);
    const hasInvalidCells = Object.keys(invalidCells).length > 0;
    const missingOtherName = currentExamType === 'Other' && !currentExamName.trim();

    container.innerHTML = `
      <div class="space-y-5">
        <!-- Module Header -->
        <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <div class="flex flex-wrap items-center gap-3">
              <h1 class="text-2xl font-bold tracking-tight text-slate-900">${I18n.t('examinations.title', 'Examinations & Marks Entry')}</h1>
              ${isSaving ? `
                <span id="marks-save-status" class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                  <span class="w-1.5 h-1.5 rounded-full bg-blue-600 animate-pulse"></span> Saving…
                </span>
              ` : hasUnsavedChanges ? `
                <span id="marks-save-status" class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-300">
                  <span class="w-1.5 h-1.5 rounded-full bg-amber-500"></span> ${I18n.t('examinations.unsavedBadge', 'Unsaved Changes')}
                </span>
              ` : `
                <span id="marks-save-status" class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                  <span class="w-1.5 h-1.5 rounded-full bg-emerald-600"></span> ${I18n.t('examinations.savedBadge', 'Saved')}
                </span>
              `}
            </div>
            <p class="text-sm text-slate-500 mt-1">${isAdmin ? 'Select a class, single subject, examination type, and academic year to enter student marks.' : 'Enter and manage examination marks strictly for your assigned class and subject.'}</p>
          </div>

          <div class="flex items-center gap-2">
            ${canEditSelectedSubject ? `
              <button id="save-marks-btn" ${isSaving ? 'disabled' : ''} class="flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-blue-800 hover:bg-blue-900 disabled:opacity-60 rounded-lg shadow-sm transition-colors">
                ${Components.icon('check-circle', 'w-4 h-4')} ${isSaving ? 'Saving…' : `Save ${currentExamType === 'Other' && currentExamName ? escapeHtml(currentExamName) : (currentExamType === 'Final' ? 'Final' : 'Midterm')} Marks`}
              </button>
            ` : ''}
          </div>
        </div>

        <!-- Filter Bar (Single-Subject, No Term) -->
        <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs space-y-4">
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5 gap-3">
            <div>
              <label for="exam-class-select" class="block text-[11px] font-semibold text-slate-600 mb-1">Class <span class="text-rose-500">*</span></label>
              <select id="exam-class-select" class="w-full py-2 px-3 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-700 font-semibold text-slate-900">
                ${availableClasses.map(c => `
                  <option value="${escapeHtml(c.id)}" ${currentClassId === c.id ? 'selected' : ''}>
                    ${escapeHtml(c.name)}
                  </option>
                `).join('')}
              </select>
            </div>

            <div>
              <label for="exam-subject-select" class="block text-[11px] font-semibold text-slate-600 mb-1">Subject <span class="text-rose-500">*</span></label>
              <select id="exam-subject-select" class="w-full py-2 px-3 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-700 font-semibold text-slate-900">
                ${scopedSubjects.length > 0 ? scopedSubjects.map(sub => `
                  <option value="${escapeHtml(sub.id)}" ${currentSubjectId === sub.id ? 'selected' : ''}>${escapeHtml(sub.name)} (Max: ${escapeHtml(sub.maxMarks)})</option>
                `).join('') : '<option value="">No subjects configured</option>'}
              </select>
            </div>

            <div>
              <label for="exam-type-select" class="block text-[11px] font-semibold text-slate-600 mb-1">Examination Type <span class="text-rose-500">*</span></label>
              <select id="exam-type-select" class="w-full py-2 px-3 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-700 font-semibold text-slate-900">
                <option value="Midterm" ${currentExamType === 'Midterm' ? 'selected' : ''}>Midterm Examination</option>
                <option value="Final" ${currentExamType === 'Final' ? 'selected' : ''}>Final Examination</option>
                <option value="Other" ${currentExamType === 'Other' ? 'selected' : ''}>Other Examination</option>
              </select>
            </div>

            <div>
              <label for="exam-year-select" class="block text-[11px] font-semibold text-slate-600 mb-1">Academic Year <span class="text-rose-500">*</span></label>
              <select 
                id="exam-year-select" 
                class="w-full py-2 px-3 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-700 font-semibold text-slate-900"
              >
                ${yearOptions.map(y => `
                  <option value="${escapeHtml(y)}" ${y === currentAcademicYear ? 'selected' : ''}>${escapeHtml(y)}</option>
                `).join('')}
              </select>
            </div>

            ${currentExamType === 'Other' ? `
              <div id="exam-name-wrapper">
                <label for="exam-name-input" class="block text-[11px] font-semibold text-slate-600 mb-1">Examination Name <span class="text-rose-500">*</span></label>
                <input 
                  type="text" 
                  id="exam-name-input" 
                  value="${escapeHtml(currentExamName)}" 
                  placeholder="e.g. Monthly Test, Quran Examination"
                  class="w-full py-2 px-3 text-xs bg-white border ${missingOtherName ? 'border-amber-400 ring-1 ring-amber-300' : 'border-slate-200'} rounded-lg focus:ring-2 focus:ring-blue-700 font-medium text-slate-900"
                />
              </div>
            ` : `
              <!-- In-sheet Search in 5th slot when Midterm/Final -->
              <div>
                <label for="sheet-search-input" class="block text-[11px] font-semibold text-slate-600 mb-1">Find Student</label>
                <div class="relative">
                  <span class="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                    ${Components.icon('search', 'w-3.5 h-3.5')}
                  </span>
                  <input 
                    type="text" 
                    id="sheet-search-input" 
                    placeholder="Name or Student ID..." 
                    value="${escapeHtml(spreadsheetSearch)}"
                    class="w-full pl-8 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-700 text-slate-800"
                  />
                </div>
              </div>
            `}
          </div>

          ${currentExamType === 'Other' ? `
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2 border-t border-slate-100">
              <p class="text-[11px] ${missingOtherName ? 'text-amber-700 font-semibold' : 'text-slate-500'}">
                ${missingOtherName ? 'Enter a custom Examination Name (e.g., Monthly Test, Quran Examination, Practical Examination) before saving.' : `Custom examination: <strong>${escapeHtml(currentExamName)}</strong>`}
              </p>
              <div class="relative w-full sm:w-64">
                <span class="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                  ${Components.icon('search', 'w-3.5 h-3.5')}
                </span>
                <input 
                  type="text" 
                  id="sheet-search-input" 
                  placeholder="Name or Student ID..." 
                  value="${escapeHtml(spreadsheetSearch)}"
                  class="w-full pl-8 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-700 text-slate-800"
                />
              </div>
            </div>
          ` : ''}
        </div>

        <!-- Single-Subject Context Heading -->
        ${selectedSubject ? `
          <div class="bg-blue-950 text-white rounded-xl border border-blue-900 shadow-xs p-4 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
            <div class="grid grid-cols-2 sm:grid-cols-4 gap-4 flex-1">
              <div>
                <span class="text-[10px] uppercase tracking-wider text-amber-300 font-bold block">Class</span>
                <span class="text-sm font-bold text-white">${escapeHtml(currentClass ? currentClass.name : '—')}</span>
              </div>
              <div>
                <span class="text-[10px] uppercase tracking-wider text-amber-300 font-bold block">Subject</span>
                <span class="text-sm font-bold text-white">${escapeHtml(selectedSubject.name)}</span>
              </div>
              <div>
                <span class="text-[10px] uppercase tracking-wider text-amber-300 font-bold block">Examination Type</span>
                <span class="text-sm font-bold text-white">${escapeHtml(this.getExamTypeDisplayLabel(currentExamType, currentExamName))}</span>
              </div>
              <div>
                <span class="text-[10px] uppercase tracking-wider text-amber-300 font-bold block">Academic Year</span>
                <span class="text-sm font-bold text-white">${escapeHtml(currentAcademicYear)}</span>
              </div>
            </div>
            <div class="flex items-center gap-3 bg-blue-900/90 border border-amber-400/40 rounded-lg px-4 py-2 shrink-0">
              <span class="text-[11px] font-semibold uppercase tracking-wider text-amber-300">Maximum Marks</span>
              <span class="text-lg font-extrabold text-white tabular-nums" id="context-max-marks">${formatNumber(maxMarks)}</span>
            </div>
          </div>
        ` : `
          <div class="p-6 bg-amber-50 border border-amber-200 rounded-xl text-xs text-amber-900">
            No subjects are configured for <strong>${escapeHtml(currentClass ? currentClass.name : 'this class')}</strong>. Add a subject in the Subjects module before entering marks.
          </div>
        `}

        ${hasInvalidCells ? `
          <div id="marks-validation-banner" class="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800 flex items-center gap-2" role="alert">
            ${Components.icon('alert-circle', 'w-4 h-4 text-rose-600 shrink-0')}
            <span>One or more marks are invalid (must be between 0 and ${formatNumber(maxMarks)}). Fix highlighted cells before saving.</span>
          </div>
        ` : ''}

        <!-- Single-Subject Marks Entry Table -->
        <div class="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          <div class="px-4 py-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-600">
            <div class="flex flex-wrap items-center gap-4">
              <span>Students Shown: <strong class="text-slate-900 tabular-nums">${visibleStudents.length}</strong> / <strong class="text-slate-900 tabular-nums">${allClassStudents.length}</strong></span>
              <span>Graded: <strong class="text-blue-800 tabular-nums" id="summary-graded-count">${summary.gradedCount}</strong></span>
              <span>Total Obtained: <strong class="text-slate-900 tabular-nums" id="summary-total-marks">${formatNumber(summary.totalObtained)}</strong> / <strong class="text-slate-600 tabular-nums" id="summary-max-possible">${formatNumber(summary.maxPossible)}</strong></span>
              <span>Overall Percentage: <strong class="text-emerald-700 tabular-nums" id="summary-percentage">${summary.percentage}%</strong></span>
            </div>
            <span class="text-[11px] text-slate-400">Tip: Use Up/Down Arrow keys, Enter, or Tab to move between students.</span>
          </div>

          <div class="max-w-full max-h-[65vh] overflow-x-auto overflow-y-auto custom-scrollbar" id="marks-table-scroll">
            <table class="w-full text-left text-xs text-slate-700 border-separate border-spacing-0" id="marks-table">
              <thead class="bg-blue-900 text-white font-semibold">
                <tr>
                  <th class="sticky top-0 z-20 py-3 px-4 w-16 text-center border-b border-blue-950 bg-blue-900">#</th>
                  <th class="sticky top-0 z-20 py-3 px-4 w-40 border-b border-blue-950 bg-blue-900">Student ID</th>
                  <th class="sticky top-0 z-20 py-3 px-4 border-b border-blue-950 bg-blue-900">Full Name</th>
                  <th class="sticky top-0 z-20 py-3 px-4 w-56 text-center border-b border-blue-950 bg-blue-900">
                    <div>${selectedSubject ? escapeHtml(selectedSubject.name) : 'Marks'}</div>
                    <span class="text-[10px] text-amber-300 font-normal">Max: ${formatNumber(maxMarks)}</span>
                  </th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-200">
                ${selectedSubject && visibleStudents.length > 0 ? visibleStudents.map((s, rowIdx) => {
                  const score = marksState[s.id] !== undefined && marksState[s.id] !== null ? marksState[s.id] : '';
                  const cellErr = invalidCells[s.id] || '';
                  return `
                    <tr class="hover:bg-slate-50/80 transition-colors" data-row="${rowIdx}">
                      <td class="py-2.5 px-4 text-center text-slate-500 tabular-nums border-b border-slate-100">${rowIdx + 1}</td>
                      <td class="py-2.5 px-4 font-mono font-semibold text-blue-800 border-b border-slate-100 whitespace-nowrap">${escapeHtml(s.admissionNumber || '—')}</td>
                      <td class="py-2.5 px-4 font-semibold text-slate-900 border-b border-slate-100">${escapeHtml(s.fullName)}</td>
                      <td class="py-2 px-4 text-center border-b border-slate-100">
                        <div class="flex flex-col items-center gap-1">
                          <input
                            type="number"
                            min="0"
                            max="${escapeHtml(maxMarks)}"
                            step="0.01"
                            placeholder="—"
                            value="${escapeHtml(score)}"
                            data-student-id="${escapeHtml(s.id)}"
                            data-subject-id="${escapeHtml(selectedSubject.id)}"
                            data-max="${escapeHtml(maxMarks)}"
                            data-row="${rowIdx}"
                            aria-label="Marks for ${escapeHtml(s.fullName)}"
                            ${!canEditSelectedSubject ? 'disabled' : ''}
                            class="spreadsheet-cell mark-input w-32 h-8 text-center text-xs font-semibold tabular-nums rounded-lg border ${
                              cellErr
                                ? 'border-rose-500 bg-rose-50 text-rose-900'
                                : !canEditSelectedSubject
                                ? 'bg-slate-100 text-slate-400 cursor-not-allowed border-slate-200'
                                : 'bg-white border-slate-300 text-slate-900 focus:border-blue-700 focus:ring-2 focus:ring-blue-600/20'
                            }"
                          />
                          ${cellErr ? `<span class="text-[10px] text-rose-600 font-medium" data-error-for="${escapeHtml(s.id)}">${escapeHtml(cellErr)}</span>` : ''}
                        </div>
                      </td>
                    </tr>
                  `;
                }).join('') : `
                  <tr>
                    <td colspan="4" class="p-8 text-center text-slate-400">
                      ${!selectedSubject ? 'Select a subject to load the marks entry sheet.' : 'No students match the selected class or search filter.'}
                    </td>
                  </tr>
                `}
              </tbody>
            </table>
          </div>

          <div class="px-4 py-3 bg-slate-50 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
            <span>
              Bound to: <strong class="text-slate-800">${escapeHtml(selectedSubject ? selectedSubject.name : '—')}</strong> ·
              <strong class="text-slate-800">${escapeHtml(this.getExamTypeDisplayLabel(currentExamType, currentExamName))}</strong> ·
              <strong class="text-slate-800">${escapeHtml(currentAcademicYear)}</strong>
            </span>
            <span>Saving updates only this subject and preserves all other subject examinations.</span>
          </div>
        </div>
      </div>
    `;

    this.bindEvents(container, selectedSubject, allClassStudents, user);
  },

  syncMarksState(classId, subjectId, examType, examName, academicYear, students, user = null) {
    if (!classId || !subjectId) return;
    if (hasUnsavedChanges) return;

    const currentUser = user || Auth.getCurrentUser();
    const exams = Data.getExaminations(
      {
        classId,
        subjectId,
        examType,
        examName: examType === 'Other' ? examName.trim() : '',
        academicYear,
      },
      currentUser
    );

    const existingExam = exams.find(e => {
      if (e.subjectId && e.subjectId !== subjectId) return false;
      if (examType === 'Other') {
        return String(e.examName || '').trim().toLowerCase() === examName.trim().toLowerCase();
      }
      return true;
    }) || null;

    marksState = {};
    invalidCells = {};
    students.forEach(s => {
      const stored = existingExam && existingExam.marks ? existingExam.marks[s.id] : null;
      const val = stored && stored[subjectId] !== undefined && stored[subjectId] !== null ? stored[subjectId] : null;
      marksState[s.id] = val;
    });
  },

  computeExamSummary(students, maxMarks) {
    let gradedCount = 0;
    let totalObtained = 0;
    students.forEach(s => {
      const val = marksState[s.id];
      if (val !== null && val !== undefined && val !== '' && !Number.isNaN(Number(val))) {
        gradedCount++;
        totalObtained += Number(val);
      }
    });
    const maxPossible = gradedCount * maxMarks;
    const percentage = maxPossible > 0 ? ((totalObtained / maxPossible) * 100).toFixed(1) : '0.0';
    return {
      gradedCount,
      totalObtained: Math.round(totalObtained * 100) / 100,
      maxPossible: Math.round(maxPossible * 100) / 100,
      percentage,
    };
  },

  updateSummaryDom(container, students, maxMarks) {
    const summary = this.computeExamSummary(students, maxMarks);
    const gradedEl = container.querySelector('#summary-graded-count');
    const totalEl = container.querySelector('#summary-total-marks');
    const maxEl = container.querySelector('#summary-max-possible');
    const pctEl = container.querySelector('#summary-percentage');
    if (gradedEl) gradedEl.textContent = String(summary.gradedCount);
    if (totalEl) totalEl.textContent = formatNumber(summary.totalObtained);
    if (maxEl) maxEl.textContent = formatNumber(summary.maxPossible);
    if (pctEl) pctEl.textContent = `${summary.percentage}%`;

    const badge = container.querySelector('#marks-save-status');
    if (badge && hasUnsavedChanges && !isSaving) {
      badge.className = 'inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-300';
      badge.innerHTML = '<span class="w-1.5 h-1.5 rounded-full bg-amber-500"></span> Unsaved Changes';
    }
  },

  bindEvents(container, selectedSubject, allClassStudents, user = Auth.getCurrentUser()) {
    const confirmDiscard = (message) => {
      if (!hasUnsavedChanges) return true;
      return typeof window.confirm === 'function' ? window.confirm(message) : true;
    };

    const classSelect = container.querySelector('#exam-class-select');
    if (classSelect) {
      classSelect.addEventListener('change', (e) => {
        if (!confirmDiscard('You have unsaved marks. Discard changes and switch class?')) {
          classSelect.value = currentClassId;
          return;
        }
        if (!this.selectClass(e.target.value)) {
          classSelect.value = currentClassId;
          return;
        }
        this.render(container);
      });
    }

    const subSelect = container.querySelector('#exam-subject-select');
    if (subSelect) {
      subSelect.addEventListener('change', (e) => {
        if (!confirmDiscard('You have unsaved marks. Discard changes and switch subject?')) {
          subSelect.value = currentSubjectId;
          return;
        }
        if (!this.selectSubject(e.target.value)) {
          subSelect.value = currentSubjectId;
          return;
        }
        this.render(container);
      });
    }

    const typeSelect = container.querySelector('#exam-type-select');
    if (typeSelect) {
      typeSelect.addEventListener('change', (e) => {
        const newType = e.target.value;
        if (hasUnsavedChanges) {
          const keepMarks = window.confirm(
            `You have unsaved marks in the table.\n\nClick OK to apply these entered marks to "${newType === 'Midterm' ? 'Midterm Examination' : newType === 'Final' ? 'Final Examination' : 'Other Examination'}".\nClick Cancel to switch without carrying over unsubmitted marks.`
          );
          if (keepMarks) {
            currentExamType = newType;
            if (currentExamType !== 'Other') currentExamName = '';
            hasUnsavedChanges = true;
            this.render(container);
            return;
          }
        }
        currentExamType = newType;
        if (currentExamType !== 'Other') {
          currentExamName = '';
        }
        marksState = {};
        invalidCells = {};
        hasUnsavedChanges = false;
        this.render(container);
      });
    }

    const yearSelect = container.querySelector('#exam-year-select') || container.querySelector('#exam-year-input');
    if (yearSelect) {
      yearSelect.addEventListener('change', (e) => {
        if (!confirmDiscard('You have unsaved marks. Discard changes and switch academic year?')) {
          yearSelect.value = currentAcademicYear;
          return;
        }
        currentAcademicYear = e.target.value.trim() || Data.getActiveAcademicYear();
        marksState = {};
        invalidCells = {};
        hasUnsavedChanges = false;
        this.render(container);
      });
    }

    const examNameInput = container.querySelector('#exam-name-input');
    if (examNameInput) {
      examNameInput.addEventListener('input', (e) => {
        currentExamName = e.target.value;
      });
      examNameInput.addEventListener('change', (e) => {
        currentExamName = e.target.value.trim();
        if (!hasUnsavedChanges) {
          marksState = {};
          invalidCells = {};
          this.render(container);
        }
      });
    }

    const searchInput = container.querySelector('#sheet-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', (e) => {
        spreadsheetSearch = e.target.value;
        const pos = e.target.selectionStart;
        this.render(container);
        const nextSearch = container.querySelector('#sheet-search-input');
        if (nextSearch) {
          nextSearch.focus();
          if (pos !== null) nextSearch.setSelectionRange(pos, pos);
        }
      });
    }

    const saveBtn = container.querySelector('#save-marks-btn');
    if (saveBtn && selectedSubject) {
      saveBtn.addEventListener('click', async () => {
        const typeSelectEl = container.querySelector('#exam-type-select');
        const activeExamType = (typeSelectEl?.value || currentExamType || 'Midterm').trim();
        const examNameEl = container.querySelector('#exam-name-input');
        const activeExamName = (examNameEl?.value ?? currentExamName ?? '').trim();
        const yearSelectEl = container.querySelector('#exam-year-select') || container.querySelector('#exam-year-input');
        const activeAcademicYear = (yearSelectEl?.value || currentAcademicYear || Data.getActiveAcademicYear()).trim();

        currentExamType = activeExamType;
        currentExamName = activeExamName;
        currentAcademicYear = activeAcademicYear;

        if (activeExamType === 'Other' && !activeExamName) {
          Components.showToast('Examination Name is required for Other Examination.', 'error', 3500);
          if (examNameEl) examNameEl.focus();
          return;
        }
        if (Object.keys(invalidCells).length > 0) {
          Components.showToast('Please fix invalid marks before saving.', 'error', 3500);
          return;
        }

        isSaving = true;
        saveBtn.disabled = true;
        saveBtn.innerHTML = `${Components.icon('refresh-cw', 'w-4 h-4 animate-spin')} Saving…`;

        const payloadMarks = {};
        allClassStudents.forEach(s => {
          payloadMarks[s.id] = {
            [selectedSubject.id]: marksState[s.id] !== undefined ? marksState[s.id] : null
          };
        });

        const res = await Data.saveExaminationRecord(
          {
            classId: currentClassId,
            subjectId: selectedSubject.id,
            examType: activeExamType,
            examName: activeExamType === 'Other' ? activeExamName : '',
            academicYear: activeAcademicYear,
            marks: payloadMarks,
          },
          user
        );

        isSaving = false;
        if (!res || res.success === false || res.authorized === false) {
          Components.showToast((res && res.error) || 'Unable to save examination marks.', 'error', 4000);
          this.render(container);
          return;
        }

        hasUnsavedChanges = false;
        Components.showToast(
          `Saved ${selectedSubject.name} (${this.getExamTypeDisplayLabel(activeExamType, activeExamName)}) marks!`,
          'success'
        );
        this.render(container);
      });
    }

    const maxMarks = selectedSubject ? (parseFloat(selectedSubject.maxMarks) || 100) : 100;
    const inputs = container.querySelectorAll('.mark-input');
    inputs.forEach(input => {
      input.addEventListener('input', (e) => {
        const studentId = e.target.dataset.studentId;
        const rawVal = e.target.value.trim();

        if (rawVal === '') {
          marksState[studentId] = null;
          delete invalidCells[studentId];
          e.target.classList.remove('border-rose-500', 'bg-rose-50', 'text-rose-900');
        } else {
          const num = Number(rawVal);
          if (Number.isNaN(num)) {
            invalidCells[studentId] = 'Enter a valid number.';
            e.target.classList.add('border-rose-500', 'bg-rose-50', 'text-rose-900');
          } else if (num < 0) {
            invalidCells[studentId] = 'Negative marks are not allowed.';
            e.target.classList.add('border-rose-500', 'bg-rose-50', 'text-rose-900');
          } else if (num > maxMarks) {
            invalidCells[studentId] = `Cannot exceed ${formatNumber(maxMarks)}.`;
            e.target.classList.add('border-rose-500', 'bg-rose-50', 'text-rose-900');
          } else {
            marksState[studentId] = Math.round(num * 100) / 100;
            delete invalidCells[studentId];
            e.target.classList.remove('border-rose-500', 'bg-rose-50', 'text-rose-900');
          }
        }

        hasUnsavedChanges = true;
        this.updateSummaryDom(container, allClassStudents, maxMarks);
      });

      input.addEventListener('keydown', (e) => {
        const r = parseInt(input.dataset.row, 10);
        let targetInput = null;
        if (e.key === 'ArrowDown' || e.key === 'Enter') {
          targetInput = container.querySelector(`input[data-row="${r + 1}"]`);
        } else if (e.key === 'ArrowUp') {
          targetInput = container.querySelector(`input[data-row="${r - 1}"]`);
        }
        if (targetInput) {
          e.preventDefault();
          targetInput.focus();
          targetInput.select();
        }
      });
    });
  }
};
