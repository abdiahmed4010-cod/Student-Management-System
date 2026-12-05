/**
 * AL-IMAAMA - Central Academic Year Management Module
 * Comprehensive view for managing academic sessions, atomic current session switching,
 * dates validation, and lifecycle states (PLANNED, ACTIVE, COMPLETED).
 */

import { Data } from './data.js';
import { Components, escapeHtml } from './components.js';
import { I18n } from './i18n.js';
import { Auth } from './auth.js';
import { Permissions } from './permissions.js';

function extractAcademicYearError(err, fallback = 'Operation failed.') {
  const status = err?.status ?? err?.response?.status ?? null;
  if (status === 401) {
    return 'Your session has expired. Please sign in again.';
  }
  const payload = err?.data || err?.response?.data || null;
  if (payload && typeof payload === 'object') {
    if (typeof payload.detail === 'string' && payload.detail.trim()) return payload.detail;
    if (Array.isArray(payload.detail) && payload.detail.length) return String(payload.detail[0]);
    if (Array.isArray(payload.non_field_errors) && payload.non_field_errors.length) return String(payload.non_field_errors[0]);
    for (const key of ['endDate', 'end_date', 'startDate', 'start_date', 'name', 'status', 'replacement_year_id']) {
      const val = payload[key];
      if (Array.isArray(val) && val.length) return String(val[0]);
      if (typeof val === 'string' && val.trim()) return val;
    }
  }
  if (status === 403) {
    return 'Permission denied: You are not authorized to perform this academic year action.';
  }
  return err?.message || fallback;
}

export const AcademicYearsView = {
  container: null,

  _getPermissions(user = null) {
    const activeUser = user || Auth.getCurrentUser();
    return {
      user: activeUser,
      canView: Permissions.canViewAcademicYears(activeUser),
      canCreate: Permissions.canCreateAcademicYears(activeUser),
      canEdit: Permissions.canEditAcademicYears(activeUser),
      canSetCurrent: Permissions.canSetCurrentAcademicYear(activeUser),
      canClose: Permissions.canCloseAcademicYear(activeUser),
      canDelete: Permissions.canDeleteAcademicYears(activeUser),
    };
  },

  async render(container) {
    this.container = container;
    const perms = this._getPermissions();
    if (!perms.canView) {
      Data.clearAcademicYearCache();
      this.renderAccessDenied(
        container,
        'You do not have permission to view academic year records.'
      );
      return;
    }

    this.renderLoading(container);

    try {
      await Data.syncAcademicYearsFromBackend({ rethrowAuthErrors: true });
      await Data.syncFromBackend(['classes', 'settings']);
    } catch (err) {
      if (err && (err.status === 401 || err.status === 403)) {
        Data.clearAcademicYearCache();
        this.renderAccessDenied(container, extractAcademicYearError(err), err.status);
        return;
      }
      console.warn('Error loading academic years:', err);
    }

    this.renderContent();
  },

  renderAccessDenied(container, message, httpStatus = 403) {
    const state = httpStatus === 401 ? 'unauthenticated' : 'no-permission';
    container.innerHTML = `
      <div role="alert" data-academic-years-state="${state}" class="bg-white rounded-xl border border-rose-200 p-8 text-center shadow-xs space-y-2">
        <h2 class="text-base font-bold text-rose-800">${httpStatus === 401 ? 'Session Expired' : 'Access Restricted'}</h2>
        <p class="text-sm text-slate-600">${escapeHtml(message)}</p>
      </div>
    `;
  },

  renderLoading(container) {
    container.innerHTML = `
      <div class="space-y-6">
        <div class="flex items-center justify-between">
          <div>
            <h1 class="text-2xl font-bold text-slate-900 tracking-tight">Academic Years</h1>
            <p class="text-sm text-slate-500 mt-1">Institutional academic sessions & operational calendar</p>
          </div>
        </div>
        <div class="bg-white rounded-xl border border-slate-200/80 p-12 text-center shadow-xs">
          <div class="inline-flex items-center justify-center p-3 rounded-full bg-blue-50 text-blue-900 mb-4 animate-spin">
            ${Components.icon('refresh-cw', 'w-6 h-6')}
          </div>
          <p class="text-sm font-medium text-slate-600">Loading academic sessions...</p>
        </div>
      </div>
    `;
  },

  renderContent() {
    if (!this.container) return;
    const perms = this._getPermissions();
    if (!perms.canView) {
      Data.clearAcademicYearCache();
      this.renderAccessDenied(this.container, 'You do not have permission to view academic year records.');
      return;
    }

    const records = Data.getAcademicYearRecords();
    const currentYear = Data.getCurrentAcademicYearRecord();
    const activeYearName = Data.getActiveAcademicYear();
    const hasAnyMutationPerm = perms.canCreate || perms.canEdit || perms.canSetCurrent || perms.canClose || perms.canDelete;

    this.container.innerHTML = `
      <div class="space-y-6" data-academic-years-state="ready" data-academic-years-mode="${hasAnyMutationPerm ? 'manage' : 'read-only'}">
        <!-- Top Header & Primary Action -->
        <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <div class="flex items-center gap-3">
              <div class="w-10 h-10 rounded-xl bg-blue-900 text-amber-400 flex items-center justify-center shadow-xs">
                ${Components.icon('calendar-range', 'w-5 h-5')}
              </div>
              <div>
                <h1 class="text-2xl font-bold text-slate-900 tracking-tight">Academic Years</h1>
                <p class="text-sm text-slate-500 mt-0.5">Manage school years, active sessions, and multi-year transitions</p>
              </div>
            </div>
          </div>
          <div class="flex items-center gap-3">
            ${perms.canCreate ? `
              <button id="btn-create-academic-year" class="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-blue-900 hover:bg-blue-800 text-white font-medium text-sm transition-colors shadow-xs">
                ${Components.icon('plus', 'w-4 h-4')}
                <span>New Academic Year</span>
              </button>
            ` : (!hasAnyMutationPerm ? `
              <span data-badge="read-only" class="inline-flex items-center px-3 py-1.5 rounded-lg bg-slate-100 text-slate-600 text-xs font-semibold border border-slate-200">Read-only access</span>
            ` : '')}
          </div>
        </div>

        <!-- Current Academic Year Hero Callout -->
        ${this.renderCurrentYearBanner(currentYear, activeYearName, perms)}

        <!-- Academic Years Records Table -->
        <div class="bg-white rounded-xl border border-slate-200/80 shadow-xs overflow-hidden">
          <div class="px-6 py-4 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-slate-50/50">
            <div>
              <h2 class="text-base font-bold text-slate-900">Registered Academic Years</h2>
              <p class="text-xs text-slate-500 mt-0.5">Authoritative records controlling classes, examinations, and promotions</p>
            </div>
            <div class="text-xs font-medium text-slate-500">
              Total Sessions: <span class="font-bold text-slate-800 font-mono">${records.length}</span>
            </div>
          </div>

          <div class="overflow-x-auto">
            <table class="w-full text-left text-sm">
              <thead class="bg-slate-50 text-slate-600 text-xs uppercase tracking-wider font-semibold border-b border-slate-200">
                <tr>
                  <th class="py-3.5 px-6">Academic Year</th>
                  <th class="py-3.5 px-6">Date Range</th>
                  <th class="py-3.5 px-6">Status</th>
                  <th class="py-3.5 px-6">Current Session</th>
                  <th class="py-3.5 px-6 text-center">Associated Classes</th>
                  ${hasAnyMutationPerm ? '<th class="py-3.5 px-6 text-right">Actions</th>' : ''}
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100 text-slate-700">
                ${records.length === 0 ? `
                  <tr>
                    <td colspan="${hasAnyMutationPerm ? 6 : 5}" class="py-12 text-center text-slate-400">
                      ${Components.icon('calendar', 'w-8 h-8 mx-auto mb-2 text-slate-300')}
                      <p class="text-sm font-medium">No academic years registered yet.</p>
                      ${perms.canCreate ? '<p class="text-xs text-slate-400 mt-1">Click "New Academic Year" to establish your first session.</p>' : ''}
                    </td>
                  </tr>
                ` : records.map(y => this.renderYearRow(y, perms, hasAnyMutationPerm)).join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    this.bindEvents();
  },

  renderCurrentYearBanner(currentYear, activeYearName, perms = this._getPermissions()) {
    if (!currentYear) {
      return `
        <div class="bg-amber-50 border border-amber-200 rounded-xl p-5 flex items-center gap-4 text-amber-900">
          <div class="w-10 h-10 rounded-lg bg-amber-100 flex items-center justify-center shrink-0 text-amber-700">
            ${Components.icon('alert-circle', 'w-5 h-5')}
          </div>
          <div>
            <h3 class="text-sm font-bold">No Active Academic Year Designated</h3>
            <p class="text-xs text-amber-700 mt-0.5">Please set one of the registered academic years as the current operational session.</p>
          </div>
        </div>
      `;
    }

    const startFormatted = currentYear.startDate ? this.formatDate(currentYear.startDate) : 'Not specified';
    const endFormatted = currentYear.endDate ? this.formatDate(currentYear.endDate) : 'Not specified';
    const isClosed = currentYear.status === 'COMPLETED';

    return `
      <div class="bg-gradient-to-r from-blue-900 via-blue-950 to-slate-900 rounded-2xl p-6 text-white shadow-md relative overflow-hidden">
        <div class="absolute right-0 top-0 bottom-0 w-1/3 bg-radial from-amber-500/10 to-transparent pointer-events-none"></div>
        <div class="flex flex-col md:flex-row md:items-center justify-between gap-6 relative z-10">
          <div class="space-y-2">
            <div class="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-amber-400/20 text-amber-300 border border-amber-400/30 text-xs font-semibold uppercase tracking-wider">
              ${Components.icon('check-circle', 'w-3.5 h-3.5')}
              <span>Current Active Session</span>
            </div>
            <h2 class="text-3xl font-extrabold tracking-tight text-white flex items-center gap-3">
              <span>${escapeHtml(currentYear.name)}</span>
            </h2>
            <div class="flex flex-wrap items-center gap-4 text-xs text-slate-300">
              <span class="inline-flex items-center gap-1.5">
                ${Components.icon('calendar', 'w-4 h-4 text-amber-400')}
                <span>${escapeHtml(startFormatted)} &mdash; ${escapeHtml(endFormatted)}</span>
              </span>
              <span class="inline-flex items-center gap-1.5">
                ${Components.icon('school', 'w-4 h-4 text-amber-400')}
                <span>${Number(currentYear.classesCount) || 0} Class${currentYear.classesCount === 1 ? '' : 'es'} Active</span>
              </span>
              <span class="inline-flex items-center gap-1.5">
                ${Components.icon('file-spreadsheet', 'w-4 h-4 text-amber-400')}
                <span>${Number(currentYear.examinationsCount) || 0} Examination${currentYear.examinationsCount === 1 ? '' : 's'}</span>
              </span>
            </div>
          </div>
          ${((perms.canEdit && !isClosed) || (perms.canClose && !isClosed)) ? `
            <div class="flex items-center gap-3 shrink-0">
              ${perms.canEdit && !isClosed ? `
                <button data-action="edit" data-id="${escapeHtml(currentYear.id)}" class="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-white/10 hover:bg-white/20 text-white text-xs font-semibold transition-colors border border-white/20">
                  ${Components.icon('edit', 'w-3.5 h-3.5')}
                  <span>Edit Dates</span>
                </button>
              ` : ''}
              ${perms.canClose && !isClosed ? `
                <button data-action="close" data-id="${escapeHtml(currentYear.id)}" data-name="${escapeHtml(currentYear.name)}" class="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-amber-500 hover:bg-amber-600 text-slate-950 text-xs font-bold transition-colors">
                  ${Components.icon('check-square', 'w-3.5 h-3.5')}
                  <span>Close Session</span>
                </button>
              ` : ''}
            </div>
          ` : ''}
        </div>
      </div>
    `;
  },

  renderYearRow(year, perms = this._getPermissions(), showActionsColumn = true) {
    const isCurrent = Boolean(year.isCurrent);
    const isClosed = year.status === 'COMPLETED';
    const startFormatted = year.startDate ? this.formatDate(year.startDate) : '—';
    const endFormatted = year.endDate ? this.formatDate(year.endDate) : '—';

    let statusBadge = '';
    if (year.status === 'ACTIVE') {
      statusBadge = `<span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
        <span class="w-1.5 h-1.5 rounded-full bg-emerald-500"></span> Active
      </span>`;
    } else if (year.status === 'PLANNED') {
      statusBadge = `<span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-sky-50 text-sky-700 border border-sky-200">
        <span class="w-1.5 h-1.5 rounded-full bg-sky-500"></span> Planned
      </span>`;
    } else {
      statusBadge = `<span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-600 border border-slate-200">
        <span class="w-1.5 h-1.5 rounded-full bg-slate-400"></span> Completed
      </span>`;
    }

    const currentBadge = isCurrent
      ? `<span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold bg-amber-50 text-amber-800 border border-amber-300">
          ${Components.icon('check', 'w-3 h-3 text-amber-600')} Current Year
        </span>`
      : `<span class="text-slate-400 text-xs font-mono">&mdash;</span>`;

    const canDeleteRecord = !isCurrent && year.classesCount === 0 && year.examinationsCount === 0;

    return `
      <tr class="hover:bg-slate-50/80 transition-colors ${isCurrent ? 'bg-amber-50/20' : ''}">
        <td class="py-4 px-6 font-bold text-slate-900 font-mono">
          <div class="flex items-center gap-2">
            <span>${escapeHtml(year.name)}</span>
            ${isCurrent ? '<span class="w-2 h-2 rounded-full bg-amber-500" title="Active Operating Session"></span>' : ''}
          </div>
        </td>
        <td class="py-4 px-6 text-slate-600 text-xs">
          <span>${escapeHtml(startFormatted)} &mdash; ${escapeHtml(endFormatted)}</span>
        </td>
        <td class="py-4 px-6">
          ${statusBadge}
        </td>
        <td class="py-4 px-6">
          ${currentBadge}
        </td>
        <td class="py-4 px-6 text-center">
          <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-mono font-medium ${year.classesCount > 0 ? 'bg-blue-50 text-blue-900 border border-blue-200' : 'bg-slate-50 text-slate-500'}">
            ${Components.icon('school', 'w-3 h-3')}
            ${Number(year.classesCount) || 0}
          </span>
        </td>
        ${showActionsColumn ? `
          <td class="py-4 px-6 text-right">
            <div class="flex items-center justify-end gap-1.5">
              ${perms.canSetCurrent && !isCurrent && !isClosed ? `
                <button data-action="set-current" data-id="${escapeHtml(year.id)}" data-name="${escapeHtml(year.name)}" title="Set as Current Academic Year" class="p-1.5 rounded-lg text-slate-500 hover:text-blue-900 hover:bg-blue-50 transition-colors">
                  ${Components.icon('check-circle', 'w-4 h-4')}
                </button>
              ` : ''}

              ${perms.canClose && !isClosed ? `
                <button data-action="close" data-id="${escapeHtml(year.id)}" data-name="${escapeHtml(year.name)}" title="Close Academic Year" class="p-1.5 rounded-lg text-slate-500 hover:text-amber-700 hover:bg-amber-50 transition-colors">
                  ${Components.icon('check-square', 'w-4 h-4')}
                </button>
              ` : ''}

              ${perms.canEdit && !isClosed ? `
                <button data-action="edit" data-id="${escapeHtml(year.id)}" title="Edit Academic Year" class="p-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-slate-100 transition-colors">
                  ${Components.icon('edit', 'w-4 h-4')}
                </button>
              ` : ''}

              ${perms.canDelete ? `
                <button data-action="delete" data-id="${escapeHtml(year.id)}" data-name="${escapeHtml(year.name)}" data-is-current="${isCurrent}" data-classes="${escapeHtml(year.classesCount)}" data-exams="${escapeHtml(year.examinationsCount)}" title="${isCurrent ? 'Cannot delete: Designated current active academic year' : (canDeleteRecord ? 'Delete Academic Year' : 'Cannot delete: Associated records exist')}" class="p-1.5 rounded-lg ${canDeleteRecord ? 'text-slate-400 hover:text-rose-600 hover:bg-rose-50' : 'text-slate-300 cursor-not-allowed'} transition-colors">
                  ${Components.icon('trash-2', 'w-4 h-4')}
                </button>
              ` : ''}
            </div>
          </td>
        ` : ''}
      </tr>
    `;
  },

  bindEvents() {
    // New Academic Year Button
    const createBtn = document.getElementById('btn-create-academic-year');
    if (createBtn) {
      createBtn.addEventListener('click', () => this.openCreateModal());
    }

    // Row Actions via Event Delegation
    this.container.querySelectorAll('[data-action]').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const action = btn.dataset.action;
        const id = btn.dataset.id;
        const name = btn.dataset.name;
        const isCurrent = btn.dataset.isCurrent === 'true';
        const classes = parseInt(btn.dataset.classes || '0', 10);
        const exams = parseInt(btn.dataset.exams || '0', 10);

        if (action === 'edit') {
          const records = Data.getAcademicYearRecords();
          const target = records.find(r => r.id === id);
          if (target) this.openEditModal(target);
        } else if (action === 'set-current') {
          this.confirmSetCurrent(id, name);
        } else if (action === 'close') {
          this.confirmClose(id, name);
        } else if (action === 'delete') {
          this.confirmDelete(id, name, isCurrent, classes, exams);
        }
      });
    });
  },

  openCreateModal() {
    const perms = this._getPermissions();
    if (!perms.canCreate) {
      Components.showToast('Permission denied: You do not have permission to create academic years.', 'error', 4000);
      return;
    }

    const modalContent = `
      <div class="space-y-4">
        <div class="border-b border-slate-100 pb-3 flex items-center justify-between">
          <div class="flex items-center gap-2.5">
            <div class="w-8 h-8 rounded-lg bg-blue-900 text-amber-400 flex items-center justify-center">
              ${Components.icon('calendar-range', 'w-4 h-4')}
            </div>
            <div>
              <h3 class="text-base font-bold text-slate-900">Create Academic Year</h3>
              <p class="text-xs text-slate-500">Register a new school calendar session</p>
            </div>
          </div>
        </div>

        <form id="form-create-academic-year" class="space-y-4 text-xs text-slate-700">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Academic Year Name <span class="text-rose-500">*</span></label>
            <input type="text" name="name" required placeholder="e.g. 2027-2028" class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 font-mono text-sm" />
            <p class="text-[11px] text-slate-400 mt-1">Institutional standard format: YYYY-YYYY</p>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label class="block font-semibold text-slate-700 mb-1">Start Date <span class="text-rose-500">*</span></label>
              <input type="date" name="startDate" required class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 text-xs" />
            </div>
            <div>
              <label class="block font-semibold text-slate-700 mb-1">End Date <span class="text-rose-500">*</span></label>
              <input type="date" name="endDate" required class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 text-xs" />
            </div>
          </div>

          <div>
            <label class="block font-semibold text-slate-700 mb-1">Initial Status</label>
            <select name="status" class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 text-xs bg-white">
              <option value="PLANNED" selected>Planned (Upcoming session)</option>
              <option value="ACTIVE">Active (Current operating session)</option>
              <option value="COMPLETED">Completed (Archived session)</option>
            </select>
          </div>

          ${perms.canSetCurrent ? `
            <div class="pt-2">
              <label class="inline-flex items-center gap-2 cursor-pointer select-none">
                <input type="checkbox" name="isCurrent" class="w-4 h-4 rounded text-blue-900 border-slate-300 focus:ring-blue-900" />
                <span class="text-xs font-semibold text-slate-800">Set as Current Operating Academic Year immediately</span>
              </label>
              <p class="text-[11px] text-slate-500 ml-6 mt-0.5">Note: This will atomically activate this session and demote the current active year.</p>
            </div>
          ` : ''}

          <div id="create-error-msg" class="hidden p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs"></div>

          <div class="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
            <button type="button" id="btn-cancel-create" class="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 font-medium transition-colors">
              Cancel
            </button>
            <button type="submit" id="btn-submit-create" class="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-900 hover:bg-blue-800 text-white font-medium transition-colors shadow-xs">
              ${Components.icon('check', 'w-4 h-4')}
              <span>Create Session</span>
            </button>
          </div>
        </form>
      </div>
    `;

    Components.openModal(modalContent);

    const cancelBtn = document.getElementById('btn-cancel-create');
    if (cancelBtn) cancelBtn.addEventListener('click', () => Components.closeModal());

    const form = document.getElementById('form-create-academic-year');
    if (form) {
      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const submitBtn = document.getElementById('btn-submit-create');
        const errorBox = document.getElementById('create-error-msg');
        if (errorBox) errorBox.classList.add('hidden');

        const formData = new FormData(form);
        const name = String(formData.get('name') || '').trim();
        const startDate = String(formData.get('startDate') || '');
        const endDate = String(formData.get('endDate') || '');
        const status = String(formData.get('status') || 'PLANNED');
        const isCurrent = perms.canSetCurrent && formData.get('isCurrent') === 'on';

        if (!name) {
          if (errorBox) {
            errorBox.textContent = 'Please enter an academic year name.';
            errorBox.classList.remove('hidden');
          }
          return;
        }

        if (startDate && endDate && startDate >= endDate) {
          if (errorBox) {
            errorBox.textContent = 'End Date must be strictly after Start Date.';
            errorBox.classList.remove('hidden');
          }
          return;
        }

        const records = Data.getAcademicYearRecords();
        const overlap = records.find(r => r.startDate && r.endDate && (startDate <= r.endDate && endDate >= r.startDate));
        if (overlap) {
          if (errorBox) {
            errorBox.textContent = `Date range overlaps with existing session '${overlap.name}' (${overlap.startDate} to ${overlap.endDate}).`;
            errorBox.classList.remove('hidden');
          }
          return;
        }

        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.innerHTML = `${Components.icon('refresh-cw', 'w-4 h-4 animate-spin')} Creating...`;
        }

        try {
          await Data.addAcademicYear({ name, startDate, endDate, status, isCurrent });
          Components.closeModal();
          Components.showToast(`Academic Year '${name}' created successfully.`, 'success');
          this.renderContent();
        } catch (err) {
          console.error('Failed to create academic year:', err);
          const detail = extractAcademicYearError(err, 'Failed to save academic year.');

          if (errorBox) {
            errorBox.textContent = detail;
            errorBox.classList.remove('hidden');
          }
          if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.innerHTML = `${Components.icon('check', 'w-4 h-4')} <span>Create Session</span>`;
          }
        }
      });
    }
  },

  openEditModal(year) {
    const perms = this._getPermissions();
    if (!perms.canEdit) {
      Components.showToast('Permission denied: You do not have permission to edit academic years.', 'error', 4000);
      return;
    }
    if (year.status === 'COMPLETED') {
      Components.showToast('Closed (COMPLETED) academic years are archived and cannot be edited.', 'warning', 4500);
      return;
    }

    const modalContent = `
      <div class="space-y-4">
        <div class="border-b border-slate-100 pb-3 flex items-center justify-between">
          <div class="flex items-center gap-2.5">
            <div class="w-8 h-8 rounded-lg bg-blue-900 text-amber-400 flex items-center justify-center">
              ${Components.icon('edit', 'w-4 h-4')}
            </div>
            <div>
              <h3 class="text-base font-bold text-slate-900">Edit Academic Year</h3>
              <p class="text-xs text-slate-500 font-mono">${escapeHtml(year.name)}</p>
            </div>
          </div>
        </div>

        <form id="form-edit-academic-year" class="space-y-4 text-xs text-slate-700">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Academic Year Name <span class="text-rose-500">*</span></label>
            <input type="text" name="name" required value="${escapeHtml(year.name || '')}" class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 font-mono text-sm" />
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label class="block font-semibold text-slate-700 mb-1">Start Date <span class="text-rose-500">*</span></label>
              <input type="date" name="startDate" required value="${escapeHtml(year.startDate || '')}" class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 text-xs" />
            </div>
            <div>
              <label class="block font-semibold text-slate-700 mb-1">End Date <span class="text-rose-500">*</span></label>
              <input type="date" name="endDate" required value="${escapeHtml(year.endDate || '')}" class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 text-xs" />
            </div>
          </div>

          <div>
            <label class="block font-semibold text-slate-700 mb-1">Status</label>
            <select name="status" class="w-full px-3 py-2 rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-blue-900/20 focus:border-blue-900 text-xs bg-white">
              <option value="PLANNED" ${year.status === 'PLANNED' ? 'selected' : ''}>Planned (Upcoming session)</option>
              <option value="ACTIVE" ${year.status === 'ACTIVE' ? 'selected' : ''}>Active (Operating session)</option>
            </select>
          </div>

          <div id="edit-error-msg" class="hidden p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs"></div>

          <div class="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
            <button type="button" id="btn-cancel-edit" class="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 font-medium transition-colors">
              Cancel
            </button>
            <button type="submit" id="btn-submit-edit" class="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-900 hover:bg-blue-800 text-white font-medium transition-colors shadow-xs">
              ${Components.icon('check', 'w-4 h-4')}
              <span>Save Changes</span>
            </button>
          </div>
        </form>
      </div>
    `;

    Components.openModal(modalContent);

    const cancelBtn = document.getElementById('btn-cancel-edit');
    if (cancelBtn) cancelBtn.addEventListener('click', () => Components.closeModal());

    const form = document.getElementById('form-edit-academic-year');
    if (form) {
      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const submitBtn = document.getElementById('btn-submit-edit');
        const errorBox = document.getElementById('edit-error-msg');
        if (errorBox) errorBox.classList.add('hidden');

        const formData = new FormData(form);
        const name = String(formData.get('name') || '').trim();
        const startDate = String(formData.get('startDate') || '');
        const endDate = String(formData.get('endDate') || '');
        const status = String(formData.get('status') || year.status || 'PLANNED');

        if (startDate && endDate && startDate >= endDate) {
          if (errorBox) {
            errorBox.textContent = 'End Date must be strictly after Start Date.';
            errorBox.classList.remove('hidden');
          }
          return;
        }

        const records = Data.getAcademicYearRecords();
        const overlap = records.find(r => r.id !== year.id && r.startDate && r.endDate && (startDate <= r.endDate && endDate >= r.startDate));
        if (overlap) {
          if (errorBox) {
            errorBox.textContent = `Date range overlaps with existing session '${overlap.name}' (${overlap.startDate} to ${overlap.endDate}).`;
            errorBox.classList.remove('hidden');
          }
          return;
        }

        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.innerHTML = `${Components.icon('refresh-cw', 'w-4 h-4 animate-spin')} Saving...`;
        }

        try {
          await Data.updateAcademicYear(year.id, { name, startDate, endDate, status });
          Components.closeModal();
          Components.showToast(`Academic Year '${name}' updated successfully.`, 'success');
          this.renderContent();
        } catch (err) {
          console.error('Failed to update academic year:', err);
          const detail = extractAcademicYearError(err, 'Failed to update academic year.');

          if (errorBox) {
            errorBox.textContent = detail;
            errorBox.classList.remove('hidden');
          }
          if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.innerHTML = `${Components.icon('check', 'w-4 h-4')} <span>Save Changes</span>`;
          }
        }
      });
    }
  },

  confirmSetCurrent(id, name) {
    const perms = this._getPermissions();
    if (!perms.canSetCurrent) {
      Components.showToast('Permission denied: You do not have permission to change the current academic year.', 'error', 4000);
      return;
    }

    const content = `
      <div class="space-y-4">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-full bg-blue-100 text-blue-900 flex items-center justify-center shrink-0">
            ${Components.icon('check-circle', 'w-6 h-6')}
          </div>
          <div>
            <h3 class="text-base font-bold text-slate-900">Switch Current Academic Year</h3>
            <p class="text-xs text-slate-500">Atomic system-wide operational session transition</p>
          </div>
        </div>
        <p class="text-xs text-slate-600 leading-relaxed">
          Are you sure you want to designate <strong class="text-slate-900 font-mono">${escapeHtml(name)}</strong> as the current active academic year?
          This will automatically set its status to <strong>ACTIVE</strong> and demote any currently active session.
        </p>
        <div class="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
          <button type="button" id="btn-cancel-dialog" class="px-3.5 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 text-xs font-semibold">
            Cancel
          </button>
          <button type="button" id="btn-confirm-set-current" class="px-3.5 py-2 rounded-lg bg-blue-900 hover:bg-blue-800 text-white text-xs font-bold transition-colors">
            Confirm & Activate
          </button>
        </div>
      </div>
    `;

    Components.openModal(content);
    document.getElementById('btn-cancel-dialog')?.addEventListener('click', () => Components.closeModal());
    document.getElementById('btn-confirm-set-current')?.addEventListener('click', async () => {
      try {
        await Data.setCurrentAcademicYear(id);
        Components.closeModal();
        Components.showToast(`Academic Year '${name}' is now the current active session.`, 'success');
        this.renderContent();
      } catch (err) {
        Components.showToast(extractAcademicYearError(err, 'Failed to switch current academic year.'), 'error', 4500);
      }
    });
  },

  confirmClose(id, name) {
    const perms = this._getPermissions();
    if (!perms.canClose) {
      Components.showToast('Permission denied: You do not have permission to close academic years.', 'error', 4000);
      return;
    }

    const records = Data.getAcademicYearRecords();
    const target = records.find(r => r.id === id);
    const isCurrent = target ? Boolean(target.isCurrent) : false;
    const otherYears = records.filter(r => r.id !== id && r.status !== 'COMPLETED');

    const content = `
      <div class="space-y-4">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-full bg-amber-100 text-amber-800 flex items-center justify-center shrink-0">
            ${Components.icon('check-square', 'w-6 h-6')}
          </div>
          <div>
            <h3 class="text-base font-bold text-slate-900">Close Academic Year</h3>
            <p class="text-xs text-slate-500">Institutional session closure</p>
          </div>
        </div>
        <p class="text-xs text-slate-600 leading-relaxed">
          Are you sure you want to close <strong class="text-slate-900 font-mono">${escapeHtml(name)}</strong>?
          This will set its status to <strong>COMPLETED</strong> and archive its active operating designation.
          All historical examinations, attendance, and financial records will remain completely preserved.
        </p>

        ${isCurrent ? `
          <div class="p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs space-y-2">
            <p class="font-bold text-amber-900">Designate Replacement Active Academic Year</p>
            <p class="text-amber-800">To maintain continuous school operations, a replacement open session is required before closing the current operating year.</p>
            ${otherYears.length > 0 ? `
              <select id="select-replacement-year" class="w-full px-3 py-2 bg-white border border-amber-300 rounded-md text-xs font-mono font-medium focus:outline-none focus:ring-2 focus:ring-amber-500">
                <option value="">-- Designate Replacement Session --</option>
                ${otherYears.map(y => `<option value="${escapeHtml(y.id)}">${escapeHtml(y.name)} (${escapeHtml(y.status)})</option>`).join('')}
              </select>
            ` : `
              <p class="text-amber-700 italic">No alternative open sessions registered. Create a planned academic year first.</p>
            `}
          </div>
        ` : ''}

        <div class="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
          <button type="button" id="btn-cancel-dialog" class="px-3.5 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 text-xs font-semibold">
            Cancel
          </button>
          <button type="button" id="btn-confirm-close" class="px-3.5 py-2 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold transition-colors">
            Close Session
          </button>
        </div>
      </div>
    `;

    Components.openModal(content);
    document.getElementById('btn-cancel-dialog')?.addEventListener('click', () => Components.closeModal());
    document.getElementById('btn-confirm-close')?.addEventListener('click', async () => {
      const payload = {};
      if (isCurrent) {
        const repSelect = document.getElementById('select-replacement-year');
        const replacementId = repSelect ? repSelect.value : '';

        if (replacementId) {
          payload.replacement_year_id = replacementId;
        } else {
          Components.showToast('Please select a replacement academic year before closing the current session.', 'warning', 4500);
          return;
        }
      }

      try {
        await Data.closeAcademicYear(id, payload);
        Components.closeModal();
        Components.showToast(`Academic Year '${name}' closed and archived.`, 'success');
        this.renderContent();
      } catch (err) {
        Components.showToast(extractAcademicYearError(err, 'Failed to close academic year.'), 'error', 4500);
      }
    });
  },

  confirmDelete(id, name, isCurrent, classesCount, examsCount) {
    const perms = this._getPermissions();
    if (!perms.canDelete) {
      Components.showToast('Permission denied: You do not have permission to delete academic years.', 'error', 4000);
      return;
    }

    if (isCurrent) {
      Components.showToast(
        `Cannot delete Academic Year '${name}' because it is designated as the current active academic year.`,
        'warning',
        5000
      );
      return;
    }

    if (classesCount > 0 || examsCount > 0) {
      Components.showToast(
        `Cannot delete Academic Year '${name}' because it has ${classesCount} associated class(es) and ${examsCount} exam(s). Please close or reassign records first.`,
        'warning',
        5000
      );
      return;
    }

    const content = `
      <div class="space-y-4">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-full bg-rose-100 text-rose-700 flex items-center justify-center shrink-0">
            ${Components.icon('trash-2', 'w-6 h-6')}
          </div>
          <div>
            <h3 class="text-base font-bold text-slate-900">Delete Academic Year</h3>
            <p class="text-xs text-slate-500 font-mono">${escapeHtml(name)}</p>
          </div>
        </div>
        <p class="text-xs text-slate-600 leading-relaxed">
          Are you sure you want to permanently delete Academic Year <strong class="text-slate-900 font-mono">${escapeHtml(name)}</strong>?
          This action cannot be undone.
        </p>
        <div class="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
          <button type="button" id="btn-cancel-dialog" class="px-3.5 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 text-xs font-semibold">
            Cancel
          </button>
          <button type="button" id="btn-confirm-delete" class="px-3.5 py-2 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold transition-colors">
            Delete Record
          </button>
        </div>
      </div>
    `;

    Components.openModal(content);
    document.getElementById('btn-cancel-dialog')?.addEventListener('click', () => Components.closeModal());
    document.getElementById('btn-confirm-delete')?.addEventListener('click', async () => {
      try {
        await Data.deleteAcademicYear(id);
        Components.closeModal();
        Components.showToast(`Academic Year '${name}' deleted successfully.`, 'success');
        this.renderContent();
      } catch (err) {
        Components.showToast(extractAcademicYearError(err, 'Failed to delete academic year.'), 'error', 4500);
      }
    });
  },

  formatDate(dateStr) {
    if (!dateStr) return '';
    try {
      const parts = String(dateStr).split('-');
      if (parts.length === 3) {
        const year = parts[0];
        const monthNum = parseInt(parts[1], 10) - 1;
        const day = parseInt(parts[2], 10);
        const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
        return `${months[monthNum] || parts[1]} ${day}, ${year}`;
      }
      return dateStr;
    } catch {
      return dateStr;
    }
  }
};
