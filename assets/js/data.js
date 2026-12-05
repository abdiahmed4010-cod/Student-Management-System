/**
 * AL-IMAAMA - Data Management Layer
 * Provides high-level relational queries and CRUD operations.
 */

import { Storage } from './storage.js';
import { Permissions } from './permissions.js';
import { ApiClient, API } from './api.js';
import { PaymentSyncEngine, PAYMENT_SYNC_STATUS } from './payment_sync.js';

const syncEpochs = new Map();
let nextSyncEpoch = 0;
const ALL_SYNC_RESOURCES = [
  'settings', 'classes', 'subjects', 'teachers', 'students', 'attendance', 'examinations',
  'promotion', 'users', 'fee-structures', 'invoices', 'payments', 'receipts', 'fee-ledger', 'financial-summary',
];

export const PAYMENT_STATUS = Object.freeze({
  UNPAID: 'Unpaid',
  PARTIALLY_PAID: 'Partially Paid',
  PAID: 'Paid',
  CANCELLED: 'Cancelled',
  NOT_CONFIGURED: 'Fee Structure Not Configured',
});

const FINANCE_CACHE_KEYS_BY_MODULE = Object.freeze({
  payments: [Storage.KEYS.PAYMENTS, Storage.KEYS.FEE_LEDGER],
  fees: [Storage.KEYS.FEE_STRUCTURES, Storage.KEYS.MONTHLY_FEE_STRUCTURES, Storage.KEYS.INVOICES],
  income: [Storage.KEYS.INCOMES],
  expenses: [Storage.KEYS.EXPENSES],
});

const FINANCE_SYNC_RESOURCES_BY_MODULE = Object.freeze({
  payments: ['payments', 'receipts', 'fee-ledger', 'financial-summary'],
  fees: ['fee-structures', 'invoices'],
  income: ['financial-summary'],
  expenses: ['financial-summary'],
});

export const Data = {
  _activeFeeLedgerMonth: null,

  setFeeLedgerMonth(month) {
    this._activeFeeLedgerMonth = month || null;
  },

  invalidateSyncResources(resources = []) {
    const invalidated = new Set(resources);
    if (invalidated.has('payments') || invalidated.has('receipts')) {
      invalidated.add('payments');
      invalidated.add('receipts');
    }
    invalidated.forEach(resource => syncEpochs.set(resource, ++nextSyncEpoch));
  },

  _getFinancePermissionsSignature(user) {
    if (!user || !Permissions.isAdmin(user)) {
      return 'none';
    }
    const flags = ['payments', 'fees', 'income', 'expenses']
      .map(mod => `${mod}:${Permissions.hasPermission(user, mod, 'view') ? '1' : '0'}`)
      .join('|');
    return `${user.id || 'anon'}|${user.role}|${flags}`;
  },

  clearFinancialCache(modules = null) {
    const targetModules = Array.isArray(modules) && modules.length
      ? modules
      : Object.keys(FINANCE_CACHE_KEYS_BY_MODULE);
    const resourcesToInvalidate = new Set(['financial-summary']);

    targetModules.forEach(mod => {
      (FINANCE_CACHE_KEYS_BY_MODULE[mod] || []).forEach(storageKey => Storage.remove(storageKey));
      (FINANCE_SYNC_RESOURCES_BY_MODULE[mod] || []).forEach(resource => resourcesToInvalidate.add(resource));
    });

    Storage.remove(Storage.KEYS.FINANCIAL_OVERVIEW);
    this.invalidateSyncResources([...resourcesToInvalidate]);
  },

  pruneUnauthorizedFinancialCache(user = null) {
    const activeUser = user || this._getActiveSessionUser();
    if (!activeUser || !Permissions.isAdmin(activeUser)) {
      this.clearFinancialCache();
      return;
    }

    const unauthorizedModules = ['payments', 'fees', 'income', 'expenses'].filter(
      mod => !Permissions.hasPermission(activeUser, mod, 'view')
    );

    if (unauthorizedModules.length > 0) {
      this.clearFinancialCache(unauthorizedModules);
    }

    const cachedOverview = Storage.get(Storage.KEYS.FINANCIAL_OVERVIEW, null);
    if (cachedOverview) {
      const expectedSig = this._getFinancePermissionsSignature(activeUser);
      if (
        (cachedOverview.userId && cachedOverview.userId !== activeUser.id) ||
        (cachedOverview.permissionsSignature && cachedOverview.permissionsSignature !== expectedSig)
      ) {
        Storage.remove(Storage.KEYS.FINANCIAL_OVERVIEW);
      }
    }
  },

  async _collectPaginatedList(firstPageFn, maxPages = 50) {
    const first = await firstPageFn();
    if (Array.isArray(first)) return first;
    if (!first || typeof first !== 'object' || !Array.isArray(first.results)) {
      return [];
    }
    const combined = [...first.results];
    let nextUrl = first.next || null;
    let pagesFetched = 1;
    const seenUrls = new Set();

    while (nextUrl && pagesFetched < maxPages) {
      if (seenUrls.has(nextUrl)) break;
      seenUrls.add(nextUrl);

      let endpoint = String(nextUrl);
      try {
        const baseHref = typeof window !== 'undefined' && window.location?.href ? window.location.href : 'http://localhost/';
        const parsed = new URL(endpoint, baseHref);
        const pathWithQuery = `${parsed.pathname}${parsed.search}`;
        endpoint = pathWithQuery.startsWith('/api/v1/')
          ? pathWithQuery.slice('/api/v1'.length)
          : pathWithQuery;
      } catch {
        // Keep raw endpoint if URL parsing fails
      }

      const pageRes = await ApiClient.get(endpoint);
      pagesFetched++;
      if (Array.isArray(pageRes)) {
        combined.push(...pageRes);
        break;
      }
      if (!pageRes || !Array.isArray(pageRes.results)) break;
      combined.push(...pageRes.results);
      nextUrl = pageRes.next || null;
    }

    return combined;
  },

  _mapStudentFromBackend(student) {
    const id = student.id;
    return {
      id,
      admissionNumber: student.admission_number || student.studentId ||
        (/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(id || '') ? '' : (id || '')),
      fullName: student.full_name || student.fullName || '',
      gender: student.gender || 'Male',
      dateOfBirth: student.date_of_birth || student.dateOfBirth || '',
      parentPhone: student.parent_phone || student.parentPhone || '',
      classId: student.classroom || student.classId || student.classroom_id || '',
      registrationDate: student.registration_date || student.registrationDate || '',
      status: student.status || 'Active',
    };
  },

  _getActiveSessionUser() {
    const session = Storage.get(Storage.KEYS.SESSION, null);
    if (!session) return null;
    if (session.role === 'TEACHER') {
      const teachers = Storage.get(Storage.KEYS.TEACHERS, []);
      const t = teachers.find(x => (session.email && x.email.toLowerCase() === session.email.toLowerCase()) || x.id === session.teacherId);
      session.teacherDetails = t || null;
    }
    return session;
  },

  _checkPermission(module, action) {
    const user = this._getActiveSessionUser();
    if (!user) return false; // Fail closed when unauthenticated (DEP-13)
    return Permissions.hasPermission(user, module, action);
  },

  // --- STUDENTS ---
  getStudents() {
    return Storage.get(Storage.KEYS.STUDENTS, []);
  },

  getStudentById(id) {
    const students = this.getStudents();
    return students.find(s => s.id === id) || null;
  },

  getStudentsByClass(classId) {
    const students = this.getStudents();
    return students.filter(s => s.classId === classId);
  },

  addStudent(studentData) {
    return this.createStudent(studentData);
  },

  async createStudent(studentData) {
    if (!this._checkPermission('students', 'add')) {
      throw new Error('You do not have permission to register students.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to save student records. Please sign in again.');
    }

    const response = await API.students.create({
      full_name: (studentData.fullName || '').trim(),
      gender: studentData.gender,
      date_of_birth: studentData.dateOfBirth,
      parent_phone: (studentData.parentPhone || '').trim(),
      classroom: studentData.classId,
      registration_date: studentData.registrationDate || new Date().toISOString().split('T')[0],
      status: studentData.status || 'Active',
    });

    // Use the confirmed API response as the source of truth. Preserve the UUID
    // primary key for relationships and the admission number for display.
    const savedStudent = {
      id: response.id,
      admissionNumber: response.admission_number || response.studentId,
      fullName: response.full_name || response.fullName || studentData.fullName.trim(),
      gender: response.gender || studentData.gender,
      dateOfBirth: response.date_of_birth || response.dateOfBirth || studentData.dateOfBirth,
      parentPhone: response.parent_phone || response.parentPhone || studentData.parentPhone.trim(),
      classId: response.classroom || response.classId || response.class_id || studentData.classId,
      registrationDate: response.registration_date || response.registrationDate || studentData.registrationDate,
      status: response.status || studentData.status || 'Active',
    };
    const students = this.getStudents().filter(student =>
      student.id !== savedStudent.id && student.admissionNumber !== savedStudent.admissionNumber
    );
    students.push(savedStudent);
    Storage.set(Storage.KEYS.STUDENTS, students);
    return savedStudent;
  },

  async updateStudent(id, studentData) {
    if (!this._checkPermission('students', 'edit')) {
      throw new Error('Permission denied: You do not have permission to edit student records.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to update student records. Please sign in again.');
    }

    const payload = {
      full_name: (studentData.fullName || '').trim(),
      fullName: (studentData.fullName || '').trim(),
      gender: studentData.gender,
      date_of_birth: studentData.dateOfBirth,
      dateOfBirth: studentData.dateOfBirth,
      parent_phone: (studentData.parentPhone || '').trim(),
      parentPhone: (studentData.parentPhone || '').trim(),
      classroom: studentData.classId,
      classId: studentData.classId,
      registration_date: studentData.registrationDate,
      registrationDate: studentData.registrationDate,
      status: studentData.status || 'Active'
    };

    const response = await API.students.update(id, payload);

    const updatedStudent = {
      id: response.id || id,
      admissionNumber: response.admission_number || response.studentId || studentData.admissionNumber,
      fullName: response.full_name || response.fullName || payload.full_name,
      gender: response.gender || payload.gender,
      dateOfBirth: response.date_of_birth || response.dateOfBirth || payload.date_of_birth,
      parentPhone: response.parent_phone || response.parentPhone || payload.parent_phone,
      classId: response.classroom || response.classId || response.class_id || payload.classroom,
      registrationDate: response.registration_date || response.registrationDate || payload.registration_date,
      status: response.status || payload.status || 'Active',
    };

    const students = this.getStudents();
    const index = students.findIndex(s => s.id === id);
    if (index !== -1) {
      students[index] = updatedStudent;
    } else {
      students.push(updatedStudent);
    }
    Storage.set(Storage.KEYS.STUDENTS, students);
    return updatedStudent;
  },

  async deleteStudent(id) {
    if (!this._checkPermission('students', 'delete')) {
      throw new Error('Permission denied: You do not have permission to delete student records.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to delete student records. Please sign in again.');
    }

    await API.students.delete(id);

    let students = this.getStudents();
    students = students.filter(s => s.id !== id);
    Storage.set(Storage.KEYS.STUDENTS, students);
    return { success: true };
  },

  // --- CLASSES ---
  getClasses() {
    return Storage.get(Storage.KEYS.CLASSES, []);
  },

  getClassById(id) {
    const classes = this.getClasses();
    return classes.find(c => c.id === id) || null;
  },

  async addClass(classData) {
    const payload = {
      name: classData.name.trim(),
      section: classData.section ? classData.section.trim() : 'A',
      room: classData.room ? classData.room.trim() : '',
      capacity: parseInt(classData.capacity, 10) || 30,
      teacher: classData.teacherId || classData.teacher || null,
      teacherId: classData.teacherId || classData.teacher || null,
      academic_year: classData.academicYear || classData.academic_year || '2026-2027',
      academicYear: classData.academicYear || classData.academic_year || '2026-2027'
    };
    const res = await API.classes.create(payload);
    const newClass = {
      id: res.id,
      name: res.name,
      section: res.section || 'A',
      room: res.room || '',
      capacity: res.capacity || 30,
      teacherId: res.teacherId || (res.teacher ? String(res.teacher) : ''),
      academicYear: res.academicYear || res.academic_year || '2026-2027',
      status: res.status || 'ACTIVE'
    };
    const classes = this.getClasses();
    const idx = classes.findIndex(c => c.id === newClass.id);
    if (idx !== -1) {
      classes[idx] = newClass;
    } else {
      classes.push(newClass);
    }
    Storage.set(Storage.KEYS.CLASSES, classes);
    return newClass;
  },

  async updateClass(id, classData) {
    const payload = {
      name: classData.name.trim(),
      section: classData.section ? classData.section.trim() : 'A',
      room: classData.room ? classData.room.trim() : '',
      capacity: parseInt(classData.capacity, 10) || 30,
      teacher: classData.teacherId !== undefined ? (classData.teacherId || null) : (classData.teacher !== undefined ? (classData.teacher || null) : null),
      teacherId: classData.teacherId !== undefined ? (classData.teacherId || null) : (classData.teacher !== undefined ? (classData.teacher || null) : null),
      academic_year: classData.academicYear || classData.academic_year || '2026-2027',
      academicYear: classData.academicYear || classData.academic_year || '2026-2027'
    };
    const res = await API.classes.update(id, payload);
    const updatedClass = {
      id: res.id || id,
      name: res.name || payload.name,
      section: res.section || payload.section,
      room: res.room !== undefined ? res.room : payload.room,
      capacity: res.capacity || payload.capacity,
      teacherId: res.teacherId !== undefined ? (res.teacherId || '') : (res.teacher ? String(res.teacher) : ''),
      academicYear: res.academicYear || res.academic_year || payload.academic_year,
      status: res.status || 'ACTIVE'
    };
    const classes = this.getClasses();
    const index = classes.findIndex(c => c.id === id);
    if (index !== -1) {
      classes[index] = updatedClass;
    } else {
      classes.push(updatedClass);
    }
    Storage.set(Storage.KEYS.CLASSES, classes);
    return updatedClass;
  },

  async deleteClass(id) {
    // Check if class has active students
    const students = this.getStudentsByClass(id);
    if (students.length > 0) {
      return { success: false, reason: `Cannot delete class containing ${students.length} active students.` };
    }
    await API.classes.delete(id);
    let classes = this.getClasses();
    classes = classes.filter(c => c.id !== id);
    Storage.set(Storage.KEYS.CLASSES, classes);
    return { success: true };
  },

  // --- ACADEMIC YEARS ---
  getAcademicYearRecords() {
    return Storage.get(Storage.KEYS.ACADEMIC_YEARS, []);
  },

  getAcademicYears() {
    const years = new Set();
    const records = this.getAcademicYearRecords();
    records.forEach(r => {
      if (r.name) years.add(String(r.name).trim());
    });
    const settings = this.getSettings();
    if (settings && settings.academicYear) {
      years.add(String(settings.academicYear).trim());
    }
    const classes = this.getClasses();
    classes.forEach(c => {
      if (c.academicYear) years.add(String(c.academicYear).trim());
    });
    const exams = this._getRawExaminations();
    exams.forEach(e => {
      if (e.academicYear) years.add(String(e.academicYear).trim());
    });
    const promotions = Storage.get(Storage.KEYS.PROMOTIONS, []);
    promotions.forEach(p => {
      const py = p.academicYear || p.academic_year;
      if (py) years.add(String(py).trim());
    });
    const monthlyFees = Storage.get(Storage.KEYS.MONTHLY_FEE_STRUCTURES, []);
    monthlyFees.forEach(m => {
      const my = m.academicYear || m.academic_year;
      if (my) years.add(String(my).trim());
    });
    const list = Array.from(years).filter(Boolean);
    list.sort().reverse();
    return list.length > 0 ? list : ['2026-2027'];
  },

  getActiveAcademicYear() {
    const records = this.getAcademicYearRecords();
    const current = records.find(r => r.isCurrent) || records.find(r => r.status === 'ACTIVE');
    if (current && current.name) {
      return current.name;
    }
    const settings = this.getSettings();
    if (settings && settings.academicYear) {
      return String(settings.academicYear).trim();
    }
    const years = this.getAcademicYears();
    return years[0] || '2026-2027';
  },

  getCurrentAcademicYearRecord() {
    const records = this.getAcademicYearRecords();
    return records.find(r => r.isCurrent) || records.find(r => r.status === 'ACTIVE') || records[0] || null;
  },

  _mapAcademicYearFromApi(y) {
    return {
      id: y.id,
      name: y.name || '',
      startDate: y.startDate || y.start_date || '',
      endDate: y.endDate || y.end_date || '',
      status: y.status || 'PLANNED',
      isCurrent: Boolean(y.isCurrent ?? y.is_current),
      classesCount: Number(y.classesCount ?? y.classes_count ?? 0),
      examinationsCount: Number(y.examinationsCount ?? y.examinations_count ?? 0),
      createdAt: y.createdAt || y.created_at || '',
      updatedAt: y.updatedAt || y.updated_at || '',
    };
  },

  clearAcademicYearCache() {
    Storage.remove(Storage.KEYS.ACADEMIC_YEARS);
    this.invalidateSyncResources(['academic-years']);
  },

  clearAcademicCache() {
    [
      Storage.KEYS.STUDENTS,
      Storage.KEYS.CLASSES,
      Storage.KEYS.SUBJECTS,
      Storage.KEYS.TEACHERS,
      Storage.KEYS.ATTENDANCE,
      Storage.KEYS.EXAMINATIONS,
      Storage.KEYS.PROMOTIONS,
      Storage.KEYS.USERS,
    ].forEach(key => {
      if (key) Storage.remove(key);
    });
    this.invalidateSyncResources([
      'students',
      'classes',
      'subjects',
      'teachers',
      'attendance',
      'examinations',
      'promotions',
      'users',
    ]);
  },

  pruneUnauthorizedAcademicYearCache(user = null) {
    const activeUser = user || this._getActiveSessionUser();
    if (!activeUser || !Permissions.canViewAcademicYears(activeUser)) {
      this.clearAcademicYearCache();
    }
  },

  async syncAcademicYearsFromBackend({ rethrowAuthErrors = false } = {}) {
    if (!API || !API.academicYears) return this.getAcademicYearRecords();
    const user = this._getActiveSessionUser();
    if (user && !Permissions.canViewAcademicYears(user)) {
      this.clearAcademicYearCache();
      if (rethrowAuthErrors) {
        const err = new Error('Permission denied: You do not have permission to view academic years.');
        err.status = 403;
        throw err;
      }
      return [];
    }
    try {
      const list = await this._collectPaginatedList(() => API.academicYears.list());
      const mapped = list.map(y => this._mapAcademicYearFromApi(y));
      Storage.set(Storage.KEYS.ACADEMIC_YEARS, mapped);
      return mapped;
    } catch (err) {
      if (err && (err.status === 401 || err.status === 403)) {
        this.clearAcademicYearCache();
        if (rethrowAuthErrors) throw err;
        return [];
      }
      console.warn('Failed to sync academic years from backend:', err);
      return this.getAcademicYearRecords();
    }
  },

  async addAcademicYear(data) {
    if (!API || !API.hasToken()) {
      throw new Error('A backend login is required to create academic years. Please sign in again.');
    }
    const payload = {
      name: String(data.name || '').trim(),
      startDate: data.startDate,
      endDate: data.endDate,
      status: data.status || 'PLANNED',
      isCurrent: Boolean(data.isCurrent),
    };
    const res = await API.academicYears.create(payload);
    await this.syncAcademicYearsFromBackend();
    return this._mapAcademicYearFromApi(res);
  },

  async updateAcademicYear(id, data) {
    if (!API || !API.hasToken()) {
      throw new Error('A backend login is required to update academic years. Please sign in again.');
    }
    const payload = {};
    if (data.name !== undefined) payload.name = String(data.name).trim();
    if (data.startDate !== undefined) payload.startDate = data.startDate;
    if (data.endDate !== undefined) payload.endDate = data.endDate;
    if (data.status !== undefined) payload.status = data.status;
    if (data.isCurrent !== undefined) payload.isCurrent = Boolean(data.isCurrent);
    const res = await API.academicYears.update(id, payload);
    await this.syncAcademicYearsFromBackend();
    return this._mapAcademicYearFromApi(res);
  },

  async setCurrentAcademicYear(id) {
    if (!API || !API.hasToken()) {
      throw new Error('A backend login is required to switch the current academic year. Please sign in again.');
    }
    const res = await API.academicYears.setCurrent(id);
    await this.syncAcademicYearsFromBackend();
    const settings = this.getSettings();
    if (settings && res.name) {
      settings.academicYear = res.name;
      Storage.set(Storage.KEYS.SETTINGS, settings);
    }
    return this._mapAcademicYearFromApi(res);
  },

  async closeAcademicYear(id, data = {}) {
    if (!API || !API.hasToken()) {
      throw new Error('A backend login is required to close an academic year. Please sign in again.');
    }
    const res = await API.academicYears.close(id, data);
    await this.syncAcademicYearsFromBackend();
    return this._mapAcademicYearFromApi(res);
  },

  async deleteAcademicYear(id) {
    if (!API || !API.hasToken()) {
      throw new Error('A backend login is required to delete an academic year. Please sign in again.');
    }
    const res = await API.academicYears.delete(id);
    await this.syncAcademicYearsFromBackend();
    return res;
  },

  // --- SUBJECTS ---
  getSubjects() {
    return Storage.get(Storage.KEYS.SUBJECTS, []);
  },

  _mapSubjectFromApi(subject) {
    return {
      id: subject.id,
      classId: subject.classroom || subject.classId || subject.classroom_id || '',
      name: subject.name || '',
      code: subject.code || '',
      maxMarks: Number(subject.max_marks ?? subject.maxMarks ?? 100),
      passMark: Number(subject.pass_mark ?? subject.passMark ?? 50),
      teacherId: subject.teacher || subject.teacherId || '',
    };
  },

  async syncSubjectsFromBackend() {
    const subjects = await this._collectPaginatedList(() => API.subjects.list());
    const mapped = subjects.map(subject => this._mapSubjectFromApi(subject));
    Storage.set(Storage.KEYS.SUBJECTS, mapped);
    return mapped;
  },

  async _refreshSubjectsAfterMutation() {
    try {
      await this.syncSubjectsFromBackend();
      return true;
    } catch (error) {
      console.warn('Subject was saved, but the subject list could not be refreshed:', error);
      return false;
    }
  },

  getSubjectsByClass(classId) {
    const subjects = this.getSubjects();
    return subjects.filter(s => s.classId === classId);
  },

  addSubject(subjectData) {
    return this.createSubject(subjectData);
  },

  async createSubject(subjectData) {
    if (!API.hasToken()) {
      throw new Error('A backend login is required to save subjects. Please sign in again.');
    }
    const response = await API.subjects.create({
      classroom: subjectData.classId,
      name: (subjectData.name || '').trim(),
      code: subjectData.code ? subjectData.code.trim().toUpperCase() : null,
      max_marks: parseInt(subjectData.maxMarks, 10) || 100,
    });
    const savedSubject = this._mapSubjectFromApi(response);
    if (!savedSubject.id) {
      throw new Error('The backend accepted the subject but did not return its ID.');
    }
    const subjects = this.getSubjects().filter(subject => subject.id !== savedSubject.id);
    subjects.push(savedSubject);
    Storage.set(Storage.KEYS.SUBJECTS, subjects);
    const listRefreshed = await this._refreshSubjectsAfterMutation();
    return { ...savedSubject, refreshWarning: !listRefreshed };
  },

  async updateSubject(id, subjectData) {
    if (!API.hasToken()) {
      throw new Error('A backend login is required to update subjects. Please sign in again.');
    }
    const response = await API.subjects.update(id, {
      classroom: subjectData.classId,
      name: (subjectData.name || '').trim(),
      code: subjectData.code ? subjectData.code.trim().toUpperCase() : null,
      max_marks: parseInt(subjectData.maxMarks, 10) || 100,
    });
    const savedSubject = this._mapSubjectFromApi(response);
    const subjects = this.getSubjects().filter(subject => subject.id !== id && subject.id !== savedSubject.id);
    subjects.push(savedSubject);
    Storage.set(Storage.KEYS.SUBJECTS, subjects);
    const listRefreshed = await this._refreshSubjectsAfterMutation();
    return { ...savedSubject, refreshWarning: !listRefreshed };
  },

  async deleteSubject(id) {
    const exams = this._getRawExaminations();
    let marksExist = false;
    exams.forEach(ex => {
      if (ex.marks) {
        Object.keys(ex.marks).forEach(stId => {
          const entry = ex.marks[stId];
          if (entry && entry[id] !== undefined && entry[id] !== null && entry[id] !== '') {
            marksExist = true;
          }
        });
      }
    });

    if (marksExist) {
      return {
        success: false,
        reason: 'Cannot delete this subject because examination marks have already been recorded for it.'
      };
    }

    if (!API.hasToken()) {
      throw new Error('A backend login is required to delete subjects. Please sign in again.');
    }
    await API.subjects.delete(id);
    const subjects = this.getSubjects().filter(subject => subject.id !== id);
    Storage.set(Storage.KEYS.SUBJECTS, subjects);
    const listRefreshed = await this._refreshSubjectsAfterMutation();
    return { success: true, refreshWarning: !listRefreshed };
  },

  // --- TEACHERS ---
  getTeachers() {
    return Storage.get(Storage.KEYS.TEACHERS, []);
  },

  getTeacherById(id) {
    const teachers = this.getTeachers();
    return teachers.find(t => t.id === id) || null;
  },

  getTeacherByEmail(email) {
    const teachers = this.getTeachers();
    return teachers.find(t => t.email.toLowerCase() === email.toLowerCase()) || null;
  },

  _mapTeacherFromApi(teacher) {
    return {
      id: teacher.id,
      teacherCode: teacher.teacher_code || teacher.teacherCode || '',
      fullName: teacher.full_name || teacher.fullName || '',
      email: teacher.email || '',
      phone: teacher.phone || '',
      specialization: teacher.specialization || '',
      joinedDate: teacher.joined_date || teacher.joinedDate || teacher.joiningDate || '',
      assignedClassIds: teacher.assigned_class_ids || teacher.assignedClassIds || [],
      assignedSubjectIds: teacher.assigned_subject_ids || teacher.assignedSubjectIds || [],
      accountStatus: teacher.account_status || teacher.accountStatus || 'Active',
    };
  },

  async syncTeachersFromBackend() {
    const teachers = await this._collectPaginatedList(() => API.teachers.list());
    const mapped = teachers.map(teacher => this._mapTeacherFromApi(teacher));
    Storage.set(Storage.KEYS.TEACHERS, mapped);
    return mapped;
  },

  async _refreshTeachersAfterMutation() {
    try {
      await this.syncTeachersFromBackend();
      return true;
    } catch (error) {
      console.warn('Teacher was saved, but the teacher list could not be refreshed:', error);
      return false;
    }
  },

  addTeacher(teacherData) {
    return this.createTeacher(teacherData);
  },

  async createTeacher(teacherData) {
    if (!API.hasToken()) {
      throw new Error('A backend login is required to save teachers. Please sign in again.');
    }
    const response = await API.teachers.create({
      full_name: (teacherData.fullName || '').trim(),
      email: (teacherData.email || '').trim().toLowerCase(),
      phone: (teacherData.phone || '').trim(),
      account_status: teacherData.accountStatus || 'Active',
      specialization: (teacherData.specialization || '').trim(),
      joined_date: teacherData.joinedDate || new Date().toISOString().split('T')[0],
      assigned_class_ids: teacherData.assignedClassIds || [],
      assigned_subject_ids: teacherData.assignedSubjectIds || [],
    });
    const savedTeacher = this._mapTeacherFromApi(response);
    if (!savedTeacher.id) throw new Error('The backend accepted the teacher but did not return its ID.');
    const teachers = this.getTeachers().filter(teacher => teacher.id !== savedTeacher.id);
    teachers.push(savedTeacher);
    Storage.set(Storage.KEYS.TEACHERS, teachers);
    const listRefreshed = await this._refreshTeachersAfterMutation();
    return { ...savedTeacher, refreshWarning: !listRefreshed };
  },

  async updateTeacher(id, teacherData) {
    if (!API.hasToken()) {
      throw new Error('A backend login is required to update teachers. Please sign in again.');
    }
    const response = await API.teachers.update(id, {
      full_name: (teacherData.fullName || '').trim(),
      email: (teacherData.email || '').trim().toLowerCase(),
      phone: (teacherData.phone || '').trim(),
      account_status: teacherData.accountStatus || 'Active',
      specialization: (teacherData.specialization || '').trim(),
      joined_date: teacherData.joinedDate || new Date().toISOString().split('T')[0],
      assigned_class_ids: teacherData.assignedClassIds || [],
      assigned_subject_ids: teacherData.assignedSubjectIds || [],
    });
    const savedTeacher = this._mapTeacherFromApi(response);
    const teachers = this.getTeachers().filter(teacher => teacher.id !== id && teacher.id !== savedTeacher.id);
    teachers.push(savedTeacher);
    Storage.set(Storage.KEYS.TEACHERS, teachers);
    const listRefreshed = await this._refreshTeachersAfterMutation();
    return { ...savedTeacher, refreshWarning: !listRefreshed };
  },

  async deleteTeacher(id) {
    if (!API.hasToken()) {
      throw new Error('A backend login is required to delete teachers. Please sign in again.');
    }
    await API.teachers.delete(id);
    const teachers = this.getTeachers().filter(teacher => teacher.id !== id);
    Storage.set(Storage.KEYS.TEACHERS, teachers);
    const listRefreshed = await this._refreshTeachersAfterMutation();
    return { success: true, refreshWarning: !listRefreshed };
  },

  // --- ATTENDANCE ---
  getAttendance(filters = {}) {
    let records = Storage.get(Storage.KEYS.ATTENDANCE, []);
    if (filters.classId) records = records.filter(r => r.classId === filters.classId);
    if (filters.date) records = records.filter(r => r.date === filters.date);
    if (filters.studentId) records = records.filter(r => r.studentId === filters.studentId);
    if (filters.status) records = records.filter(r => r.status === filters.status);
    return records;
  },

  async saveAttendanceBatch(classId, date, teacherId, studentStatusMap, excuseReasonsMap = {}) {
    if (!this._checkPermission('attendance', 'add') && !this._checkPermission('attendance', 'edit')) {
      return { success: false, reason: 'Permission denied: You do not have authority to save attendance.' };
    }
    const user = this._getActiveSessionUser();
    const isAdmin = Permissions.isAdmin(user);

    let records = Storage.get(Storage.KEYS.ATTENDANCE, []);
    const now = new Date().toISOString();

    // Check if attendance for this class and date already exists
    const existing = records.filter(r => r.classId === classId && r.date === date);
    
    // Remove existing records for this class & date to prevent duplicates
    records = records.filter(r => !(r.classId === classId && r.date === date));

    // Create new records (Teachers can never mark Excused)
    const sanitizedStatusMap = {};
    Object.keys(studentStatusMap).forEach(studentId => {
      let status = studentStatusMap[studentId];
      if (!isAdmin && status === 'Excused') status = 'Absent';
      sanitizedStatusMap[studentId] = status;
      records.push({
        id: Storage.uuid('att'),
        studentId,
        classId,
        teacherId: teacherId || '',
        date,
        status,
        excusedReason: status === 'Excused' ? (excuseReasonsMap[studentId] || '') : '',
        recordedAt: now
      });
    });

    if (API && API.hasToken()) {
      try {
        await API.attendance.batch({
          classId,
          date,
          studentStatusMap: sanitizedStatusMap,
          excusedReasons: excuseReasonsMap
        });
      } catch (err) {
        console.warn('Failed to persist attendance batch to server API:', err);
      }
    }

    Storage.set(Storage.KEYS.ATTENDANCE, records);
    return { success: true, count: Object.keys(studentStatusMap).length, wasUpdate: existing.length > 0 };
  },

  async updateAttendanceRecord(id, newStatus, excusedReason = '') {
    const user = this._getActiveSessionUser();
    if (user && !Permissions.isAdmin(user)) return false;

    const records = Storage.get(Storage.KEYS.ATTENDANCE, []);
    const index = records.findIndex(r => r.id === id);
    if (index === -1) return false;

    records[index].status = newStatus;
    if (newStatus === 'Excused') {
      records[index].excusedReason = excusedReason;
    } else {
      delete records[index].excusedReason;
    }
    records[index].updatedAt = new Date().toISOString();

    if (API && API.hasToken() && records[index].id) {
      try {
        await API.attendance.update(records[index].id, {
          status: newStatus,
          excused_reason: newStatus === 'Excused' ? excusedReason : null
        });
      } catch (err) {
        console.warn('Failed to update attendance on server API:', err);
      }
    }

    Storage.set(Storage.KEYS.ATTENDANCE, records);
    return records[index];
  },

  // --- EXAMINATIONS & MARKS ---
  _getRawExaminations(filters = {}) {
    let exams = Storage.get(Storage.KEYS.EXAMINATIONS, []);
    if (filters.classId) exams = exams.filter(e => e.classId === filters.classId);
    if (filters.subjectId) exams = exams.filter(e => e.subjectId === filters.subjectId || (!e.subjectId && e.marks));
    if (filters.examType) {
      const targetType = String(filters.examType).trim().toLowerCase();
      exams = exams.filter(e => String(e.examType || '').trim().toLowerCase() === targetType);
    }
    if (filters.examName !== undefined && filters.examName !== '') {
      const targetName = String(filters.examName).trim().toLowerCase();
      exams = exams.filter(e => String(e.examName || '').trim().toLowerCase() === targetName);
    }
    if (filters.academicYear) exams = exams.filter(e => e.academicYear === filters.academicYear);
    if (filters.term) exams = exams.filter(e => e.term === filters.term);
    return exams;
  },

  getExaminations(filters = {}, requestingUser = null) {
    const user = requestingUser || this._getActiveSessionUser();
    const rawExams = this._getRawExaminations(filters);

    if (!user || Permissions.isAdmin(user)) {
      if (user && !Permissions.hasPermission(user, 'examinations', 'view')) {
        return [];
      }
      return rawExams;
    }

    // Strict Teacher Isolation: require examinations.view, assigned class, and assigned subject(s)
    if (!Permissions.hasPermission(user, 'examinations', 'view')) {
      return [];
    }

    const assignedClassIds = Permissions.getTeacherAssignedClassIds(user);
    const assignedSubjectIds = Permissions.getTeacherAssignedSubjectIds(user);

    // Reject explicit unauthorized class request immediately
    if (filters.classId && !assignedClassIds.includes(filters.classId)) {
      return [];
    }

    const allSubjects = this.getSubjects();
    const sanitized = [];

    rawExams.forEach(exam => {
      if (!assignedClassIds.includes(exam.classId)) return;
      if (exam.subjectId && !assignedSubjectIds.includes(exam.subjectId)) return;

      const allowedClassSubjects = allSubjects.filter(
        s => s.classId === exam.classId && assignedSubjectIds.includes(s.id)
      );
      if (allowedClassSubjects.length === 0) return;

      // Reject explicit unauthorized subject request
      if (filters.subjectId && !allowedClassSubjects.some(s => s.id === filters.subjectId)) {
        return;
      }

      const targetSubjects = filters.subjectId
        ? allowedClassSubjects.filter(s => s.id === filters.subjectId)
        : allowedClassSubjects;
      const allowedSubIdSet = new Set(targetSubjects.map(s => s.id));

      // Strip all unassigned subject keys, activity scores, and cross-teacher totals
      const scopedMarks = {};
      if (exam.marks) {
        Object.keys(exam.marks).forEach(stId => {
          const entry = exam.marks[stId];
          if (!entry) return;
          const cleanEntry = {};
          let scopedTotal = 0;

          allowedSubIdSet.forEach(subId => {
            if (entry[subId] !== undefined) {
              cleanEntry[subId] = entry[subId];
              const num = parseFloat(entry[subId]);
              if (!isNaN(num)) scopedTotal += num;
            }
          });
          cleanEntry.total = scopedTotal;
          scopedMarks[stId] = cleanEntry;
        });
      }

      sanitized.push({
        ...exam,
        marks: scopedMarks
      });
    });

    return sanitized;
  },

  async saveExaminationRecord(examData, requestingUser = null) {
    const user = requestingUser || this._getActiveSessionUser();
    const canAdd = user ? Permissions.hasPermission(user, 'examinations', 'add') : this._checkPermission('examinations', 'add');
    const canEdit = user ? Permissions.hasPermission(user, 'examinations', 'edit') : this._checkPermission('examinations', 'edit');
    if (!canAdd && !canEdit) {
      return { success: false, authorized: false, error: 'Permission denied: You do not have authority to save examination marks.' };
    }

    if (!examData || !examData.classId || !examData.subjectId || !examData.examType || !examData.academicYear) {
      return { success: false, authorized: false, error: 'Missing required examination parameters (Class, Subject, Examination Type, Academic Year).' };
    }

    if (!['Midterm', 'Final', 'Other'].includes(examData.examType)) {
      return { success: false, authorized: true, error: 'Invalid Examination Type. Must be Midterm, Final, or Other.' };
    }

    const cleanedExamName = examData.examType === 'Other' ? String(examData.examName || '').trim() : '';
    if (examData.examType === 'Other' && !cleanedExamName) {
      return { success: false, authorized: true, error: 'Examination Name is required for Other Examination.' };
    }

    const isAdmin = !user || Permissions.isAdmin(user);
    const allClassSubjects = this.getSubjectsByClass(examData.classId);
    const targetSubject = allClassSubjects.find(s => s.id === examData.subjectId);
    if (!targetSubject) {
      return { success: false, authorized: true, error: 'Selected subject does not belong to the selected class.' };
    }

    const classStudentIds = new Set(this.getStudentsByClass(examData.classId).map(s => s.id));
    const maxVal = parseFloat(targetSubject.maxMarks) || 100;

    if (!isAdmin) {
      if (!Permissions.canAccessClassMarks(user, examData.classId)) {
        return { success: false, authorized: false, error: 'Access denied: This class or its subjects are not assigned to you.' };
      }
      if (!Permissions.canEditSubjectMarks(user, examData.classId, examData.subjectId)) {
        return { success: false, authorized: false, error: 'Access denied: This subject is not assigned to your teaching profile.' };
      }
    }

    // Validate every student and single-subject mark before saving
    const incomingMarks = examData.marks || {};
    const scopedMarks = {};
    for (const stId of Object.keys(incomingMarks)) {
      if (!classStudentIds.has(stId)) {
        return { success: false, authorized: false, error: `Invalid student ${stId}: does not belong to the selected class.` };
      }
      const stuPayload = incomingMarks[stId] || {};
      const rawVal = typeof stuPayload === 'object' && stuPayload !== null ? stuPayload[examData.subjectId] : stuPayload;

      if (typeof stuPayload === 'object' && stuPayload !== null) {
        const extraKeys = Object.keys(stuPayload).filter(k => k !== examData.subjectId && k !== 'total' && k !== 'activity');
        if (extraKeys.length > 0) {
          return { success: false, authorized: true, error: 'Single-subject marks entry only accepts marks for the selected subject.' };
        }
      }

      if (rawVal !== null && rawVal !== undefined && String(rawVal).trim() !== '') {
        const num = Number(rawVal);
        if (Number.isNaN(num) || num < 0 || num > maxVal) {
          return {
            success: false,
            authorized: true,
            error: `Invalid score for ${targetSubject.name}: must be between 0 and ${maxVal}.`
          };
        }
        scopedMarks[stId] = { [examData.subjectId]: num };
      } else {
        scopedMarks[stId] = { [examData.subjectId]: null };
      }
    }

    let backendExam = null;
    if (API && API.hasToken()) {
      try {
        const apiRes = await API.examinations.saveMarks({
          classId: examData.classId,
          subjectId: examData.subjectId,
          examType: examData.examType,
          examName: cleanedExamName,
          academicYear: examData.academicYear,
          marks: scopedMarks,
        });
        backendExam = apiRes && apiRes.examination ? apiRes.examination : null;
      } catch (err) {
        return {
          success: false,
          authorized: true,
          error: (err && err.message) || 'Failed to save examination marks to the server.'
        };
      }
    }

    const exams = Storage.get(Storage.KEYS.EXAMINATIONS, []);
    const index = exams.findIndex(e =>
      (backendExam && e.id === backendExam.id) ||
      (e.classId === examData.classId &&
        e.subjectId === examData.subjectId &&
        e.examType === examData.examType &&
        e.academicYear === examData.academicYear &&
        String(e.examName || '').trim().toLowerCase() === cleanedExamName.toLowerCase())
    );

    const finalMarks = {};
    if (backendExam && Array.isArray(backendExam.marks)) {
      backendExam.marks.forEach(mark => {
        const stId = mark.studentId || mark.student;
        const subId = mark.subjectId || mark.subject;
        if (!stId || !subId) return;
        finalMarks[stId] ||= {};
        finalMarks[stId][subId] = Number(mark.score);
      });
    } else {
      Object.keys(scopedMarks).forEach(stId => {
        const val = scopedMarks[stId][examData.subjectId];
        if (val !== null && val !== undefined) {
          finalMarks[stId] = { [examData.subjectId]: val, total: val };
        }
      });
    }

    const record = {
      id: (backendExam && backendExam.id) || (index !== -1 ? exams[index].id : Storage.uuid('exam')),
      classId: examData.classId,
      subjectId: examData.subjectId,
      subjectName: (backendExam && backendExam.subjectName) || targetSubject.name,
      examType: examData.examType,
      examName: cleanedExamName,
      academicYear: examData.academicYear,
      maxMarks: (backendExam && backendExam.maxMarks) || maxVal,
      term: null,
      recordedDate: (backendExam && backendExam.recordedDate) || (index !== -1 && exams[index].recordedDate) || new Date().toISOString().split('T')[0],
      updatedAt: (backendExam && backendExam.updated_at) || new Date().toISOString(),
      marks: finalMarks
    };

    if (index !== -1) {
      exams[index] = record;
    } else {
      exams.push(record);
    }

    Storage.set(Storage.KEYS.EXAMINATIONS, exams);
    return { ...record, success: true, authorized: true };
  },

  // Historical Examination Query preserving historical class & subject isolation
  getStudentHistoricalExams(filters = {}, requestingUser = null) {
    const { studentId, classId, academicYear, examType, examName, subjectId } = filters;
    const user = requestingUser || this._getActiveSessionUser();
    const isAdmin = !user || Permissions.isAdmin(user);

    const teacherAssignedClasses = !isAdmin ? Permissions.getTeacherAssignedClassIds(user) : null;
    const teacherAssignedSubjects = !isAdmin ? Permissions.getTeacherAssignedSubjectIds(user) : null;

    if (!isAdmin) {
      if (!Permissions.hasPermission(user, 'examinations', 'view')) return [];
      if (classId && !teacherAssignedClasses.includes(classId)) return [];
      if (subjectId && !teacherAssignedSubjects.includes(subjectId)) return [];
      if (studentId) {
        const st = this.getStudentById(studentId);
        if (st && !teacherAssignedClasses.includes(st.classId)) return [];
      }
    }

    const exams = this.getExaminations({
      classId: classId || undefined,
      academicYear: academicYear || undefined,
      examType: examType || undefined,
      examName: examName || undefined,
      subjectId: subjectId || undefined
    }, user);

    const classes = this.getClasses();
    const subjects = this.getSubjects();
    const students = this.getStudents();

    const results = [];

    exams.forEach(exam => {
      if (teacherAssignedClasses && !teacherAssignedClasses.includes(exam.classId)) return;
      if (!exam.marks) return;

      const cls = classes.find(c => c.id === exam.classId);
      let examSubjects = exam.subjectId
        ? subjects.filter(s => s.id === exam.subjectId)
        : subjects.filter(s => s.classId === exam.classId);
      if (teacherAssignedSubjects) {
        examSubjects = examSubjects.filter(s => teacherAssignedSubjects.includes(s.id));
      }
      if (subjectId) {
        examSubjects = examSubjects.filter(s => s.id === subjectId);
      }
      if (examSubjects.length === 0) return;

      // Build ranking map for this historical exam if Admin
      const rankingList = [];
      if (isAdmin) {
        Object.keys(exam.marks).forEach(stId => {
          const m = exam.marks[stId];
          let rowSum = 0;
          if (exam.subjectId) {
            rowSum = parseFloat(m[exam.subjectId]) || 0;
          } else {
            rowSum = parseFloat(m.total) || 0;
          }
          rankingList.push({ studentId: stId, total: rowSum });
        });
        rankingList.sort((a, b) => b.total - a.total);
        let rank = 1;
        for (let i = 0; i < rankingList.length; i++) {
          if (i > 0 && rankingList[i].total === rankingList[i - 1].total) {
            rankingList[i].position = rankingList[i - 1].position;
          } else {
            rankingList[i].position = rank;
          }
          rank++;
        }
      }

      const targetStudentIds = studentId ? (exam.marks[studentId] ? [studentId] : []) : Object.keys(exam.marks);

      targetStudentIds.forEach(stId => {
        const student = students.find(s => s.id === stId);
        const markEntry = exam.marks[stId];
        if (!markEntry) return;

        const subjectRows = [];
        let scopedTotal = 0;
        let maxPossibleTotal = 0;

        examSubjects.forEach(sub => {
          const rawScore = markEntry[sub.id];
          const hasScore = rawScore !== undefined && rawScore !== null && rawScore !== '';
          const scoreVal = hasScore ? parseFloat(rawScore) : null;
          if (scoreVal !== null && !isNaN(scoreVal)) {
            scopedTotal += scoreVal;
          }
          const subMax = exam.subjectId && exam.maxMarks ? Number(exam.maxMarks) : (parseFloat(sub.maxMarks) || 100);
          maxPossibleTotal += subMax;
          subjectRows.push({
            subjectId: sub.id,
            subjectName: sub.name,
            subjectCode: sub.code || '',
            maxMarks: subMax,
            score: scoreVal
          });
        });

        const includeActivity = isAdmin && !exam.subjectId && !subjectId && markEntry.activity !== null && markEntry.activity !== undefined && !isNaN(markEntry.activity);
        const activityScore = includeActivity ? parseFloat(markEntry.activity) : null;
        if (activityScore !== null && isAdmin) {
          scopedTotal += activityScore;
        }

        const totalMarks = isAdmin && !exam.subjectId && !subjectId && markEntry.total !== undefined
          ? markEntry.total
          : Math.round(scopedTotal * 100) / 100;
        const posObj = isAdmin ? rankingList.find(r => r.studentId === stId) : null;

        if (subjectRows.length === 0 && subjectId) return;

        results.push({
          examId: exam.id,
          studentId: stId,
          studentName: student ? student.fullName : stId,
          historicalClassId: exam.classId,
          historicalClassName: cls ? cls.name : exam.classId,
          academicYear: exam.academicYear,
          term: exam.term || null,
          examType: exam.examType,
          examName: exam.examName || '',
          subjectId: exam.subjectId || null,
          recordedDate: exam.recordedDate || '',
          subjectRows,
          activityScore: isAdmin ? activityScore : null,
          totalMarks,
          maxPossibleTotal,
          position: posObj ? posObj.position : null
        });
      });
    });

    return results;
  },

  // --- RESULTS & RANKING ---
  calculateRankings(classId, academicYear, termOrUser = null, maybeUser = null) {
    const user = (termOrUser && typeof termOrUser === 'object')
      ? termOrUser
      : (maybeUser || this._getActiveSessionUser());
    const isAdmin = !user || Permissions.isAdmin(user);
    const teacherAssignedSubs = !isAdmin ? Permissions.getTeacherAssignedSubjectIds(user) : null;
    const teacherAssignedClasses = !isAdmin ? Permissions.getTeacherAssignedClassIds(user) : null;

    if (teacherAssignedClasses && !teacherAssignedClasses.includes(classId)) {
      return { results: [], midtermExists: false, finalExists: false, otherExamsSummary: [], classId, academicYear };
    }

    const students = this.getStudentsByClass(classId);
    const settings = this.getSettings();
    const classSubjects = this.getSubjectsByClass(classId);
    const scopedSubjects = teacherAssignedSubs
      ? classSubjects.filter(s => teacherAssignedSubs.includes(s.id))
      : classSubjects;

    if (!isAdmin && scopedSubjects.length === 0) {
      return { results: [], midtermExists: false, finalExists: false, otherExamsSummary: [], classId, academicYear };
    }

    // Fetch all examinations for class & academicYear, keeping Midterm, Final, and Other strictly separate
    const exams = this.getExaminations({ classId, academicYear }, user);
    const midtermExams = exams.filter(e => (e.examType || '').trim().toLowerCase() === 'midterm');
    const finalExams = exams.filter(e => (e.examType || '').trim().toLowerCase() === 'final');
    const otherExams = exams.filter(e => (e.examType || '').trim().toLowerCase() === 'other');

    const aggregateCategoryTotal = (categoryExams, studentId) => {
      if (!categoryExams || categoryExams.length === 0) return null;
      let sum = 0;
      let found = false;

      // Aggregate across separate single-subject exams (and support legacy multi-subject exams)
      if (scopedSubjects.length > 0) {
        scopedSubjects.forEach(sub => {
          const matchingExam = categoryExams.find(e => e.subjectId === sub.id)
            || categoryExams.find(e => !e.subjectId && e.marks && e.marks[studentId] && e.marks[studentId][sub.id] !== undefined);
          if (matchingExam && matchingExam.marks && matchingExam.marks[studentId]) {
            const val = matchingExam.marks[studentId][sub.id];
            if (val !== undefined && val !== null && val !== '') {
              const num = parseFloat(val);
              if (!isNaN(num)) {
                sum += num;
                found = true;
              }
            }
          }
        });
      }

      // Support legacy fixtures or legacy multi-subject records that only carry `total`
      if (!found) {
        const legacyExam = categoryExams.find(e => !e.subjectId && e.marks && e.marks[studentId] && e.marks[studentId].total !== undefined && e.marks[studentId].total !== null);
        if (legacyExam && isAdmin) {
          sum = parseFloat(legacyExam.marks[studentId].total) || 0;
          found = true;
        }
      } else if (isAdmin) {
        // Add legacy activity if present on a legacy multi-subject exam
        const legacyWithActivity = categoryExams.find(e => !e.subjectId && e.marks && e.marks[studentId] && e.marks[studentId].activity !== null && e.marks[studentId].activity !== undefined);
        if (legacyWithActivity) {
          const act = parseFloat(legacyWithActivity.marks[studentId].activity);
          if (!isNaN(act)) sum += act;
        }
      }

      return found ? Math.round(sum * 100) / 100 : null;
    };

    const results = students.map(student => {
      const midTotal = aggregateCategoryTotal(midtermExams, student.id);
      const finTotal = aggregateCategoryTotal(finalExams, student.id);

      let combinedTotal = 0;
      let hasScores = false;

      if (midTotal !== null && finTotal !== null) {
        hasScores = true;
        if (settings.resultCalcMethod === 'sum') {
          combinedTotal = midTotal + finTotal;
        } else if (settings.resultCalcMethod === 'average') {
          combinedTotal = Math.round(((midTotal + finTotal) / 2) * 10) / 10;
        } else if (settings.resultCalcMethod === 'weighted') {
          const wMid = (settings.weightedMidterm || 40) / 100;
          const wFin = (settings.weightedFinal || 60) / 100;
          combinedTotal = Math.round((midTotal * wMid + finTotal * wFin) * 10) / 10;
        } else {
          combinedTotal = midTotal + finTotal;
        }
      } else if (midTotal !== null) {
        hasScores = true;
        combinedTotal = midTotal;
      } else if (finTotal !== null) {
        hasScores = true;
        combinedTotal = finTotal;
      }

      combinedTotal = Math.round(combinedTotal * 100) / 100;

      return {
        studentId: student.id,
        admissionNumber: student.admissionNumber || '',
        studentName: student.fullName,
        gender: student.gender,
        midtermTotal: midTotal,
        finalTotal: finTotal,
        combinedTotal: hasScores ? combinedTotal : 0,
        hasScores,
        position: null
      };
    });

    // Keep eligible students together, ordered by the official combined score.
    // This prevents an ungraded student with a zero total from affecting ties.
    results.sort((a, b) => Number(b.hasScores) - Number(a.hasScores) || b.combinedTotal - a.combinedTotal);

    if (isAdmin) {
      const eligibleResults = results.filter(result => result.hasScores);
      eligibleResults.forEach((result, index) => {
        const previous = eligibleResults[index - 1];
        result.position = previous && result.combinedTotal === previous.combinedTotal
          ? previous.position
          : index + 1;
      });
      results.forEach(result => {
        if (!result.hasScores) result.position = null;
      });
    }

    // Group Other examinations distinctly by custom examName (never mixed into Midterm/Final)
    const otherExamsSummary = otherExams.map(e => {
      const sub = classSubjects.find(s => s.id === e.subjectId);
      return {
        examId: e.id,
        examName: e.examName || 'Other Examination',
        subjectId: e.subjectId || null,
        subjectName: e.subjectName || (sub ? sub.name : 'Subject'),
        maxMarks: e.maxMarks || (sub ? sub.maxMarks : 100),
        marks: e.marks || {},
      };
    });

    const hasCategoryMarks = (categoryExams) => {
      if (!categoryExams || categoryExams.length === 0) return false;
      return categoryExams.some(e => {
        if (!e.marks || typeof e.marks !== 'object') return false;
        return Object.values(e.marks).some(studentMarks => {
          if (!studentMarks) return false;
          if (typeof studentMarks === 'object') {
            return Object.values(studentMarks).some(val => val !== null && val !== undefined && val !== '' && !isNaN(parseFloat(val)));
          }
          return !isNaN(parseFloat(studentMarks));
        });
      });
    };

    return {
      results,
      midtermExists: hasCategoryMarks(midtermExams),
      finalExists: hasCategoryMarks(finalExams),
      otherExamsSummary,
      classId,
      academicYear
    };
  },

  // --- PROMOTION ---
  checkPromotionEligibility(classId, academicYear) {
    const finalExam = this._getRawExaminations({ classId, examType: 'Final', academicYear });
    const hasFinalExam = finalExam && finalExam.length > 0;
    return {
      eligible: hasFinalExam,
      message: hasFinalExam 
        ? 'Final examination marks are registered. Class is eligible for promotion.'
        : 'Final Examination has not been registered yet.'
    };
  },

  async promoteStudents(studentIds, currentClassId, destinationClassId, academicYear) {
    if (!this._checkPermission('students', 'add')) {
      throw new Error('You do not have permission to promote students.');
    }
    if (!API.hasToken()) throw new Error('A backend login is required to promote students. Please sign in again.');
    const result = await API.students.promote({
      student_ids: studentIds,
      source_class: currentClassId,
      destination_class: destinationClassId,
      academic_year: academicYear,
    });
    const updatedStudents = (result.students || []).map(student => this._mapStudentFromBackend(student));
    const updatedIds = new Set(updatedStudents.map(student => student.id));
    Storage.set(Storage.KEYS.STUDENTS, [
      ...this.getStudents().filter(student => !updatedIds.has(student.id)),
      ...updatedStudents,
    ]);
    const promotionHistory = (result.promotions || []).map(record => ({
      id: record.id,
      studentId: record.student || record.student_id,
      previousClassId: record.previous_classroom || record.previous_class_id,
      newClassId: record.new_classroom || record.new_class_id,
      academicYear: record.academic_year || record.academicYear,
      promotedDate: record.promoted_date || record.promotedDate,
      promotedBy: record.promoted_by || record.promotedBy,
    }));
    const existingHistory = Storage.get(Storage.KEYS.PROMOTIONS, []);
    const historyIds = new Set(promotionHistory.map(record => record.id));
    Storage.set(Storage.KEYS.PROMOTIONS, [
      ...promotionHistory,
      ...existingHistory.filter(record => !historyIds.has(record.id)),
    ]);
    return { success: true, count: result.count, promotions: promotionHistory };
  },

  getPromotionHistory(studentId = null) {
    const history = Storage.get(Storage.KEYS.PROMOTIONS, []);
    if (studentId) return history.filter(h => h.studentId === studentId);
    return history;
  },

  // --- FEES & PAYMENTS ---
  /**
   * Returns CONFIRMED payments only.
   * PENDING and FAILED payments are excluded from all balance calculations and ledger views.
   * To show all payments including pending/failed, use getAllPayments().
   */
  getPayments(filters = {}) {
    const user = this._getActiveSessionUser();
    if (user && !Permissions.canAccessFinances(user)) return [];
    return PaymentSyncEngine.getConfirmedPayments(filters);
  },

  /**
   * Returns ALL payments regardless of sync status (for transaction history display).
   * PENDING payments are tagged syncStatus='PENDING', FAILED payments syncStatus='FAILED'.
   */
  getAllPayments(filters = {}) {
    const user = this._getActiveSessionUser();
    if (user && !Permissions.canAccessFinances(user)) return [];
    return PaymentSyncEngine.getAllPayments(filters);
  },

  getInvoices(studentId = null) {
    const user = this._getActiveSessionUser();
    if (user && !Permissions.canAccessFinances(user)) return [];
    const invoices = Storage.get(Storage.KEYS.INVOICES, []);
    if (studentId) return invoices.filter(inv => inv.student === studentId || inv.student_id === studentId || inv.studentId === studentId);
    return invoices;
  },

  getFeeStructures() {
    const user = this._getActiveSessionUser();
    if (user && !Permissions.canAccessFinances(user)) return [];
    return Storage.get(Storage.KEYS.FEE_STRUCTURES, []);
  },

  _mapMonthlyFeeStructure(plan) {
    const legacyMonthlyTotal = (parseFloat(plan.class_fee ?? plan.classFee ?? 0) || 0) +
      (parseFloat(plan.school_fee ?? plan.schoolFee ?? 0) || 0) +
      (parseFloat(plan.other_fee ?? plan.otherFee ?? 0) || 0);
    return {
      id: plan.id,
      classroomId: plan.classroom || plan.classroom_id || plan.classId,
      className: plan.class_name || plan.className || '',
      academicYear: plan.academic_year || plan.academicYear || '',
      effectiveFrom: plan.effective_from || plan.effectiveFrom || '',
      effectiveTo: plan.effective_to || plan.effectiveTo || null,
      monthlyFee: parseFloat(plan.monthly_fee ?? plan.monthlyFee ?? plan.monthly_total ?? plan.monthlyTotal ?? legacyMonthlyTotal),
      monthlyTotal: parseFloat(plan.monthly_total ?? plan.monthlyTotal ?? plan.monthly_fee ?? plan.monthlyFee ?? legacyMonthlyTotal),
      currency: plan.currency || 'USD',
      isActive: plan.is_active ?? plan.isActive ?? false,
      createdAt: plan.created_at || plan.createdAt || '',
    };
  },

  getMonthlyFeeStructures() {
    const user = this._getActiveSessionUser();
    if (user && !Permissions.canAccessFinances(user)) return [];
    return Storage.get(Storage.KEYS.MONTHLY_FEE_STRUCTURES, []);
  },

  async saveMonthlyFeeStructure(payload, id = null) {
    if (!this._checkPermission('fees', id ? 'edit' : 'add')) {
      throw new Error('You do not have permission to manage fee structures.');
    }
    if (!API || !API.hasToken()) {
      throw new Error('A backend connection is required to save fee structures.');
    }
    const request = {
      classroom: payload.classroomId,
      academic_year: payload.academicYear,
      effective_from: payload.effectiveFrom,
      monthly_fee: payload.monthlyFee,
      currency: payload.currency || 'USD',
    };
    const response = id
      ? await API.finances.monthlyFeeStructures.update(id, request)
      : await API.finances.monthlyFeeStructures.create(request);
    const mapped = this._mapMonthlyFeeStructure(response);
    const plans = this.getMonthlyFeeStructures().filter(plan => plan.id !== mapped.id);
    plans.unshift(mapped);
    Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, plans);
    return mapped;
  },

  async setMonthlyFeeStructureActive(id, active) {
    if (!this._checkPermission('fees', 'edit')) {
      throw new Error('You do not have permission to manage fee structures.');
    }
    const method = active ? 'activate' : 'deactivate';
    const response = await API.finances.monthlyFeeStructures[method](id);
    const mapped = this._mapMonthlyFeeStructure(response);
    const plans = this.getMonthlyFeeStructures().filter(plan => plan.id !== id);
    plans.unshift(mapped);
    Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, plans);
    return mapped;
  },

  async generateMonthlyInvoices(month) {
    if (!this._checkPermission('payments', 'add')) {
      throw new Error('You do not have permission to generate monthly obligations.');
    }
    const result = await API.finances.monthlyFeeStructures.generateMonthlyInvoices(month);
    return result;
  },

  async reversePayment(paymentId, reason) {
    if (!this._checkPermission('payments', 'edit')) return null;
    if (API && API.hasToken()) {
      try {
        const rev = await API.finances.payments.reverse(paymentId, reason);
        await this.syncFromBackend(['payments', 'receipts', 'invoices', 'fee-ledger', 'financial-summary']);
        return rev;
      } catch (err) {
        console.warn('API reverse payment failed:', err);
        throw err;
      }
    }
    return null;
  },

  async refundPayment(paymentId, amount, reason) {
    if (!this._checkPermission('payments', 'edit')) return null;
    if (API && API.hasToken()) {
      try {
        const ref = await API.finances.payments.refund(paymentId, amount, reason);
        await this.syncFromBackend(['payments', 'receipts', 'invoices', 'fee-ledger', 'financial-summary']);
        return ref;
      } catch (err) {
        console.warn('API refund payment failed:', err);
        throw err;
      }
    }
    return null;
  },

  /**
   * Records a payment via the PaymentSyncEngine.
   *
   * Returns { localRecord, confirmationPromise }.
   * - localRecord is immediately available with syncStatus=PENDING.
   * - confirmationPromise resolves to the CONFIRMED record once the backend responds.
   * - On backend rejection, the promise rejects and the local record is marked FAILED.
   *
   * IMPORTANT: Only call this via PaymentsView which awaits confirmationPromise before
   * showing success toast or receipt modal.
   */
  async recordPayment(paymentData) {
    if (!this._checkPermission('payments', 'add')) {
      throw new Error('You do not have permission to record payments.');
    }
    if (!paymentData.idempotencyKey) {
      paymentData.idempotencyKey = Storage.uuid('idem');
    }
    return PaymentSyncEngine.submitPayment(paymentData);
  },

  /**
   * Recovers any PENDING payments from a previous session.
   * Called by app.js after login/session refresh.
   */
  async recoverPendingPayments() {
    if (!this._checkPermission('payments', 'add')) return [];
    return PaymentSyncEngine.recoverPending();
  },

  // --- INCOME & EXPENSES MANAGEMENT (ADMIN ONLY) ---
  getIncomes(filters = {}) {
    const user = this._getActiveSessionUser();
    if (user && (!Permissions.isAdmin(user) || !Permissions.hasPermission(user, 'income', 'view'))) return [];
    let items = Storage.get(Storage.KEYS.INCOMES, []);
    if (filters.category) items = items.filter(i => i.category === filters.category);
    if (filters.paymentMethod) items = items.filter(i => i.paymentMethod === filters.paymentMethod);
    if (filters.startDate) items = items.filter(i => i.date >= filters.startDate);
    if (filters.endDate) items = items.filter(i => i.date <= filters.endDate);
    if (filters.search) {
      const q = filters.search.toLowerCase();
      items = items.filter(i =>
        (i.title || '').toLowerCase().includes(q) ||
        (i.category || '').toLowerCase().includes(q) ||
        (i.description || '').toLowerCase().includes(q) ||
        (i.referenceNumber || '').toLowerCase().includes(q)
      );
    }
    return items.sort((a, b) => (b.date || '').localeCompare(a.date || ''));
  },

  _mapFinanceEntryFromBackend(entry, fallbackCategory = 'Other Income') {
    return {
      id: entry.id,
      title: entry.title || '',
      category: entry.category || fallbackCategory,
      description: entry.description || '',
      amount: parseFloat(entry.amount ?? 0),
      paymentMethod: entry.payment_method || entry.paymentMethod || 'Cash',
      date: entry.date || '',
      referenceNumber: entry.reference_number || entry.referenceNumber || '',
      notes: entry.notes || '',
      recordedBy: entry.recorded_by_name || entry.recordedBy || '',
      createdAt: entry.created_at || entry.createdAt || '',
      updatedAt: entry.updated_at || entry.updatedAt || '',
    };
  },

  _buildFinanceEntryPayload(data, defaultCategory, refPrefix, existing = null) {
    const amountNum = parseFloat(data.amount);
    if (!Number.isFinite(amountNum) || amountNum < 0) {
      throw new Error('Amount must be a valid non-negative number.');
    }
    const title = String(data.title || '').trim();
    if (!title) {
      throw new Error('Title is required.');
    }
    const referenceNumber = String(data.referenceNumber ?? data.reference_number ?? '').trim()
      || (existing && existing.referenceNumber)
      || `${refPrefix}-${Date.now().toString().slice(-6)}`;
    return {
      title,
      category: String(data.category || defaultCategory).trim() || defaultCategory,
      description: String(data.description ?? '').trim(),
      amount: amountNum.toFixed(2),
      payment_method: data.paymentMethod || data.payment_method || (existing ? existing.paymentMethod : 'Cash') || 'Cash',
      date: data.date || (existing ? existing.date : '') || new Date().toISOString().split('T')[0],
      reference_number: referenceNumber,
      notes: String(data.notes ?? '').trim(),
    };
  },

  async addIncome(incomeData) {
    if (!this._checkPermission('income', 'add')) {
      throw new Error('Permission denied: You do not have permission to record income entries.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to save income records. Please sign in again.');
    }
    const payload = this._buildFinanceEntryPayload(incomeData, 'Other Income', 'INC');
    const response = await API.finances.incomes.create(payload);
    const saved = this._mapFinanceEntryFromBackend(response, 'Other Income');
    this.invalidateSyncResources(['financial-summary']);
    const incomes = Storage.get(Storage.KEYS.INCOMES, []).filter(item => item.id !== saved.id);
    incomes.unshift(saved);
    Storage.set(Storage.KEYS.INCOMES, incomes);
    return saved;
  },

  async updateIncome(id, incomeData) {
    if (!this._checkPermission('income', 'edit')) {
      throw new Error('Permission denied: You do not have permission to update income entries.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to update income records. Please sign in again.');
    }
    const incomes = Storage.get(Storage.KEYS.INCOMES, []);
    const existing = incomes.find(i => i.id === id) || null;
    const payload = this._buildFinanceEntryPayload(incomeData, 'Other Income', 'INC', existing);
    const response = await API.finances.incomes.update(id, payload);
    const saved = this._mapFinanceEntryFromBackend({ id, ...response }, 'Other Income');
    this.invalidateSyncResources(['financial-summary']);
    const nextIncomes = Storage.get(Storage.KEYS.INCOMES, []).filter(item => item.id !== saved.id);
    nextIncomes.unshift(saved);
    Storage.set(Storage.KEYS.INCOMES, nextIncomes);
    return saved;
  },

  async deleteIncome(id) {
    if (!this._checkPermission('income', 'delete')) {
      throw new Error('Permission denied: You do not have permission to delete income entries.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to delete income records. Please sign in again.');
    }
    await API.finances.incomes.delete(id);
    this.invalidateSyncResources(['financial-summary']);
    const nextIncomes = Storage.get(Storage.KEYS.INCOMES, []).filter(item => item.id !== id);
    Storage.set(Storage.KEYS.INCOMES, nextIncomes);
    return true;
  },

  getExpenses(filters = {}) {
    const user = this._getActiveSessionUser();
    if (user && (!Permissions.isAdmin(user) || !Permissions.hasPermission(user, 'expenses', 'view'))) return [];
    let items = Storage.get(Storage.KEYS.EXPENSES, []);
    if (filters.category) items = items.filter(i => i.category === filters.category);
    if (filters.paymentMethod) items = items.filter(i => i.paymentMethod === filters.paymentMethod);
    if (filters.startDate) items = items.filter(i => i.date >= filters.startDate);
    if (filters.endDate) items = items.filter(i => i.date <= filters.endDate);
    if (filters.search) {
      const q = filters.search.toLowerCase();
      items = items.filter(i =>
        (i.title || '').toLowerCase().includes(q) ||
        (i.category || '').toLowerCase().includes(q) ||
        (i.description || '').toLowerCase().includes(q) ||
        (i.referenceNumber || '').toLowerCase().includes(q)
      );
    }
    return items.sort((a, b) => (b.date || '').localeCompare(a.date || ''));
  },

  async addExpense(expenseData) {
    if (!this._checkPermission('expenses', 'add')) {
      throw new Error('Permission denied: You do not have permission to record expense entries.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to save expense records. Please sign in again.');
    }
    const payload = this._buildFinanceEntryPayload(expenseData, 'Operations', 'EXP');
    const response = await API.finances.expenses.create(payload);
    const saved = this._mapFinanceEntryFromBackend(response, 'Operations');
    this.invalidateSyncResources(['financial-summary']);
    const expenses = Storage.get(Storage.KEYS.EXPENSES, []).filter(item => item.id !== saved.id);
    expenses.unshift(saved);
    Storage.set(Storage.KEYS.EXPENSES, expenses);
    return saved;
  },

  async updateExpense(id, expenseData) {
    if (!this._checkPermission('expenses', 'edit')) {
      throw new Error('Permission denied: You do not have permission to update expense entries.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to update expense records. Please sign in again.');
    }
    const expenses = Storage.get(Storage.KEYS.EXPENSES, []);
    const existing = expenses.find(e => e.id === id) || null;
    const payload = this._buildFinanceEntryPayload(expenseData, 'Operations', 'EXP', existing);
    const response = await API.finances.expenses.update(id, payload);
    const saved = this._mapFinanceEntryFromBackend({ id, ...response }, 'Operations');
    this.invalidateSyncResources(['financial-summary']);
    const nextExpenses = Storage.get(Storage.KEYS.EXPENSES, []).filter(item => item.id !== saved.id);
    nextExpenses.unshift(saved);
    Storage.set(Storage.KEYS.EXPENSES, nextExpenses);
    return saved;
  },

  async deleteExpense(id) {
    if (!this._checkPermission('expenses', 'delete')) {
      throw new Error('Permission denied: You do not have permission to delete expense entries.');
    }
    if (!API.hasToken()) {
      throw new Error('A backend login is required to delete expense records. Please sign in again.');
    }
    await API.finances.expenses.delete(id);
    this.invalidateSyncResources(['financial-summary']);
    const nextExpenses = Storage.get(Storage.KEYS.EXPENSES, []).filter(item => item.id !== id);
    Storage.set(Storage.KEYS.EXPENSES, nextExpenses);
    return true;
  },

  getFinancialOverview(filters = {}) {
    const user = this._getActiveSessionUser();
    const canViewPayments = !user || (Permissions.isAdmin(user) && Permissions.hasPermission(user, 'payments', 'view'));
    const canViewIncome = !user || (Permissions.isAdmin(user) && Permissions.hasPermission(user, 'income', 'view'));
    const canViewExpenses = !user || (Permissions.isAdmin(user) && Permissions.hasPermission(user, 'expenses', 'view'));

    if (user && !canViewPayments && !canViewIncome && !canViewExpenses) {
      return {};
    }

    const hasFilters = Object.values(filters || {}).some(value => value !== undefined && value !== null && value !== '');
    const authoritativeSummary = !hasFilters ? Storage.get(Storage.KEYS.FINANCIAL_OVERVIEW, null) : null;
    const expectedSig = this._getFinancePermissionsSignature(user);
    const cacheMatchesSession = Boolean(
      authoritativeSummary?.data &&
      (!user || !authoritativeSummary.userId || authoritativeSummary.userId === user.id) &&
      (!authoritativeSummary.permissionsSignature || authoritativeSummary.permissionsSignature === expectedSig)
    );

    if (cacheMatchesSession) {
      const data = authoritativeSummary.data;
      const result = {};
      if (canViewPayments && data.student_fee_collections !== undefined) {
        result.studentFeeCollections = parseFloat(data.student_fee_collections || 0);
        result.grossPayments = parseFloat(data.gross_student_fees || 0);
        result.totalReversals = parseFloat(data.total_reversals || 0);
        result.totalRefunds = parseFloat(data.total_refunds || 0);
        result.paymentsCount = this.getPayments().length;
      }
      if (canViewIncome && data.other_income !== undefined) {
        result.otherIncome = parseFloat(data.other_income || 0);
        result.incomesCount = this.getIncomes().length;
      }
      if (canViewPayments && canViewIncome && data.total_income !== undefined) {
        result.totalIncome = parseFloat(data.total_income || 0);
      }
      if (canViewExpenses && data.total_expenses !== undefined) {
        result.totalExpenses = parseFloat(data.total_expenses || 0);
        result.expensesCount = this.getExpenses().length;
      }
      if (canViewPayments && canViewIncome && canViewExpenses && data.net_balance !== undefined) {
        result.netBalance = parseFloat(data.net_balance || 0);
      }
      return result;
    }

    const result = {};
    let studentFeeCollections = 0;
    let otherIncome = 0;
    let totalExpenses = 0;

    if (canViewPayments) {
      let payments = this.getPayments();
      if (filters.month) payments = payments.filter(p => p.month === filters.month);
      if (filters.startDate) payments = payments.filter(p => p.paymentDate >= filters.startDate);
      if (filters.endDate) payments = payments.filter(p => p.paymentDate <= filters.endDate);
      if (filters.paymentMethod) payments = payments.filter(p => p.paymentMethod === filters.paymentMethod);

      const grossPayments = payments
        .filter(p => !p.transactionType || p.transactionType.toUpperCase() === 'PAYMENT')
        .reduce((sum, p) => sum + (parseFloat(p.amountPaid) || 0), 0);
      const totalReversals = payments
        .filter(p => p.transactionType && p.transactionType.toUpperCase() === 'REVERSAL')
        .reduce((sum, p) => sum + (parseFloat(p.amountPaid) || 0), 0);
      const totalRefunds = payments
        .filter(p => p.transactionType && p.transactionType.toUpperCase() === 'REFUND')
        .reduce((sum, p) => sum + (parseFloat(p.amountPaid) || 0), 0);
      studentFeeCollections = Math.max(0, grossPayments - totalReversals - totalRefunds);

      result.studentFeeCollections = studentFeeCollections;
      result.grossPayments = grossPayments;
      result.totalReversals = totalReversals;
      result.totalRefunds = totalRefunds;
      result.paymentsCount = payments.length;
    }

    if (canViewIncome) {
      const incomes = this.getIncomes(filters);
      otherIncome = incomes.reduce((sum, i) => sum + (parseFloat(i.amount) || 0), 0);
      result.otherIncome = otherIncome;
      result.incomesCount = incomes.length;
    }

    if (canViewPayments && canViewIncome) {
      result.totalIncome = studentFeeCollections + otherIncome;
    }

    if (canViewExpenses) {
      const expenses = this.getExpenses(filters);
      totalExpenses = expenses.reduce((sum, e) => sum + (parseFloat(e.amount) || 0), 0);
      result.totalExpenses = totalExpenses;
      result.expensesCount = expenses.length;
    }

    if (canViewPayments && canViewIncome && canViewExpenses) {
      result.netBalance = (studentFeeCollections + otherIncome) - totalExpenses;
    }

    return result;
  },

  // Computes the comprehensive fee status for every student
  getStudentFeeLedger(monthFilter = null) {
    const user = this._getActiveSessionUser();
    const canViewLedger = !user || (
      Permissions.isAdmin(user) &&
      (Permissions.hasPermission(user, 'payments', 'view') || Permissions.hasPermission(user, 'fees', 'view'))
    );
    if (!canViewLedger) return [];
    const students = this.getStudents();
    const payments = this.getPayments();
    const classes = this.getClasses();
    const feeStructures = this.getMonthlyFeeStructures();
    const invoices = Storage.get(Storage.KEYS.INVOICES, []);

    const targetMonth = monthFilter || new Date().toISOString().slice(0, 7); // YYYY-MM
    const authoritativeRows = Storage.get(Storage.KEYS.FEE_LEDGER, {})[targetMonth] || [];
    const authoritativeByStudent = new Map(authoritativeRows.map(row => [row.student_id || row.studentId, row]));

    return students.map(student => {
      const cls = classes.find(c => c.id === student.classId);
      const monthStart = `${targetMonth}-01`;
      const feePlan = feeStructures
        .filter(plan => plan.classroomId === student.classId && (!cls?.academicYear || plan.academicYear === cls.academicYear) && plan.effectiveFrom <= monthStart &&
          (!plan.effectiveTo || plan.effectiveTo >= monthStart))
        .sort((a, b) => b.effectiveFrom.localeCompare(a.effectiveFrom))[0];
      const invoice = invoices.find(inv =>
        (inv.student === student.id || inv.student_id === student.id || inv.studentId === student.id) &&
        inv.month === targetMonth && (inv.status || '').toLowerCase() !== PAYMENT_STATUS.CANCELLED.toLowerCase()
      );
      const authoritativeInvoice = invoice ? authoritativeByStudent.get(student.id) : null;
      const configured = !!invoice || !!(feePlan && feePlan.monthlyFee > 0);
      const totalObligation = invoice
        ? parseFloat(authoritativeInvoice?.total_amount_due ?? invoice.total_amount_due ?? invoice.totalAmountDue ?? 0)
        : configured && feePlan ? feePlan.monthlyFee : 0;
      // Filter payments for this student and target month
      const studentPayments = payments.filter(p => p.studentId === student.id && (!targetMonth || p.month === targetMonth));

      const paymentNet = studentPayments.reduce((sum, payment) => {
        const amount = parseFloat(payment.amountPaid) || 0;
        return sum + (['REVERSAL', 'REFUND'].includes((payment.transactionType || '').toUpperCase()) ? -amount : amount);
      }, 0);
      const invoicePaid = invoice && authoritativeInvoice
        ? parseFloat(authoritativeInvoice.total_amount_paid) || 0
        : invoice && (invoice.total_amount_paid !== undefined || invoice.totalAmountPaid !== undefined)
        ? parseFloat(invoice.total_amount_paid ?? invoice.totalAmountPaid) || 0
        : paymentNet;
      const totalPaid = Math.min(totalObligation, Math.max(0, invoicePaid));
      const outstanding = invoice && authoritativeInvoice
        ? parseFloat(authoritativeInvoice.outstanding_balance) || 0
        : Math.max(0, totalObligation - totalPaid);

      const computedStatus = !configured
        ? PAYMENT_STATUS.NOT_CONFIGURED
        : (
          authoritativeInvoice?.status ||
          (totalObligation > 0 && totalPaid >= totalObligation
            ? PAYMENT_STATUS.PAID
            : (totalPaid > 0 ? PAYMENT_STATUS.PARTIALLY_PAID : PAYMENT_STATUS.UNPAID))
        );

      return {
        studentId: student.id,
        admissionNumber: student.admissionNumber || '',
        studentName: student.fullName,
        className: cls ? cls.name : 'Unassigned',
        classId: student.classId,
        parentPhone: student.parentPhone,
        targetMonth,
        monthlyConfigured: configured,
        invoiceId: invoice ? invoice.id : null,
        feeStructureId: feePlan ? feePlan.id : null,
        monthlyFee: totalObligation,
        totalDue: totalObligation,
        totalPaid,
        outstandingBalance: outstanding,
        status: computedStatus,
        transactions: studentPayments
      };
    });
  },

  // --- USERS ---
  _mapUserFromApi(u) {
    if (!u) return null;
    return {
      id: u.id,
      fullName: u.fullName || u.full_name || '',
      email: (u.email || '').trim().toLowerCase(),
      role: u.role || 'TEACHER',
      status: u.status || (u.is_active === false ? 'Deactivated' : 'Active'),
      is_active: u.is_active !== undefined ? Boolean(u.is_active) : u.status !== 'Deactivated',
      is_superuser: Boolean(u.is_superuser),
      teacherId: u.teacherId || (u.teacher ? String(u.teacher) : ''),
      permissions: u.effective_permissions || u.permissions || undefined,
      createdAt: u.createdAt || (u.created_at ? String(u.created_at).slice(0, 10) : ''),
    };
  },

  _extractApiError(err, fallback) {
    const data = err?.data;
    if (data && typeof data === 'object') {
      if (typeof data.detail === 'string') return data.detail;
      const firstKey = Object.keys(data)[0];
      if (firstKey) {
        const val = data[firstKey];
        if (Array.isArray(val) && val.length) return String(val[0]);
        if (typeof val === 'string') return val;
      }
    }
    return err?.message || fallback;
  },

  getUsers() {
    return Storage.get(Storage.KEYS.USERS, []);
  },

  getUserByEmail(email) {
    const users = this.getUsers();
    return users.find(u => u.email.toLowerCase() === email.toLowerCase()) || null;
  },

  async addUser(userData) {
    if (!API || !API.hasToken()) {
      return { success: false, reason: 'A backend login is required to create user accounts.' };
    }
    const cleanEmail = (userData.email || '').trim().toLowerCase();
    const role = userData.role || 'TEACHER';
    const payload = {
      full_name: (userData.fullName || '').trim(),
      email: cleanEmail,
      role,
      status: userData.status || 'Active',
      password: userData.password,
      teacher: role === 'TEACHER' && userData.teacherId ? userData.teacherId : null,
    };

    try {
      const created = await API.users.create(payload);
      await this.syncFromBackend(['users']);
      return { success: true, user: this._mapUserFromApi(created) };
    } catch (err) {
      return {
        success: false,
        reason: this._extractApiError(err, 'Could not create user account.'),
      };
    }
  },

  async updateUser(id, userData) {
    if (!API || !API.hasToken()) {
      throw new Error('A backend login is required to update user accounts.');
    }
    const existing = this.getUsers().find(u => u.id === id);
    const effectiveRole = userData.role || existing?.role || 'TEACHER';
    const payload = {};
    if (userData.fullName !== undefined) payload.full_name = String(userData.fullName).trim();
    if (userData.email !== undefined) payload.email = String(userData.email).trim().toLowerCase();
    if (userData.role !== undefined) payload.role = userData.role;
    if (userData.status !== undefined) {
      payload.status = userData.status;
      payload.is_active = userData.status === 'Active';
    }
    if (userData.teacherId !== undefined || userData.role !== undefined) {
      payload.teacher = effectiveRole === 'TEACHER' && userData.teacherId ? userData.teacherId : null;
    }

    const updated = await API.users.update(id, payload);
    await this.syncFromBackend(['users']);
    return this._mapUserFromApi(updated);
  },

  async resetUserPassword(id, newPassword) {
    if (!API || !API.hasToken()) {
      throw new Error('A backend login is required to reset user passwords.');
    }
    if (!newPassword) {
      throw new Error('A new password is required.');
    }
    await API.users.resetPassword(id, newPassword);
    return true;
  },

  // --- SETTINGS ---
  getSettings() {
    return Storage.get(Storage.KEYS.SETTINGS, {
      institutionName: 'MADARASATUL AL-IMAAM',
      institutionLogo: '/assets/aistudio/image_6159b039.png',
      contactPhone: '063-4129440',
      contactEmail: '',
      address: 'Hargeisa, Somaliland',
      academicYear: '2026-2027',
      currentTerm: 'Term 1',
      currencySymbol: '$',
      resultCalcMethod: 'sum',
      weightedMidterm: 40,
      weightedFinal: 60
    });
  },

  updateSettings(newSettings) {
    const current = this.getSettings();
    const updated = { ...current, ...newSettings };
    Storage.set(Storage.KEYS.SETTINGS, updated);
    if (API && API.hasToken()) {
      API.settings.patch(newSettings).catch(err => console.warn('Sync settings patch error:', err));
    }
    return updated;
  },

  // --- DASHBOARD METRICS ---
  getDashboardMetrics() {
    const user = this._getActiveSessionUser();
    const isAdmin = Boolean(user) && Permissions.isAdmin(user);
    const canViewPayments = isAdmin && Permissions.hasPermission(user, 'payments', 'view');
    const canViewFees = isAdmin && Permissions.hasPermission(user, 'fees', 'view');
    const canViewIncome = isAdmin && Permissions.hasPermission(user, 'income', 'view');
    const canViewExpenses = isAdmin && Permissions.hasPermission(user, 'expenses', 'view');

    const students = this.getStudents();
    const teachers = this.getTeachers();
    const classes = this.getClasses();
    const today = new Date().toISOString().split('T')[0];
    const todayAttendance = this.getAttendance({ date: today });

    const totalStudents = students.length;
    const totalTeachers = teachers.length;
    const totalClasses = classes.length;

    // Attendance calculation
    const presentCount = todayAttendance.filter(a => a.status === 'Present').length;
    const absentCount = todayAttendance.filter(a => a.status === 'Absent').length;
    const excusedCount = todayAttendance.filter(a => a.status === 'Excused').length;
    const totalAttendanceRecorded = todayAttendance.length;
    const attendancePercentage = totalAttendanceRecorded > 0
      ? Math.round((presentCount / totalAttendanceRecorded) * 100)
      : 0; // 0% if no attendance taken today (never fictitious baseline)

    // Class distribution
    const classDistribution = classes.map(cls => ({
      classId: cls.id,
      className: cls.name,
      studentCount: students.filter(s => s.classId === cls.id).length
    }));

    const metrics = {
      totalStudents,
      totalTeachers,
      totalClasses,
      attendancePercentage,
      attendanceToday: {
        present: presentCount,
        absent: absentCount,
        excused: excusedCount,
        total: totalAttendanceRecorded
      },
      classDistribution,
      recentStudents: [...students].reverse().slice(0, 5),
      recentAttendance: [...todayAttendance].reverse().slice(0, 5)
    };

    if (!isAdmin) {
      return metrics;
    }

    metrics.financialPermissions = {
      payments: canViewPayments,
      fees: canViewFees,
      income: canViewIncome,
      expenses: canViewExpenses,
    };

    const ledger = (canViewPayments || canViewFees) ? this.getStudentFeeLedger() : [];
    const overview = (canViewPayments || canViewIncome || canViewExpenses) ? this.getFinancialOverview() : {};

    if (canViewPayments) {
      const payments = this.getPayments();
      metrics.monthlyFeesCollected = overview.studentFeeCollections !== undefined
        ? overview.studentFeeCollections
        : ledger.reduce((sum, item) => sum + item.totalPaid, 0);
      metrics.recentTransactions = [...payments].slice(0, 5);
    }

    if (canViewFees) {
      metrics.outstandingFees = ledger.reduce((sum, item) => sum + item.outstandingBalance, 0);
      metrics.totalFeeObligation = ledger.reduce((sum, item) => sum + item.totalDue, 0);
      metrics.feeStatusSummary = {
        paidCount: ledger.filter(item => item.status === PAYMENT_STATUS.PAID).length,
        partiallyPaidCount: ledger.filter(item => item.status === PAYMENT_STATUS.PARTIALLY_PAID).length,
        unpaidCount: ledger.filter(item => item.status === PAYMENT_STATUS.UNPAID).length,
      };
    }

    if (canViewIncome && overview.otherIncome !== undefined) {
      metrics.otherIncome = overview.otherIncome;
    }

    if (canViewExpenses && overview.totalExpenses !== undefined) {
      metrics.totalExpenses = overview.totalExpenses;
    }

    if (canViewPayments && canViewIncome && canViewExpenses && overview.netBalance !== undefined) {
      metrics.netBalance = overview.netBalance;
    }

    return metrics;
  },

  async syncFromBackend(resources = null) {
    if (!API || !API.hasToken()) return false;
    const requested = Array.isArray(resources) ? new Set(resources) : null;
    const wants = (...names) => !requested || names.some(name => requested.has(name));
    const versionedResources = new Set(requested || ALL_SYNC_RESOURCES);
    if (versionedResources.has('payments') || versionedResources.has('receipts')) {
      versionedResources.add('payments');
      versionedResources.add('receipts');
    }
    const requestEpochs = new Map([...versionedResources].map(resource => {
      const epoch = ++nextSyncEpoch;
      syncEpochs.set(resource, epoch);
      return [resource, epoch];
    }));
    const isCurrent = resource => requestEpochs.has(resource) && syncEpochs.get(resource) === requestEpochs.get(resource);
    let failedSections = 0;
    const user = this._getActiveSessionUser();
    try {
      // Refresh only requested domains when called by the application sync layer.
      // No resource list means the full initial/session sync for existing callers.
      if (wants('settings') && (!user || Permissions.isAdmin(user))) try {
        const settings = await API.settings.get();
        if (settings && typeof settings === 'object') {
          Storage.set(Storage.KEYS.SETTINGS, { ...Storage.get(Storage.KEYS.SETTINGS, {}), ...settings });
        }
      } catch (err) {
        failedSections++;
      }

      if (wants('academic-years') || wants('classes') || wants('settings')) try {
        await this.syncAcademicYearsFromBackend();
      } catch (err) {
        console.warn('Could not load academic years from backend:', err);
      }

      if (wants('classes')) try {
        const classes = await this._collectPaginatedList(() => API.classes.list());
        const mapped = classes.map(c => ({
          id: c.id,
          name: c.name,
          section: c.section || 'A',
          room: c.room || '',
          capacity: c.capacity || 30,
          teacherId: c.teacher || c.teacher_id || c.teacherId || '',
          academicYear: c.academic_year || c.academicYear || '2026-2027',
          status: c.status || 'ACTIVE'
        }));
        Storage.set(Storage.KEYS.CLASSES, mapped);
      } catch (err) { failedSections++; }

      if (wants('subjects')) try {
        await this.syncSubjectsFromBackend();
      } catch (err) {
        console.warn('Could not load subjects from the backend:', err);
        failedSections++;
      }

      if (wants('teachers')) try {
        await this.syncTeachersFromBackend();
      } catch (err) {
        console.warn('Could not load teachers from the backend:', err);
        failedSections++;
      }

      if (wants('students')) try {
        const students = await this._collectPaginatedList(() => API.students.list());
        const mapped = students.map(student => this._mapStudentFromBackend(student));
        Storage.set(Storage.KEYS.STUDENTS, mapped);
      } catch (err) {
        console.warn('Could not load students from the backend:', err);
        failedSections++;
      }

      if (wants('attendance')) try {
        const attList = await this._collectPaginatedList(() => API.attendance.list());
        const mapped = attList.map(a => ({
          id: a.id,
          studentId: a.studentId || a.student || a.student_id,
          classId: a.classId || a.classroom || a.classroom_id,
          date: a.date,
          status: a.status,
          excusedReason: a.excusedReason || a.excused_reason || ''
        }));
        Storage.set(Storage.KEYS.ATTENDANCE, mapped);
      } catch (err) { failedSections++; }

      if (wants('examinations')) try {
        const examList = await this._collectPaginatedList(() => API.examinations.list());
        const mapped = examList.map(e => {
          const marks = {};
          (Array.isArray(e.marks) ? e.marks : []).forEach(mark => {
            const studentId = mark.studentId || mark.student || mark.student_id;
            const subjectId = mark.subjectId || mark.subject || mark.subject_id;
            if (!studentId || !subjectId) return;
            marks[studentId] ||= {};
            marks[studentId][subjectId] = Number(mark.score);
          });
          return {
            id: e.id,
            classId: e.classId || e.classroom || e.classroom_id,
            subjectId: e.subjectId || e.subject || e.subject_id || null,
            subjectName: e.subjectName || e.subject_name || '',
            examType: e.examType || e.exam_type,
            examName: e.examName || e.exam_name || '',
            academicYear: e.academicYear || e.academic_year,
            maxMarks: e.maxMarks !== undefined && e.maxMarks !== null ? Number(e.maxMarks) : (e.max_marks !== undefined && e.max_marks !== null ? Number(e.max_marks) : null),
            term: e.term || null,
            recordedDate: e.recordedDate || e.recorded_date,
            updatedAt: e.updated_at || e.updatedAt || null,
            marks
          };
        });
        Storage.set(Storage.KEYS.EXAMINATIONS, mapped);
      } catch (err) { failedSections++; }

      if (wants('promotion') && user && Permissions.isAdmin(user)) try {
        const history = await this._collectPaginatedList(() => API.students.promotions());
        Storage.set(Storage.KEYS.PROMOTIONS, history.map(record => ({
          id: record.id,
          studentId: record.student || record.student_id,
          previousClassId: record.previous_classroom || record.previous_class_id,
          newClassId: record.new_classroom || record.new_class_id,
          academicYear: record.academic_year || record.academicYear,
          promotedDate: record.promoted_date || record.promotedDate,
          promotedBy: record.promoted_by || record.promotedBy,
        })));
      } catch (err) { failedSections++; }

      // Finance resources are loaded independently with granular per-module RBAC so
      // unauthorized financial data is purged and never fetched or retained in cache.
      if (user) {
        this.pruneUnauthorizedFinancialCache(user);
      }
      const canSyncFees = !user || (Permissions.isAdmin(user) && Permissions.hasPermission(user, 'fees', 'view'));
      const canSyncPayments = !user || (Permissions.isAdmin(user) && Permissions.hasPermission(user, 'payments', 'view'));
      const canSyncIncome = !user || (Permissions.isAdmin(user) && Permissions.hasPermission(user, 'income', 'view'));
      const canSyncExpenses = !user || (Permissions.isAdmin(user) && Permissions.hasPermission(user, 'expenses', 'view'));
      const canSyncOverview = canSyncPayments || canSyncIncome || canSyncExpenses;

      if (canSyncFees && wants('fee-structures')) {
        try {
          const fees = await this._collectPaginatedList(() => API.finances.feeStructures.list());
          if (isCurrent('fee-structures')) Storage.set(Storage.KEYS.FEE_STRUCTURES, fees);
        } catch (e) { failedSections++; }
        try {
          const monthly = await this._collectPaginatedList(() => API.finances.monthlyFeeStructures.list());
          if (isCurrent('fee-structures')) Storage.set(Storage.KEYS.MONTHLY_FEE_STRUCTURES, monthly.map(plan => this._mapMonthlyFeeStructure(plan)));
        } catch (e) { failedSections++; }
      }

      if (canSyncFees && wants('invoices')) {
        try {
          const invoices = await this._collectPaginatedList(() => API.finances.invoices.list());
          const uniqueInvoices = [...new Map(invoices.filter(invoice => invoice?.id).map(invoice => [invoice.id, invoice])).values()];
          if (isCurrent('invoices')) Storage.set(Storage.KEYS.INVOICES, uniqueInvoices);
        } catch (e) { failedSections++; }
      }

      if (canSyncPayments && (wants('payments') || wants('receipts'))) {
        try {
          const payments = await this._collectPaginatedList(() => API.finances.payments.list());
          const mappedRows = payments.map(p => ({
            id: p.id,
            backendId: p.id,
            studentId: p.student || p.student_id || p.studentId,
            feeCategory: p.fee_category || p.feeCategory || 'Tuition Fee',
            month: p.month || '',
            amountDue: parseFloat(p.amount_due || p.amountDue || 0),
            amountPaid: parseFloat(p.amount_paid || p.amountPaid || p.amount || 0),
            paymentMethod: p.payment_method || p.paymentMethod || 'Cash',
            paymentDate: p.payment_date || p.paymentDate || '',
            transactionRef: p.transaction_ref || p.transactionRef || '',
            receiptNumber: p.receipt_number || p.receiptNumber || '',
            invoiceId: p.invoice || p.invoice_id || p.invoiceId || null,
            idempotencyKey: p.idempotency_key || p.idempotencyKey || null,
            transactionType: p.transaction_type || p.transactionType || 'PAYMENT',
            syncStatus: p.sync_status || p.syncStatus || PAYMENT_SYNC_STATUS.CONFIRMED,
            recordedBy: p.recorded_by_name || p.recordedBy || 'Administrator',
            notes: p.notes || '',
          }));
          const mapped = [...new Map(mappedRows.map(payment => [payment.backendId || payment.idempotencyKey || payment.id, payment])).values()];
          const serverKeys = new Set(mapped.flatMap(payment => [payment.id, payment.backendId, payment.idempotencyKey].filter(Boolean)));
          const localUnconfirmed = Storage.get(Storage.KEYS.PAYMENTS, []).filter(payment =>
            [PAYMENT_SYNC_STATUS.PENDING, PAYMENT_SYNC_STATUS.FAILED].includes(payment.syncStatus) &&
            ![payment.id, payment.backendId, payment.idempotencyKey].some(key => key && serverKeys.has(key))
          );
          if (isCurrent('payments')) Storage.set(Storage.KEYS.PAYMENTS, [...mapped, ...localUnconfirmed]);
        } catch (e) { failedSections++; }
      }

      if (canSyncPayments && wants('fee-ledger')) {
        try {
          const month = this._activeFeeLedgerMonth || new Date().toISOString().slice(0, 7);
          const ledgerRes = await API.finances.payments.ledger({ month });
          const rows = Array.isArray(ledgerRes) ? ledgerRes : (ledgerRes.ledger || []);
          if (isCurrent('fee-ledger')) {
            const cachedLedger = Storage.get(Storage.KEYS.FEE_LEDGER, {});
            Storage.set(Storage.KEYS.FEE_LEDGER, { ...cachedLedger, [month]: rows });
          }
        } catch (e) { failedSections++; }
      }

      if (wants('financial-summary')) {
        if (canSyncOverview) {
          try {
            const overview = await API.finances.overview();
            if (isCurrent('financial-summary')) {
              Storage.set(Storage.KEYS.FINANCIAL_OVERVIEW, {
                data: overview,
                fetchedAt: new Date().toISOString(),
                userId: user?.id || null,
                permissionsSignature: this._getFinancePermissionsSignature(user),
              });
            }
          } catch (e) { failedSections++; }
        }
        if (canSyncIncome) {
          try {
            const incomes = await this._collectPaginatedList(() => API.finances.incomes.list());
            const mapped = incomes.map(i => this._mapFinanceEntryFromBackend(i, 'Other Income'));
            if (isCurrent('financial-summary')) Storage.set(Storage.KEYS.INCOMES, mapped);
          } catch (e) { failedSections++; }
        }
        if (canSyncExpenses) {
          try {
            const expenses = await this._collectPaginatedList(() => API.finances.expenses.list());
            const mapped = expenses.map(e => this._mapFinanceEntryFromBackend(e, 'Operations'));
            if (isCurrent('financial-summary')) Storage.set(Storage.KEYS.EXPENSES, mapped);
          } catch (e) { failedSections++; }
        }
      }

      if (wants('users') && user && Permissions.isAdmin(user)) {
        try {
          const users = await this._collectPaginatedList(() => API.users.list());
          Storage.set(Storage.KEYS.USERS, users.map(u => this._mapUserFromApi(u)));
        } catch (e) { failedSections++; }
      }

      return failedSections === 0;
    } catch (err) {
      console.warn('syncFromBackend caught exception:', err);
      return false;
    }
  }
};
