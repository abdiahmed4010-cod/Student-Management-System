/**
 * AL-IMAAMA - User Management Module (ADMIN-ONLY)
 * Governs system user accounts, login credentials, RBAC assignment, and account activation.
 */

import { Data } from './data.js';
import { Auth } from './auth.js';
import { Permissions } from './permissions.js';
import { Components, escapeHtml, trustedHtml } from './components.js';

export const UsersView = {
  render(container) {
    const currentUser = Auth.getCurrentUser();
    if (!Permissions.isAdmin(currentUser)) {
      container.innerHTML = `
        <div class="p-8 max-w-lg mx-auto text-center space-y-3">
          <div class="w-12 h-12 rounded-xl bg-rose-50 text-rose-600 flex items-center justify-center mx-auto">
            ${Components.icon('alert-circle', 'w-6 h-6')}
          </div>
          <h2 class="text-base font-bold text-slate-900">Access Restricted</h2>
          <p class="text-xs text-slate-500">System user administration is restricted to administrators.</p>
        </div>
      `;
      return;
    }

    const users = Data.getUsers();
    const teachers = Data.getTeachers();

    container.innerHTML = `
      <div class="space-y-6">
        <!-- Module Header -->
        <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 class="text-2xl font-bold tracking-tight text-slate-900">System User & Credential Administration</h1>
            <p class="text-sm text-slate-500 mt-1">Manage system accounts, access levels, authentication statuses, and security credentials.</p>
          </div>
          <button id="add-user-btn" class="flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition-colors self-start sm:self-auto">
            ${Components.icon('plus', 'w-4 h-4')} Create User Account
          </button>
        </div>

        <!-- Users Table -->
        <div class="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          <div class="overflow-x-auto custom-scrollbar">
            <table class="w-full text-left text-xs text-slate-600">
              <thead class="bg-slate-50/80 text-slate-700 font-semibold border-b border-slate-200">
                <tr>
                  <th class="py-3.5 px-4">User ID</th>
                  <th class="py-3.5 px-4">Account Name</th>
                  <th class="py-3.5 px-4">Email Address</th>
                  <th class="py-3.5 px-4">Role</th>
                  <th class="py-3.5 px-4">Account Status</th>
                  <th class="py-3.5 px-4">Created Date</th>
                  <th class="py-3.5 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                ${users.map(u => {
                  const isCurrent = currentUser && currentUser.id === u.id;
                  const teacher = u.teacherId ? teachers.find(t => t.id === u.teacherId) : null;

                  return `
                    <tr class="hover:bg-slate-50/80 transition-colors">
                      <td class="py-3 px-4 font-mono font-medium text-blue-600">${escapeHtml(u.id)}</td>
                      <td class="py-3 px-4 font-semibold text-slate-900">
                        ${escapeHtml(u.fullName)} ${isCurrent ? '<span class="ml-1 text-[10px] text-blue-600 font-medium">(You)</span>' : ''}
                        ${teacher ? `<span class="block text-[11px] text-slate-400 font-normal">Linked: ${escapeHtml(teacher.teacherCode ? `${teacher.teacherCode} · ` : '')}${escapeHtml(teacher.fullName)}</span>` : ''}
                      </td>
                      <td class="py-3 px-4 font-mono text-slate-600">${escapeHtml(u.email)}</td>
                      <td class="py-3 px-4">
                        <span class="inline-block px-2.5 py-0.5 rounded text-[11px] font-semibold ${
                          u.role === 'ADMIN' ? 'bg-blue-50 text-blue-800 border border-blue-200' : 'bg-slate-100 text-slate-700 border border-slate-200'
                        }">
                          ${escapeHtml(u.role)}
                        </span>
                      </td>
                      <td class="py-3 px-4">
                        <span class="inline-block px-2 py-0.5 rounded text-[11px] font-medium ${
                          u.status === 'Active' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                        }">
                          ${escapeHtml(u.status)}
                        </span>
                      </td>
                      <td class="py-3 px-4 tabular-nums text-slate-400">${escapeHtml(u.createdAt || '2025-08-01')}</td>
                      <td class="py-3 px-4 text-right whitespace-nowrap">
                        <div class="inline-flex items-center gap-1">
                          <button class="edit-user-btn p-1.5 text-slate-400 hover:text-amber-600 hover:bg-slate-50 rounded-md" data-id="${escapeHtml(u.id)}" title="Edit User">
                            ${Components.icon('edit', 'w-4 h-4')}
                          </button>
                          <button class="reset-pass-btn p-1.5 text-slate-400 hover:text-blue-600 hover:bg-slate-50 rounded-md" data-id="${escapeHtml(u.id)}" title="Reset Password">
                            ${Components.icon('lock', 'w-4 h-4')}
                          </button>
                          ${!isCurrent ? `
                            <button class="toggle-status-btn p-1.5 ${u.status === 'Active' ? 'text-slate-400 hover:text-rose-600' : 'text-slate-400 hover:text-emerald-600'} hover:bg-slate-50 rounded-md" data-id="${escapeHtml(u.id)}" title="${u.status === 'Active' ? 'Deactivate' : 'Activate'}">
                              ${Components.icon('shield-check', 'w-4 h-4')}
                            </button>
                          ` : ''}
                        </div>
                      </td>
                    </tr>
                  `;
                }).join('')}
              </tbody>
            </table>
          </div>
          <div class="px-4 py-3 bg-slate-50 border-t border-slate-200 text-xs text-slate-500 flex items-center justify-between">
            <span>Authentication accounts provide login access. Distinct from teacher profiles.</span>
            <span>Total Users: <strong>${users.length}</strong></span>
          </div>
        </div>
      </div>
    `;

    this.bindEvents(container);
  },

  bindEvents(container) {
    const addBtn = container.querySelector('#add-user-btn');
    if (addBtn) addBtn.addEventListener('click', () => this.openUserModal(null, container));

    container.querySelectorAll('.edit-user-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const users = Data.getUsers();
        const user = users.find(u => u.id === btn.dataset.id);
        if (user) this.openUserModal(user, container);
      });
    });

    container.querySelectorAll('.reset-pass-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const users = Data.getUsers();
        const user = users.find(u => u.id === btn.dataset.id);
        if (!user) return;

        const resetContent = `
          <form id="reset-password-form" class="space-y-4 text-xs">
            <p class="text-slate-600">
              Set a new temporary password for <strong>${escapeHtml(user.email)}</strong>.
              Default or demo passwords are not permitted.
            </p>
            <div>
              <label class="block font-semibold text-slate-700 mb-1">New Password <span class="text-rose-500">*</span></label>
              <input
                type="password"
                name="newPassword"
                required
                minlength="8"
                autocomplete="new-password"
                placeholder="Enter a strong password (min. 8 chars)"
                class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 focus:outline-none"
              />
            </div>
            <div>
              <label class="block font-semibold text-slate-700 mb-1">Confirm New Password <span class="text-rose-500">*</span></label>
              <input
                type="password"
                name="confirmPassword"
                required
                minlength="8"
                autocomplete="new-password"
                placeholder="Re-enter the new password"
                class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 focus:outline-none"
              />
            </div>
            <div id="reset-pass-error" class="hidden text-xs p-2.5 rounded-lg bg-rose-50 text-rose-800 border border-rose-200 font-medium"></div>
            <div class="flex items-center justify-end gap-3 pt-3 border-t border-slate-100">
              <button type="button" id="cancel-reset-pass-btn" class="px-4 py-2 text-xs font-medium text-slate-600 bg-white border border-slate-200 rounded-lg hover:bg-slate-50">Cancel</button>
              <button type="submit" class="px-4 py-2 text-xs font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm">Reset Password</button>
            </div>
          </form>
        `;

        Components.openModal(resetContent, `Reset Password: ${user.fullName}`, { maxWidth: 'max-w-md' });
        const cancelBtn = document.getElementById('cancel-reset-pass-btn');
        if (cancelBtn) cancelBtn.addEventListener('click', () => Components.closeModal());

        const resetForm = document.getElementById('reset-password-form');
        if (resetForm) {
          resetForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const fd = new FormData(resetForm);
            const newPassword = String(fd.get('newPassword') || '');
            const confirmPassword = String(fd.get('confirmPassword') || '');
            const errBox = document.getElementById('reset-pass-error');

            if (newPassword.length < 8) {
              if (errBox) {
                errBox.textContent = 'New password must be at least 8 characters long.';
                errBox.classList.remove('hidden');
              }
              return;
            }
            if (newPassword !== confirmPassword) {
              if (errBox) {
                errBox.textContent = 'New password and confirmation do not match.';
                errBox.classList.remove('hidden');
              }
              return;
            }

            try {
              await Data.resetUserPassword(user.id, newPassword);
              Components.closeModal();
              Components.showToast(`Password updated successfully for ${user.email}.`, 'success', 5000);
              this.render(container);
            } catch (err) {
              const msg = Data._extractApiError ? Data._extractApiError(err, 'Failed to reset password.') : (err.message || 'Failed to reset password.');
              if (errBox) {
                errBox.textContent = msg;
                errBox.classList.remove('hidden');
              } else {
                Components.showToast(msg, 'error', 5000);
              }
            }
          });
        }
      });
    });

    container.querySelectorAll('.toggle-status-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        const users = Data.getUsers();
        const user = users.find(u => u.id === btn.dataset.id);
        if (!user) return;

        const nextStatus = user.status === 'Active' ? 'Deactivated' : 'Active';
        btn.disabled = true;
        try {
          await Data.updateUser(user.id, { status: nextStatus });
          Components.showToast(`User ${user.fullName} is now ${nextStatus}.`, 'info');
          this.render(container);
        } catch (err) {
          btn.disabled = false;
          Components.showToast(Data._extractApiError ? Data._extractApiError(err, 'Failed to update user status.') : (err.message || 'Failed to update user status.'), 'error', 5000);
        }
      });
    });
  },

  openUserModal(existing = null, parentContainer) {
    const isEdit = !!existing;
    const teachers = Data.getTeachers();
    const users = Data.getUsers();
    const linkedByTeacherId = new Map();
    users.forEach(u => {
      if (u.teacherId && (!isEdit || u.id !== existing.id)) {
        linkedByTeacherId.set(String(u.teacherId), u);
      }
    });

    const content = `
      <form id="user-form" class="space-y-4 text-xs">
        <div>
          <label class="block font-semibold text-slate-700 mb-1">Full Name <span class="text-rose-500">*</span></label>
          <input 
            type="text" 
            name="fullName" 
            required 
            placeholder="e.g. Marian Hassan" 
            value="${isEdit ? escapeHtml(existing.fullName || '') : ''}"
            class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 focus:outline-none"
          />
        </div>

        <div>
          <label class="block font-semibold text-slate-700 mb-1">Email Address (Login ID) <span class="text-rose-500">*</span></label>
          <input 
            type="email" 
            name="email" 
            required 
            placeholder="e.g. staff@alimaama.edu" 
            value="${isEdit ? escapeHtml(existing.email || '') : ''}"
            class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 focus:outline-none font-mono"
          />
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">System Role <span class="text-rose-500">*</span></label>
            <select name="role" id="user-role-select" required class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-semibold">
              <option value="ADMIN" ${isEdit && existing.role === 'ADMIN' ? 'selected' : ''}>ADMIN (Full Access)</option>
              <option value="TEACHER" ${isEdit && existing.role === 'TEACHER' ? 'selected' : ''}>TEACHER (Pedagogical Only)</option>
            </select>
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Account Status</label>
            <select name="status" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium">
              <option value="Active" ${!isEdit || existing.status === 'Active' ? 'selected' : ''}>Active</option>
              <option value="Deactivated" ${isEdit && existing.status === 'Deactivated' ? 'selected' : ''}>Deactivated</option>
            </select>
          </div>
        </div>

        <div id="linked-teacher-group" class="${isEdit && existing.role === 'TEACHER' ? '' : 'hidden'}">
          <label class="block font-semibold text-slate-700 mb-1">Link to Teacher Profile</label>
          <select name="teacherId" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium">
            <option value="">-- No Linked Teacher Record --</option>
            ${teachers.map(t => {
              const linkedUser = linkedByTeacherId.get(String(t.id));
              const isSelected = isEdit && String(existing.teacherId) === String(t.id);
              return `
                <option value="${escapeHtml(t.id)}" ${isSelected ? 'selected' : ''} ${linkedUser && !isSelected ? 'disabled' : ''}>
                  ${t.teacherCode ? `${escapeHtml(t.teacherCode)} · ` : ''}${escapeHtml(t.fullName)} (${escapeHtml(t.phone)})${linkedUser ? ` — Already linked (${escapeHtml(linkedUser.email)})` : ''}
                </option>
              `;
            }).join('')}
          </select>
          <p class="mt-1 text-[11px] text-slate-400">Each teacher profile may be linked to at most one login account.</p>
        </div>

        ${!isEdit ? `
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Initial Password <span class="text-rose-500">*</span></label>
            <input 
              type="password" 
              name="password" 
              required 
              minlength="8"
              autocomplete="new-password"
              placeholder="Enter a strong initial password (min. 8 chars)"
              value="" 
              class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 focus:outline-none"
            />
          </div>
        ` : ''}

        <div class="flex items-center justify-end gap-3 pt-4 border-t border-slate-100">
          <button type="button" id="modal-cancel-usr" class="px-4 py-2 text-xs font-medium text-slate-600 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors">
            Cancel
          </button>
          <button type="submit" class="px-4 py-2 text-xs font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition-colors">
            ${isEdit ? 'Update Account' : 'Create User'}
          </button>
        </div>
      </form>
    `;

    Components.openModal(content, isEdit ? `Edit User: ${existing.fullName}` : 'Create New User Account', { maxWidth: 'max-w-md' });

    document.getElementById('modal-cancel-usr').addEventListener('click', () => Components.closeModal());

    const roleSelect = document.getElementById('user-role-select');
    const teacherGroup = document.getElementById('linked-teacher-group');
    if (roleSelect && teacherGroup) {
      roleSelect.addEventListener('change', (e) => {
        if (e.target.value === 'TEACHER') {
          teacherGroup.classList.remove('hidden');
        } else {
          teacherGroup.classList.add('hidden');
        }
      });
    }

    document.getElementById('user-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const form = e.target;
      const submitBtn = form.querySelector('button[type="submit"]');
      if (submitBtn?.disabled) return;
      const origText = submitBtn ? submitBtn.textContent : '';
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = isEdit ? 'Updating...' : 'Creating...';
      }

      const formData = new FormData(form);
      const payload = {
        fullName: formData.get('fullName'),
        email: formData.get('email'),
        role: formData.get('role'),
        status: formData.get('status'),
        teacherId: formData.get('teacherId')
      };
      if (!isEdit) {
        payload.password = formData.get('password');
      }

      try {
        if (isEdit) {
          await Data.updateUser(existing.id, payload);
          Components.showToast(`User account ${payload.email} updated.`, 'success');
        } else {
          const res = await Data.addUser(payload);
          if (!res.success) {
            Components.showToast(res.reason || 'Could not create user account.', 'error', 5000);
            if (submitBtn) {
              submitBtn.disabled = false;
              submitBtn.textContent = origText;
            }
            return;
          }
          Components.showToast(`User account ${payload.email} created successfully.`, 'success');
        }

        Components.closeModal();
        this.render(parentContainer);
      } catch (err) {
        Components.showToast(
          Data._extractApiError ? Data._extractApiError(err, 'Failed to save user account.') : (err.message || 'Failed to save user account.'),
          'error',
          5000
        );
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = origText;
        }
      }
    });
  }
};
