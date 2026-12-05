/**
 * AL-IMAAMA - Fees, Income & Expenses Management Module (ADMIN-ONLY)
 * Manages Student Fee Ledger (Class & School Fees, ZAAD/eDahab/Cash, Receipts),
 * Institutional Other Income & Expenses CRUD with Financial Overview KPIs,
 * and Unified Transaction History with Print, PDF, and Excel (.xlsx) export.
 */

import { Data } from './data.js';
import { Auth } from './auth.js';
import { Permissions } from './permissions.js';
import { Components, escapeHtml, trustedHtml } from './components.js';
import { I18n } from './i18n.js';
import { Synchronization } from './synchronization.js';

let activeMonth = new Date().toISOString().slice(0, 7); // 'YYYY-MM'
let feeSearch = '';
let feeClassFilter = '';
let activeTab = 'ledger'; // 'ledger' | 'fee-structure' | 'income-expenses' | 'history'

// Income & Expenses state
let ieSearch = '';
let ieTypeFilter = ''; // '' | 'income' | 'expense'
let ieCategoryFilter = '';
let ieMethodFilter = '';
let ieStartDate = '';
let ieEndDate = '';

// Transaction History state
let histSearch = '';
let histTypeFilter = ''; // '' | 'fee' | 'income' | 'expense'

const INCOME_CATEGORIES = ['Donations', 'Book Sales', 'Grants & Waqf', 'Transport & Uniforms', 'Event Revenue', 'Other Income'];
const EXPENSE_CATEGORIES = ['Salaries & Stipends', 'Utilities', 'Supplies & Stationery', 'Maintenance', 'Operations', 'Miscellaneous'];

export const PaymentsView = {
  render(container) {
    Data.setFeeLedgerMonth(activeMonth);
    const user = Auth.getCurrentUser();
    if (!Permissions.isAdmin(user) || !Permissions.hasPermission(user, 'payments', 'view')) {
      container.innerHTML = `
        <div class="p-8 max-w-lg mx-auto text-center space-y-3">
          <div class="w-12 h-12 rounded-xl bg-rose-50 text-rose-600 flex items-center justify-center mx-auto">
            ${Components.icon('alert-circle', 'w-6 h-6')}
          </div>
          <h2 class="text-base font-bold text-slate-900">Access Restricted</h2>
          <p class="text-xs text-slate-500">Financial modules, ledgers, and payment operations are restricted to authorized administrators.</p>
        </div>
      `;
      return;
    }

    const canAdd = Permissions.hasPermission(user, 'payments', 'add');
    const canEdit = Permissions.hasPermission(user, 'payments', 'edit');
    const canDelete = Permissions.hasPermission(user, 'payments', 'delete');
    const canPrint = Permissions.hasPermission(user, 'payments', 'print');
    const canExport = Permissions.hasPermission(user, 'payments', 'export');
    const canManageFees = Permissions.hasPermission(user, 'fees', 'add') || Permissions.hasPermission(user, 'fees', 'edit');
    const canAddIncome = Permissions.hasPermission(user, 'income', 'add');
    const canEditIncome = Permissions.hasPermission(user, 'income', 'edit');
    const canDeleteIncome = Permissions.hasPermission(user, 'income', 'delete');
    const canAddExpense = Permissions.hasPermission(user, 'expenses', 'add');
    const canEditExpense = Permissions.hasPermission(user, 'expenses', 'edit');
    const canDeleteExpense = Permissions.hasPermission(user, 'expenses', 'delete');

    const classes = Data.getClasses();
    const settings = Data.getSettings();
    const currency = settings.currencySymbol || '$';

    const ledger = Data.getStudentFeeLedger(activeMonth);

    container.innerHTML = `
      <div class="space-y-6">
        <!-- Module Header -->
        <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 no-print">
          <div>
            <h1 class="text-2xl font-bold tracking-tight text-slate-900">${I18n.t('payments.title', 'Fee Ledger, Income & Expenses')}</h1>
            <p class="text-sm text-slate-500 mt-1">${I18n.t('payments.sub', 'Manage student fee collections, other institutional income, operating expenses, and audited receipts.')}</p>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            ${activeTab === 'ledger' ? `
              ${canAdd ? `
                <button id="generate-monthly-obligations-btn" class="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-blue-700 bg-blue-50 border border-blue-200 hover:bg-blue-100 rounded-lg transition-colors">
                  ${Components.icon('file-plus', 'w-4 h-4')} Generate ${activeMonth} Obligations
                </button>
              ` : ''}
              ${canExport ? `
                <button id="export-fees-btn" class="flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors">
                  ${Components.icon('download', 'w-4 h-4')} Export Excel (.xlsx)
                </button>
              ` : ''}
              ${canAdd ? `
                <button id="record-payment-btn" class="flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition-colors">
                  ${Components.icon('plus', 'w-4 h-4')} ${I18n.t('payments.recordPayment', 'Record Payment')}
                </button>
              ` : ''}
            ` : ''}

            ${activeTab === 'fee-structure' && canManageFees ? `
                <button id="add-monthly-fee-structure-btn" class="flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition-colors">
                  ${Components.icon('plus', 'w-4 h-4')} Configure Monthly Fee
              </button>
            ` : ''}

            ${activeTab === 'income-expenses' ? `
              ${canPrint ? `
                <button id="ie-print-btn" class="flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors">
                  ${Components.icon('printer', 'w-4 h-4')} Print
                </button>
                <button id="ie-pdf-btn" class="flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors">
                  ${Components.icon('file-text', 'w-4 h-4')} Export PDF
                </button>
              ` : ''}
              ${canExport ? `
                <button id="ie-excel-btn" class="flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors">
                  ${Components.icon('download', 'w-4 h-4')} Export Excel
                </button>
              ` : ''}
              ${canAddIncome ? `
                <button id="add-income-btn" class="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-white bg-emerald-600 hover:bg-emerald-700 rounded-lg shadow-sm transition-colors">
                  ${Components.icon('plus', 'w-4 h-4')} ${I18n.t('payments.addIncome', 'Add Income')}
                </button>
              ` : ''}
              ${canAddExpense ? `
                <button id="add-expense-btn" class="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-white bg-rose-600 hover:bg-rose-700 rounded-lg shadow-sm transition-colors">
                  ${Components.icon('plus', 'w-4 h-4')} ${I18n.t('payments.addExpense', 'Add Expense')}
                </button>
              ` : ''}
            ` : ''}

            ${activeTab === 'history' && canExport ? `
              <button id="hist-excel-btn" class="flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors">
                ${Components.icon('download', 'w-4 h-4')} Export Excel (.xlsx)
              </button>
            ` : ''}
          </div>
        </div>

        <!-- Module Sub-Tabs -->
        <div class="bg-white p-1.5 rounded-xl border border-slate-200 shadow-xs flex flex-wrap gap-1 no-print">
          <button class="pay-tab-btn px-4 py-2 text-xs font-semibold rounded-lg transition-colors flex items-center gap-2 ${activeTab === 'ledger' ? 'bg-blue-600 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}" data-tab="ledger">
            ${Components.icon('wallet', 'w-3.5 h-3.5')} ${I18n.t('payments.tabLedger', 'Student Fee Ledger')}
          </button>
          ${canManageFees ? `
            <button class="pay-tab-btn px-4 py-2 text-xs font-semibold rounded-lg transition-colors flex items-center gap-2 ${activeTab === 'fee-structure' ? 'bg-blue-600 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}" data-tab="fee-structure">
              ${Components.icon('layers', 'w-3.5 h-3.5')} Fee Structure
            </button>
          ` : ''}
          <button class="pay-tab-btn px-4 py-2 text-xs font-semibold rounded-lg transition-colors flex items-center gap-2 ${activeTab === 'income-expenses' ? 'bg-blue-600 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}" data-tab="income-expenses">
            ${Components.icon('dollar-sign', 'w-3.5 h-3.5')} ${I18n.t('payments.tabIncomeExpenses', 'Income & Expenses')}
          </button>
          <button class="pay-tab-btn px-4 py-2 text-xs font-semibold rounded-lg transition-colors flex items-center gap-2 ${activeTab === 'history' ? 'bg-blue-600 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}" data-tab="history">
            ${Components.icon('file-spreadsheet', 'w-3.5 h-3.5')} ${I18n.t('payments.tabHistory', 'Transaction History')}
          </button>
        </div>

        ${activeTab === 'ledger' ? this.renderFeeLedgerTab(ledger, classes, settings, currency, canAdd) : ''}
        ${activeTab === 'fee-structure' ? this.renderMonthlyFeeStructuresTab(classes, settings) : ''}
        ${activeTab === 'income-expenses' ? this.renderIncomeExpensesTab(settings, currency, {
          canEditIncome,
          canDeleteIncome,
          canEditExpense,
          canDeleteExpense,
        }) : ''}
        ${activeTab === 'history' ? this.renderHistoryTab(settings, currency) : ''}
      </div>
    `;

    this.bindEvents(container, ledger, settings, currency);
  },

  renderMonthlyFeeStructuresTab(classes, settings) {
    const plans = Data.getMonthlyFeeStructures();
    const month = new Date().toISOString().slice(0, 7);
    const monthStart = `${month}-01`;
    const currentPlans = plans.filter(plan => plan.isActive && plan.monthlyFee > 0 && plan.effectiveFrom <= monthStart &&
      (!plan.effectiveTo || plan.effectiveTo >= monthStart) &&
      classes.some(cls => cls.id === plan.classroomId && (!plan.academicYear || plan.academicYear === cls.academicYear)));
    const configuredClassIds = new Set(currentPlans.map(plan => plan.classroomId));
    const missingClasses = classes.filter(cls => !configuredClassIds.has(cls.id));
    const students = Data.getStudents().filter(student => !student.status || student.status === 'Active');
    const potential = students.reduce((sum, student) => {
      const plan = currentPlans.find(item => item.classroomId === student.classId);
      return sum + (plan ? plan.monthlyTotal : 0);
    }, 0);
    const money = settings.currencySymbol || '$';

    return `
      <section class="space-y-5" aria-labelledby="fee-structure-title">
        <div>
          <h2 id="fee-structure-title" class="text-xl font-bold text-slate-900">Monthly Fee Structure</h2>
          <p class="mt-1 text-xs text-slate-500">Configure class-specific monthly charges. Every change is stored as a dated version; generated student invoices keep their original amounts.</p>
        </div>

        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div class="rounded-xl border border-slate-200 bg-white p-4"><span class="block text-[10px] font-bold uppercase text-slate-400">Configured Classes</span><strong class="mt-1 block text-2xl text-slate-900">${configuredClassIds.size}</strong></div>
          <div class="rounded-xl border border-slate-200 bg-white p-4"><span class="block text-[10px] font-bold uppercase text-slate-400">Active Fee Structures</span><strong class="mt-1 block text-2xl text-blue-700">${currentPlans.length}</strong></div>
          <div class="rounded-xl border border-slate-200 bg-white p-4"><span class="block text-[10px] font-bold uppercase text-slate-400">Classes Without Fee Structure</span><strong class="mt-1 block text-2xl ${missingClasses.length ? 'text-amber-700' : 'text-emerald-700'}">${missingClasses.length}</strong></div>
          <div class="rounded-xl border border-slate-200 bg-white p-4"><span class="block text-[10px] font-bold uppercase text-slate-400">Monthly Revenue Potential · ${escapeHtml(month)}</span><strong class="mt-1 block text-2xl text-emerald-700">${escapeHtml(money)}${potential.toFixed(2)}</strong><span class="text-[10px] text-slate-500">Configured fee × active students in each class</span></div>
        </div>

        ${missingClasses.length ? `<div class="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900"><strong>Fee setup needed:</strong> ${missingClasses.map(cls => escapeHtml(cls.name)).join(', ')}. These classes will not receive monthly invoices until configured.</div>` : ''}

        <div class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3 text-xs">
            <strong class="text-slate-900">Fee Structure History</strong>
            <span class="text-slate-500">${plans.length} saved version${plans.length === 1 ? '' : 's'} · currency USD · monthly only</span>
          </div>
          ${plans.length ? `
            <div class="overflow-x-auto custom-scrollbar">
              <table class="w-full min-w-[1050px] text-left text-xs text-slate-700">
                <thead class="bg-slate-50 font-semibold text-slate-600"><tr>
                  <th class="px-3 py-3">#</th><th class="px-3 py-3">Class</th><th class="px-3 py-3">Academic Year</th>
                  <th class="px-3 py-3 text-right">Monthly Fee (USD)</th>
                  <th class="px-3 py-3">Effective From</th><th class="px-3 py-3">Status</th><th class="px-3 py-3">Actions</th>
                </tr></thead>
                <tbody class="divide-y divide-slate-100">${plans.map((plan, index) => `
                  <tr class="hover:bg-slate-50">
                    <td class="px-3 py-3 tabular-nums">${index + 1}</td><td class="px-3 py-3 font-semibold">${escapeHtml(plan.className || classes.find(cls => cls.id === plan.classroomId)?.name || 'Class')}</td>
                    <td class="px-3 py-3">${escapeHtml(plan.academicYear)}</td><td class="px-3 py-3 text-right font-bold tabular-nums">${escapeHtml(money)}${plan.monthlyFee.toFixed(2)}</td>
                    <td class="px-3 py-3">${escapeHtml(plan.effectiveFrom.slice(0, 7))}</td>
                    <td class="px-3 py-3"><span class="rounded-full px-2 py-1 text-[10px] font-semibold ${plan.isActive ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}">${plan.isActive ? 'Active' : 'Inactive'}</span></td>
                    <td class="px-3 py-3 whitespace-nowrap"><div class="flex items-center gap-2">
                      <button class="fee-plan-view-btn text-blue-700 hover:underline" data-id="${escapeHtml(plan.id)}">View</button>
                      ${plan.isActive ? `<button class="fee-plan-edit-btn text-amber-700 hover:underline" data-id="${escapeHtml(plan.id)}">Edit</button><button class="fee-plan-toggle-btn text-rose-700 hover:underline" data-id="${escapeHtml(plan.id)}" data-active="false">Deactivate</button>` : `<button class="fee-plan-toggle-btn text-emerald-700 hover:underline" data-id="${escapeHtml(plan.id)}" data-active="true">Activate</button>`}
                      <button class="fee-plan-history-btn text-slate-600 hover:underline" data-class="${escapeHtml(plan.classroomId)}">History</button>
                    </div></td>
                  </tr>`).join('')}</tbody>
              </table>
            </div>
          ` : `<div class="p-10 text-center"><div class="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-blue-50 text-blue-700">${Components.icon('layers', 'w-6 h-6')}</div><h3 class="font-semibold text-slate-900">No monthly fee structures configured</h3><p class="mt-1 text-xs text-slate-500">Create a class fee structure to show monthly obligations and revenue potential.</p></div>`}
        </div>
      </section>
    `;
  },

  openMonthlyFeeStructureModal(existingPlan = null, container) {
    const classes = Data.getClasses();
    const plans = Data.getMonthlyFeeStructures();
    const selectedClass = existingPlan
      ? classes.find(item => item.id === existingPlan.classroomId)
      : classes[0];
    const latest = selectedClass && plans.filter(plan => plan.classroomId === selectedClass.id)
      .sort((a, b) => b.effectiveFrom.localeCompare(a.effectiveFrom))[0];
    const nextMonth = (month) => {
      const [year, monthNumber] = month.split('-').map(Number);
      const next = new Date(year, monthNumber, 1);
      return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}`;
    };
    const startMonth = latest ? nextMonth(latest.effectiveFrom.slice(0, 7)) : new Date().toISOString().slice(0, 7);
    const formPlan = existingPlan
      ? { ...existingPlan, academicYear: selectedClass?.academicYear || existingPlan.academicYear, effectiveFrom: `${startMonth}-01` }
      : {
          classroomId: selectedClass ? selectedClass.id : '',
          academicYear: selectedClass ? selectedClass.academicYear : '',
          effectiveFrom: `${startMonth}-01`,
          monthlyFee: '', currency: 'USD',
        };
    const content = `
      <form id="monthly-fee-structure-form" class="space-y-4 text-xs">
        <div id="fee-structure-form-error" class="hidden rounded-lg border border-rose-200 bg-rose-50 p-3 text-rose-800" role="alert"></div>
        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label class="block font-semibold text-slate-700">Class
            <select name="classroomId" required ${existingPlan ? 'disabled' : ''} class="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-normal">
              ${classes.map(cls => `<option value="${escapeHtml(cls.id)}" ${formPlan.classroomId === cls.id ? 'selected' : ''}>${escapeHtml(cls.name)}</option>`).join('')}
            </select>
          </label>
          <label class="block font-semibold text-slate-700">Academic Year
            <select name="academicYear" required class="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-normal">
              ${Data.getAcademicYears().map(yr => `<option value="${escapeHtml(yr)}" ${(formPlan.academicYear || Data.getActiveAcademicYear()) === yr ? 'selected' : ''}>${escapeHtml(yr)}</option>`).join('')}
            </select>
          </label>
          <label class="block font-semibold text-slate-700">Effective From
            <input type="month" name="effectiveMonth" required min="${escapeHtml(startMonth)}" value="${escapeHtml(formPlan.effectiveFrom.slice(0, 7))}" class="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-normal" />
          </label>
          <div class="block font-semibold text-slate-700">Status
            <input value="${existingPlan ? 'New active version on save' : 'Active on save'}" readonly class="mt-1 w-full rounded-lg border border-slate-200 bg-slate-100 px-3 py-2 font-normal" />
          </div>
        </div>
        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label class="block font-semibold text-slate-700">Monthly Fee (USD)
            <input name="monthlyFee" type="number" min="0.01" step="0.01" required value="${escapeHtml(formPlan.monthlyFee ?? '')}" class="fee-amount-input mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 font-mono" />
          </label>
          <div class="flex items-end text-xs text-slate-500">One complete monthly charge per student in this class.</div>
        </div>
        <div class="flex items-center justify-between rounded-xl border border-blue-200 bg-blue-50 p-4">
          <span class="font-semibold text-blue-900">Monthly Total Preview</span>
          <strong id="monthly-fee-total-preview" class="text-lg tabular-nums text-blue-900">$0.00</strong>
        </div>
        <p class="text-[11px] leading-relaxed text-slate-500">Saving creates a new effective-dated version and closes the previous active period. Existing student invoices and payments are not repriced.</p>
        <div class="flex justify-end gap-2 border-t border-slate-100 pt-3">
          <button type="button" id="monthly-fee-cancel" class="rounded-lg border border-slate-200 bg-white px-4 py-2 text-slate-600">Cancel</button>
          <button type="submit" class="rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white">Save Monthly Structure</button>
        </div>
      </form>`;
    Components.openModal(content, existingPlan ? 'Edit Fee Structure Version' : 'Configure Monthly Fee Structure', { maxWidth: 'max-w-xl' });
    document.getElementById('monthly-fee-cancel')?.addEventListener('click', () => Components.closeModal());
    const form = document.getElementById('monthly-fee-structure-form');
    const classInput = form.querySelector('[name="classroomId"]');
    classInput?.addEventListener('change', () => {
      const selected = classes.find(cls => cls.id === classInput.value);
      if (selected) form.querySelector('[name="academicYear"]').value = selected.academicYear || '';
      const latestForClass = plans.filter(plan => plan.classroomId === classInput.value)
        .sort((a, b) => b.effectiveFrom.localeCompare(a.effectiveFrom))[0];
      const minimumMonth = latestForClass ? nextMonth(latestForClass.effectiveFrom.slice(0, 7)) : new Date().toISOString().slice(0, 7);
      const monthInput = form.querySelector('[name="effectiveMonth"]');
      monthInput.min = minimumMonth;
      if (monthInput.value < minimumMonth) monthInput.value = minimumMonth;
    });
    const updateTotal = () => {
      const value = parseFloat(form.querySelector('[name="monthlyFee"]').value) || 0;
      document.getElementById('monthly-fee-total-preview').textContent = `$${value.toFixed(2)}`;
    };
    form.querySelectorAll('.fee-amount-input').forEach(input => input.addEventListener('input', updateTotal));
    updateTotal();
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const submit = form.querySelector('button[type="submit"]');
      const errorNode = document.getElementById('fee-structure-form-error');
      const data = new FormData(form);
      const payload = {
        classroomId: existingPlan ? existingPlan.classroomId : data.get('classroomId'),
        academicYear: String(data.get('academicYear') || '').trim(),
        effectiveFrom: `${data.get('effectiveMonth')}-01`,
        monthlyFee: data.get('monthlyFee'),
        currency: 'USD',
      };
      submit.disabled = true;
      submit.textContent = 'Saving…';
      try {
        await Data.saveMonthlyFeeStructure(payload, existingPlan ? existingPlan.id : null);
        Components.closeModal();
        Components.showToast('Monthly fee structure saved. Previous fee records are preserved.', 'success');
        await Synchronization.refreshResources(['fee-structures', 'fee-ledger', 'financial-summary']);
        this.render(container);
      } catch (error) {
        errorNode.textContent = error.message || 'The fee structure could not be saved.';
        errorNode.classList.remove('hidden');
        submit.disabled = false;
        submit.textContent = 'Save Monthly Structure';
      }
    });
  },

  openMonthlyFeeStructureDetails(plan, history = false) {
    const plans = history
      ? Data.getMonthlyFeeStructures().filter(item => item.classroomId === plan.classroomId)
      : [plan];
    const rows = plans.map(item => `
      <tr class="border-t border-slate-100"><td class="px-3 py-2">${escapeHtml(item.effectiveFrom.slice(0, 7))}${item.effectiveTo ? ` – ${escapeHtml(item.effectiveTo.slice(0, 7))}` : ' onward'}</td>
      <td class="px-3 py-2 text-right font-semibold">$${item.monthlyFee.toFixed(2)}</td></tr>`).join('');
    Components.openModal(`<div class="space-y-3"><p class="text-xs text-slate-500">${escapeHtml(plan.className || Data.getClasses().find(cls => cls.id === plan.classroomId)?.name || '')} · ${escapeHtml(plan.academicYear)} · USD per month</p><div class="overflow-x-auto"><table class="w-full min-w-[360px] text-xs"><thead><tr class="text-left text-slate-500"><th class="px-3 py-2">Effective Period</th><th class="px-3 py-2 text-right">Monthly Fee</th></tr></thead><tbody>${rows}</tbody></table></div></div>`, history ? 'Fee Structure History' : 'Fee Structure Details', { maxWidth: 'max-w-2xl' });
  },

  renderFeeLedgerTab(ledger, classes, settings, currency, canAdd) {
    const invoicedLedger = ledger.filter(item => item.invoiceId);
    const totalDue = invoicedLedger.reduce((sum, item) => sum + item.totalDue, 0);
    const totalCollected = invoicedLedger.reduce((sum, item) => sum + item.totalPaid, 0);
    const totalOutstanding = invoicedLedger.reduce((sum, item) => sum + item.outstandingBalance, 0);

    const paidCount = invoicedLedger.filter(item => item.status === 'Paid').length;
    const partialCount = invoicedLedger.filter(item => item.status === 'Partially Paid').length;
    const unpaidCount = invoicedLedger.filter(item => item.status === 'Unpaid').length;
    const unconfiguredCount = ledger.filter(item => item.status === 'Fee Structure Not Configured').length;

    let filteredLedger = ledger;
    if (feeSearch) {
      const q = feeSearch.toLowerCase();
      filteredLedger = filteredLedger.filter(item =>
        item.studentName.toLowerCase().includes(q) || (item.admissionNumber || '').toLowerCase().includes(q)
      );
    }
    if (feeClassFilter) {
      filteredLedger = filteredLedger.filter(item => item.classId === feeClassFilter);
    }

    const safeCurrency = escapeHtml(currency);
    return `
      <!-- Metric KPI Cards -->
      <div class="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <div class="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs">
          <span class="text-slate-400 block text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.totalDue', 'Total Obligation')}</span>
          <h3 class="text-lg font-bold text-slate-900 mt-1 tabular-nums">${safeCurrency}${totalDue.toFixed(2)}</h3>
          <span class="text-[10px] text-slate-500">Period: ${escapeHtml(activeMonth)}</span>
        </div>

        <div class="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs">
          <span class="text-slate-400 block text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.collected', 'Collected')}</span>
          <h3 class="text-lg font-bold text-emerald-600 mt-1 tabular-nums">${safeCurrency}${totalCollected.toFixed(2)}</h3>
          <span class="text-[10px] text-emerald-600 font-semibold">${totalDue > 0 ? Math.round((totalCollected / totalDue) * 100) : 0}% reconciled</span>
        </div>

        <div class="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs">
          <span class="text-slate-400 block text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.outstanding', 'Outstanding')}</span>
          <h3 class="text-lg font-bold text-rose-600 mt-1 tabular-nums">${safeCurrency}${totalOutstanding.toFixed(2)}</h3>
          <span class="text-[10px] text-rose-500 font-semibold">${totalDue > 0 ? Math.round((totalOutstanding / totalDue) * 100) : 0}% pending</span>
        </div>

        <div class="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs">
          <span class="text-slate-400 block text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.fullyPaid', 'Fully Paid')}</span>
          <h3 class="text-lg font-bold text-emerald-700 mt-1 tabular-nums">${paidCount}</h3>
          <span class="text-[10px] text-slate-500">Students clear</span>
        </div>

        <div class="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs">
          <span class="text-slate-400 block text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.partiallyPaid', 'Partially Paid')}</span>
          <h3 class="text-lg font-bold text-amber-600 mt-1 tabular-nums">${partialCount}</h3>
          <span class="text-[10px] text-slate-500">Partial balances</span>
        </div>

        <div class="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs">
          <span class="text-slate-400 block text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.unpaid', 'Unpaid')}</span>
          <h3 class="text-lg font-bold text-rose-700 mt-1 tabular-nums">${unpaidCount}</h3>
          <span class="text-[10px] text-slate-500">No payment logged</span>
        </div>
      </div>

      <!-- Filter & Month Toolbar -->
      <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs flex flex-col md:flex-row items-center justify-between gap-3">
        <div class="flex items-center gap-3 w-full md:w-auto">
          <div>
            <label class="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-1">${I18n.t('payments.billingMonth', 'Billing Month:')}</label>
            <input
              type="month"
              id="fee-month-input"
              value="${escapeHtml(activeMonth)}"
              class="py-1.5 px-3 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-semibold text-slate-800"
            />
          </div>

          <div>
            <label class="block text-[10px] font-bold text-slate-400 uppercase tracking-wider mb-1">Filter Class:</label>
            <select id="fee-class-filter" class="py-1.5 px-3 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium text-slate-800">
              <option value="">All Classes (${ledger.length})</option>
              ${classes.map(c => `
                <option value="${escapeHtml(c.id)}" ${feeClassFilter === c.id ? 'selected' : ''}>
                  ${escapeHtml(c.name)}
                </option>
              `).join('')}
            </select>
          </div>
        </div>

        <div class="relative w-full md:w-72">
          <span class="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
            ${Components.icon('search', 'w-3.5 h-3.5')}
          </span>
          <input
            type="text"
            id="fee-search-input"
            placeholder="Search student in ledger..."
            value="${escapeHtml(feeSearch)}"
            class="w-full pl-8 pr-3 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 text-slate-800"
          />
        </div>
      </div>

      <!-- Master Student Fee Ledger Table -->
      <div class="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        <div class="p-3 bg-slate-50/80 border-b border-slate-200 flex items-center justify-between text-xs text-slate-500">
          <span>Monthly obligations for ${escapeHtml(activeMonth)} · <strong>${unconfiguredCount}</strong> students have no applicable fee structure.</span>
          <span>Ledger Period: <strong>${escapeHtml(activeMonth)}</strong></span>
        </div>

        <div class="overflow-x-auto custom-scrollbar">
          <table class="w-full text-left text-xs text-slate-600">
            <thead class="bg-slate-50 text-slate-700 font-semibold border-b border-slate-200">
              <tr>
                <th class="py-3 px-4">${I18n.t('students.studentId', 'Student ID')}</th>
                <th class="py-3 px-4">${I18n.t('students.fullName', 'Full Name')}</th>
                <th class="py-3 px-4">${I18n.t('students.classLabel', 'Class')}</th>
                <th class="py-3 px-4 text-right">Monthly Fee</th>
                <th class="py-3 px-4 text-right">${I18n.t('payments.amountPaid', 'Amount Paid')}</th>
                <th class="py-3 px-4 text-right">${I18n.t('payments.outstandingBalance', 'Outstanding Balance')}</th>
                <th class="py-3 px-4">Payment Status</th>
                <th class="py-3 px-4 text-right">${I18n.t('common.actions', 'Actions')}</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              ${filteredLedger.length > 0 ? filteredLedger.map(item => {
                const getStatusBadge = (status) => {
                  if (status === 'Paid') return '<span class="inline-block px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">Paid</span>';
                  if (status === 'Partially Paid') return '<span class="inline-block px-2 py-0.5 rounded text-[10px] font-semibold bg-amber-50 text-amber-700 border border-amber-200">Partially Paid</span>';
                  if (status === 'Fee Structure Not Configured') return '<span class="inline-block px-2 py-0.5 rounded text-[10px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">Not configured</span>';
                  return '<span class="inline-block px-2 py-0.5 rounded text-[10px] font-semibold bg-rose-50 text-rose-700 border border-rose-200">Unpaid</span>';
                };

                return `
                  <tr class="hover:bg-slate-50 transition-colors">
                    <td class="py-3 px-4 font-mono font-medium text-blue-600">${escapeHtml(item.admissionNumber || '—')}</td>
                    <td class="py-3 px-4 font-semibold text-slate-900">${escapeHtml(item.studentName)}</td>
                    <td class="py-3 px-4">${escapeHtml(item.className)}</td>
                    <td class="py-3 px-4 text-right tabular-nums font-semibold">${item.monthlyConfigured ? `${safeCurrency}${item.monthlyFee.toFixed(2)}` : '—'}</td>
                    <td class="py-3 px-4 text-right tabular-nums font-bold text-slate-900">${safeCurrency}${item.totalPaid.toFixed(2)}</td>
                    <td class="py-3 px-4 text-right tabular-nums font-bold ${item.outstandingBalance > 0 ? 'text-rose-600' : 'text-slate-400'}">
                      ${safeCurrency}${item.outstandingBalance.toFixed(2)}
                    </td>
                    <td class="py-3 px-4">${getStatusBadge(item.status)}</td>
                    <td class="py-3 px-4 text-right whitespace-nowrap">
                      <div class="inline-flex items-center gap-1.5">
                        ${canAdd ? `
                          <button ${!item.invoiceId ? 'disabled title="Generate this month\'s obligation before taking payment"' : ''} class="quick-pay-btn px-2.5 py-1 text-[11px] font-semibold text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-md transition-colors disabled:opacity-40 disabled:cursor-not-allowed" data-id="${escapeHtml(item.studentId)}">
                            ${I18n.t('payments.pay', 'Pay')}
                          </button>
                        ` : ''}
                        <button class="view-history-btn p-1 text-slate-400 hover:text-slate-700" data-id="${escapeHtml(item.studentId)}" title="View Transactions">
                          ${Components.icon('eye', 'w-4 h-4')}
                        </button>
                      </div>
                    </td>
                  </tr>
                `;
              }).join('') : `
                <tr><td colspan="8" class="p-8 text-center text-slate-400">No students found matching filters.</td></tr>
              `}
            </tbody>
          </table>
        </div>
      </div>
    `;
  },

  _getFilteredIncomeExpenseEntries() {
    const filterObj = {
      search: ieSearch || undefined,
      category: ieCategoryFilter || undefined,
      paymentMethod: ieMethodFilter || undefined,
      startDate: ieStartDate || undefined,
      endDate: ieEndDate || undefined
    };

    const incomes = (ieTypeFilter === 'expense') ? [] : Data.getIncomes(filterObj).map(i => ({ ...i, entryType: 'income' }));
    const expenses = (ieTypeFilter === 'income') ? [] : Data.getExpenses(filterObj).map(e => ({ ...e, entryType: 'expense' }));

    return [...incomes, ...expenses].sort((a, b) => (b.date || '').localeCompare(a.date || ''));
  },

  renderIncomeExpensesTab(settings, currency, permFlags = {}, legacyCanDelete = false) {
    const canEditIncome = typeof permFlags === 'object' && permFlags !== null ? Boolean(permFlags.canEditIncome) : Boolean(permFlags);
    const canDeleteIncome = typeof permFlags === 'object' && permFlags !== null ? Boolean(permFlags.canDeleteIncome) : Boolean(legacyCanDelete);
    const canEditExpense = typeof permFlags === 'object' && permFlags !== null ? Boolean(permFlags.canEditExpense) : Boolean(permFlags);
    const canDeleteExpense = typeof permFlags === 'object' && permFlags !== null ? Boolean(permFlags.canDeleteExpense) : Boolean(legacyCanDelete);
    const hasAnyRowAction = canEditIncome || canDeleteIncome || canEditExpense || canDeleteExpense;
    const overview = Data.getFinancialOverview({
      paymentMethod: ieMethodFilter || undefined,
      startDate: ieStartDate || undefined,
      endDate: ieEndDate || undefined
    });

    const allIncomes = Data.getIncomes();
    const allExpenses = Data.getExpenses();
    const categories = Array.from(new Set([
      ...allIncomes.map(i => i.category),
      ...allExpenses.map(e => e.category)
    ])).filter(Boolean);

    const entries = this._getFilteredIncomeExpenseEntries();

    return `
      <div class="space-y-6 printable-area">
        <!-- Print-Only Institutional Header -->
        <div class="hidden print:flex items-start justify-between border-b-2 border-blue-900 pb-4 mb-4">
          <div class="flex items-center gap-3.5">
            ${Components.getLogoHtml('w-14 h-14')}
            <div>
              <span class="text-[10px] font-bold uppercase tracking-wider text-amber-600 block">AL-IMAAMA · Official School System</span>
              <h2 class="text-lg font-extrabold text-blue-900">${escapeHtml(settings.institutionName || 'MADARASATUL AL-IMAAM')}</h2>
              <p class="text-xs text-slate-600">${escapeHtml(settings.address || 'Hargeisa, Somaliland')} · Tel: ${escapeHtml(settings.contactPhone || '063-4129440')}</p>
            </div>
          </div>
          <div class="text-right text-xs">
            <span class="inline-block px-2.5 py-1 font-bold bg-blue-900 text-amber-300 border border-amber-400/50 rounded-md">FINANCIAL INCOME & EXPENSES STATEMENT</span>
            <p class="text-slate-500 mt-1.5">Generated: ${escapeHtml(new Date().toLocaleDateString())}</p>
          </div>
        </div>

        <!-- 5 Financial Overview KPI Cards -->
        <div class="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3.5">
          <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
            <div class="flex items-center justify-between text-slate-400">
              <span class="text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.totalIncome', 'Total Income')}</span>
              ${Components.icon('arrow-up-right', 'w-4 h-4 text-emerald-600')}
            </div>
            <h3 class="text-xl font-bold text-emerald-700 mt-1.5 tabular-nums">${escapeHtml(currency)}${overview.totalIncome.toFixed(2)}</h3>
            <span class="text-[11px] text-slate-500 mt-0.5 block">Fees + Other Income</span>
          </div>

          <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
            <div class="flex items-center justify-between text-slate-400">
              <span class="text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.totalExpenses', 'Total Expenses')}</span>
              ${Components.icon('arrow-down-left', 'w-4 h-4 text-rose-600')}
            </div>
            <h3 class="text-xl font-bold text-rose-600 mt-1.5 tabular-nums">${escapeHtml(currency)}${overview.totalExpenses.toFixed(2)}</h3>
            <span class="text-[11px] text-slate-500 mt-0.5 block">${overview.expensesCount} recorded entries</span>
          </div>

          <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
            <div class="flex items-center justify-between text-slate-400">
              <span class="text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.netBalance', 'Net Balance')}</span>
              ${Components.icon('dollar-sign', 'w-4 h-4 text-blue-600')}
            </div>
            <h3 class="text-xl font-bold ${overview.netBalance >= 0 ? 'text-emerald-700' : 'text-rose-700'} mt-1.5 tabular-nums">${escapeHtml(currency)}${overview.netBalance.toFixed(2)}</h3>
            <span class="text-[11px] text-slate-500 mt-0.5 block">${overview.netBalance >= 0 ? 'Surplus position' : 'Deficit position'}</span>
          </div>

          <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
            <div class="flex items-center justify-between text-slate-400">
              <span class="text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.studentFeeCollections', 'Student Fee Collections')}</span>
              ${Components.icon('wallet', 'w-4 h-4 text-blue-600')}
            </div>
            <h3 class="text-xl font-bold text-blue-700 mt-1.5 tabular-nums">${escapeHtml(currency)}${overview.studentFeeCollections.toFixed(2)}</h3>
            <span class="text-[11px] text-slate-500 mt-0.5 block">${overview.paymentsCount} tuition receipts</span>
          </div>

          <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
            <div class="flex items-center justify-between text-slate-400">
              <span class="text-[10px] font-bold uppercase tracking-wider">${I18n.t('payments.otherIncome', 'Other Income')}</span>
              ${Components.icon('trending-up', 'w-4 h-4 text-emerald-600')}
            </div>
            <h3 class="text-xl font-bold text-slate-900 mt-1.5 tabular-nums">${escapeHtml(currency)}${overview.otherIncome.toFixed(2)}</h3>
            <span class="text-[11px] text-slate-500 mt-0.5 block">${overview.incomesCount} non-tuition entries</span>
          </div>
        </div>

        <!-- Filter & Search Bar -->
        <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs space-y-3 no-print">
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 text-xs">
            <div class="lg:col-span-2 relative">
              <label class="block text-[10px] font-bold text-slate-400 uppercase mb-1">Search Entries</label>
              <div class="relative">
                <span class="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                  ${Components.icon('search', 'w-3.5 h-3.5')}
                </span>
                <input type="text" id="ie-search-input" value="${escapeHtml(ieSearch)}" placeholder="Title, category, ref #..." class="w-full pl-8 pr-3 py-1.5 bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 text-slate-800"/>
              </div>
            </div>

            <div>
              <label class="block text-[10px] font-bold text-slate-400 uppercase mb-1">Entry Type</label>
              <select id="ie-type-filter" class="w-full py-1.5 px-2.5 bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium text-slate-800">
                <option value="">All Types</option>
                <option value="income" ${ieTypeFilter === 'income' ? 'selected' : ''}>Other Income</option>
                <option value="expense" ${ieTypeFilter === 'expense' ? 'selected' : ''}>Expenses</option>
              </select>
            </div>

            <div>
              <label class="block text-[10px] font-bold text-slate-400 uppercase mb-1">Category</label>
              <select id="ie-category-filter" class="w-full py-1.5 px-2.5 bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium text-slate-800">
                <option value="">All Categories</option>
                ${categories.map(cat => `<option value="${escapeHtml(cat)}" ${ieCategoryFilter === cat ? 'selected' : ''}>${escapeHtml(cat)}</option>`).join('')}
              </select>
            </div>

            <div>
              <label class="block text-[10px] font-bold text-slate-400 uppercase mb-1">Method</label>
              <select id="ie-method-filter" class="w-full py-1.5 px-2.5 bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium text-slate-800">
                <option value="">All Methods</option>
                <option value="Cash" ${ieMethodFilter === 'Cash' ? 'selected' : ''}>Cash</option>
                <option value="ZAAD" ${ieMethodFilter === 'ZAAD' ? 'selected' : ''}>ZAAD</option>
                <option value="eDahab" ${ieMethodFilter === 'eDahab' ? 'selected' : ''}>eDahab</option>
              </select>
            </div>

            <div class="flex items-end gap-1.5">
              <div class="flex-1">
                <label class="block text-[10px] font-bold text-slate-400 uppercase mb-1">From / To</label>
                <div class="flex gap-1">
                  <input type="date" id="ie-start-date" value="${escapeHtml(ieStartDate)}" title="Start Date" class="w-1/2 py-1.5 px-1.5 text-[11px] bg-slate-50 border border-slate-200 rounded-lg"/>
                  <input type="date" id="ie-end-date" value="${escapeHtml(ieEndDate)}" title="End Date" class="w-1/2 py-1.5 px-1.5 text-[11px] bg-slate-50 border border-slate-200 rounded-lg"/>
                </div>
              </div>
              ${(ieSearch || ieTypeFilter || ieCategoryFilter || ieMethodFilter || ieStartDate || ieEndDate) ? `
                <button id="ie-clear-filters" class="px-2 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-600 rounded-lg text-[11px] font-semibold" title="Clear Filters">Clear</button>
              ` : ''}
            </div>
          </div>
        </div>

        <!-- Income & Expenses Table -->
        <div class="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          <div class="p-3 bg-slate-50/80 border-b border-slate-200 flex items-center justify-between text-xs text-slate-500">
            <span>Institutional Other Income & Operating Expenses Ledger</span>
            <span>Showing <strong class="text-slate-800">${entries.length}</strong> records</span>
          </div>

          <div class="overflow-x-auto custom-scrollbar">
            <table class="w-full text-left text-xs text-slate-600">
              <thead class="bg-slate-50 text-slate-700 font-semibold border-b border-slate-200">
                <tr>
                  <th class="py-3 px-4">Date</th>
                  <th class="py-3 px-4">Type</th>
                  <th class="py-3 px-4">Title & Description</th>
                  <th class="py-3 px-4">Category</th>
                  <th class="py-3 px-4">Method</th>
                  <th class="py-3 px-4">Reference #</th>
                  <th class="py-3 px-4 text-right">Amount</th>
                  ${hasAnyRowAction ? '<th class="py-3 px-4 text-right no-print">Actions</th>' : ''}
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                ${entries.length > 0 ? entries.map(entry => {
                  const isInc = entry.entryType === 'income';
                  const rowCanEdit = isInc ? canEditIncome : canEditExpense;
                  const rowCanDelete = isInc ? canDeleteIncome : canDeleteExpense;
                  return `
                    <tr class="hover:bg-slate-50 transition-colors">
                      <td class="py-3 px-4 tabular-nums font-mono text-slate-600 whitespace-nowrap">${escapeHtml(entry.date)}</td>
                      <td class="py-3 px-4 whitespace-nowrap">
                        <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold ${isInc ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-rose-50 text-rose-700 border border-rose-200'}">
                          ${isInc ? 'Other Income' : 'Expense'}
                        </span>
                      </td>
                      <td class="py-3 px-4">
                        <p class="font-semibold text-slate-900">${escapeHtml(entry.title)}</p>
                        ${entry.description ? `<p class="text-[11px] text-slate-500">${escapeHtml(entry.description)}</p>` : ''}
                        ${entry.notes ? `<p class="text-[10px] text-slate-400 italic mt-0.5">${escapeHtml(entry.notes)}</p>` : ''}
                      </td>
                      <td class="py-3 px-4">
                        <span class="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-medium">${escapeHtml(entry.category)}</span>
                      </td>
                      <td class="py-3 px-4"><span class="px-1.5 py-0.5 rounded bg-slate-100 font-mono text-[11px]">${escapeHtml(entry.paymentMethod)}</span></td>
                      <td class="py-3 px-4 font-mono text-slate-500">${escapeHtml(entry.referenceNumber || '—')}</td>
                      <td class="py-3 px-4 text-right tabular-nums font-bold ${isInc ? 'text-emerald-600' : 'text-rose-600'} whitespace-nowrap">
                        ${isInc ? '+' : '-'}${escapeHtml(currency)}${(parseFloat(entry.amount) || 0).toFixed(2)}
                      </td>
                      ${hasAnyRowAction ? `
                        <td class="py-3 px-4 text-right whitespace-nowrap no-print">
                          <div class="inline-flex items-center gap-1">
                            ${rowCanEdit ? `
                              <button class="edit-ie-btn p-1.5 text-slate-400 hover:text-amber-600 hover:bg-amber-50 rounded-md transition-colors" data-type="${escapeHtml(entry.entryType)}" data-id="${escapeHtml(entry.id)}" title="Edit">
                                ${Components.icon('edit', 'w-4 h-4')}
                              </button>
                            ` : ''}
                            ${rowCanDelete ? `
                              <button class="delete-ie-btn p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded-md transition-colors" data-type="${escapeHtml(entry.entryType)}" data-id="${escapeHtml(entry.id)}" title="Delete">
                                ${Components.icon('trash-2', 'w-4 h-4')}
                              </button>
                            ` : ''}
                          </div>
                        </td>
                      ` : ''}
                    </tr>
                  `;
                }).join('') : `
                  <tr><td colspan="${hasAnyRowAction ? 8 : 7}" class="p-8 text-center text-slate-400">No income or expense entries match the active filters.</td></tr>
                `}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  },

  _getUnifiedHistoryEntries() {
    const payments = Data.getPayments();
    const incomes = Data.getIncomes();
    const expenses = Data.getExpenses();
    const students = Data.getStudents();

    const list = [];
    payments.forEach(p => {
      const st = students.find(s => s.id === p.studentId);
      list.push({
        id: p.id,
        kind: 'fee',
        date: p.paymentDate,
        title: `${st ? st.fullName : p.studentId} (${p.feeCategory})`,
        category: p.feeCategory,
        method: p.paymentMethod,
        ref: p.transactionRef,
        amount: parseFloat(p.amountPaid) || 0,
        isOutflow: false,
        rawPayment: p
      });
    });

    incomes.forEach(i => {
      list.push({
        id: i.id,
        kind: 'income',
        date: i.date,
        title: i.title,
        category: i.category,
        method: i.paymentMethod,
        ref: i.referenceNumber,
        amount: parseFloat(i.amount) || 0,
        isOutflow: false
      });
    });

    expenses.forEach(e => {
      list.push({
        id: e.id,
        kind: 'expense',
        date: e.date,
        title: e.title,
        category: e.category,
        method: e.paymentMethod,
        ref: e.referenceNumber,
        amount: parseFloat(e.amount) || 0,
        isOutflow: true
      });
    });

    let filtered = list.sort((a, b) => (b.date || '').localeCompare(a.date || ''));
    if (histTypeFilter) {
      filtered = filtered.filter(x => x.kind === histTypeFilter);
    }
    if (histSearch) {
      const q = histSearch.toLowerCase();
      filtered = filtered.filter(x =>
        (x.title || '').toLowerCase().includes(q) ||
        (x.category || '').toLowerCase().includes(q) ||
        (x.ref || '').toLowerCase().includes(q) ||
        (x.method || '').toLowerCase().includes(q)
      );
    }
    return filtered;
  },

  renderHistoryTab(settings, currency) {
    const entries = this._getUnifiedHistoryEntries();

    return `
      <div class="space-y-4">
        <div class="bg-white p-4 rounded-xl border border-slate-200 shadow-xs flex flex-col sm:flex-row items-center justify-between gap-3">
          <div class="flex items-center gap-3 w-full sm:w-auto">
            <select id="hist-type-filter" class="py-1.5 px-3 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium text-slate-800">
              <option value="">All Transactions (${entries.length})</option>
              <option value="fee" ${histTypeFilter === 'fee' ? 'selected' : ''}>Student Fee Payments</option>
              <option value="income" ${histTypeFilter === 'income' ? 'selected' : ''}>Other Income</option>
              <option value="expense" ${histTypeFilter === 'expense' ? 'selected' : ''}>Expenses</option>
            </select>
          </div>
          <div class="relative w-full sm:w-72">
            <span class="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
              ${Components.icon('search', 'w-3.5 h-3.5')}
            </span>
            <input type="text" id="hist-search-input" value="${escapeHtml(histSearch)}" placeholder="Search reference, name, category..." class="w-full pl-8 pr-3 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 text-slate-800"/>
          </div>
        </div>

        <div class="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          <div class="overflow-x-auto custom-scrollbar">
            <table class="w-full text-left text-xs text-slate-600">
              <thead class="bg-slate-50 text-slate-700 font-semibold border-b border-slate-200">
                <tr>
                  <th class="py-3 px-4">Date</th>
                  <th class="py-3 px-4">Source</th>
                  <th class="py-3 px-4">Title / Student</th>
                  <th class="py-3 px-4">Category</th>
                  <th class="py-3 px-4">Method</th>
                  <th class="py-3 px-4">Reference #</th>
                  <th class="py-3 px-4 text-right">Amount</th>
                  <th class="py-3 px-4 text-right">Receipt</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                ${entries.length > 0 ? entries.map(row => `
                  <tr class="hover:bg-slate-50">
                    <td class="py-3 px-4 tabular-nums font-mono">${escapeHtml(row.date)}</td>
                    <td class="py-3 px-4">
                      <span class="px-2 py-0.5 rounded text-[10px] font-bold ${
                        row.kind === 'fee' ? 'bg-blue-50 text-blue-700 border border-blue-200' :
                        row.kind === 'income' ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' :
                        'bg-rose-50 text-rose-700 border border-rose-200'
                      }">
                        ${row.kind === 'fee' ? 'Student Fee' : row.kind === 'income' ? 'Other Income' : 'Expense'}
                      </span>
                    </td>
                    <td class="py-3 px-4 font-semibold text-slate-900">${escapeHtml(row.title)}</td>
                    <td class="py-3 px-4">${escapeHtml(row.category)}</td>
                    <td class="py-3 px-4"><span class="px-1.5 py-0.5 rounded bg-slate-100 font-mono text-[11px]">${escapeHtml(row.method)}</span></td>
                    <td class="py-3 px-4 font-mono text-slate-500">${escapeHtml(row.ref || '—')}</td>
                    <td class="py-3 px-4 text-right tabular-nums font-bold ${row.isOutflow ? 'text-rose-600' : 'text-emerald-600'}">
                      ${row.isOutflow ? '-' : '+'}${escapeHtml(currency)}${row.amount.toFixed(2)}
                    </td>
                    <td class="py-3 px-4 text-right">
                      ${row.kind === 'fee' ? `
                        <button class="hist-receipt-btn text-blue-600 hover:underline font-semibold" data-id="${escapeHtml(row.id)}">Receipt</button>
                      ` : '<span class="text-slate-400">—</span>'}
                    </td>
                  </tr>
                `).join('') : `
                  <tr><td colspan="8" class="p-8 text-center text-slate-400">No financial transactions found.</td></tr>
                `}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  },

  bindEvents(container, ledger, settings, currency) {
    // Sub-tab switcher
    container.querySelectorAll('.pay-tab-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        activeTab = btn.dataset.tab;
        this.render(container);
        const resourcesByTab = {
          ledger: ['fee-ledger', 'invoices', 'payments', 'receipts', 'fee-structures', 'financial-summary'],
          'fee-structure': ['fee-structures'],
          'income-expenses': ['financial-summary'],
          history: ['payments', 'receipts'],
        };
        Synchronization.refreshResources(resourcesByTab[activeTab] || ['payments']);
      });
    });

    const addMonthlyPlanBtn = container.querySelector('#add-monthly-fee-structure-btn');
    addMonthlyPlanBtn?.addEventListener('click', () => this.openMonthlyFeeStructureModal(null, container));
    container.querySelectorAll('.fee-plan-view-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const plan = Data.getMonthlyFeeStructures().find(item => item.id === btn.dataset.id);
        if (plan) this.openMonthlyFeeStructureDetails(plan);
      });
    });
    container.querySelectorAll('.fee-plan-history-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const plan = Data.getMonthlyFeeStructures().find(item => item.classroomId === btn.dataset.class && item.isActive)
          || Data.getMonthlyFeeStructures().find(item => item.classroomId === btn.dataset.class);
        if (plan) this.openMonthlyFeeStructureDetails(plan, true);
      });
    });
    container.querySelectorAll('.fee-plan-edit-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const plan = Data.getMonthlyFeeStructures().find(item => item.id === btn.dataset.id);
        if (plan) this.openMonthlyFeeStructureModal(plan, container);
      });
    });
    container.querySelectorAll('.fee-plan-toggle-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const plan = Data.getMonthlyFeeStructures().find(item => item.id === btn.dataset.id);
        if (!plan) return;
        const activate = btn.dataset.active === 'true';
        const action = async () => {
          try {
            await Data.setMonthlyFeeStructureActive(plan.id, activate);
            Components.showToast(activate ? 'A new monthly fee version was activated.' : 'Fee structure deactivated.', 'success');
            await Synchronization.refreshResources(['fee-structures', 'fee-ledger', 'financial-summary']);
            this.render(container);
          } catch (error) {
            Components.showToast(error.message || 'The fee structure status could not be changed.', 'error');
          }
        };
        Components.confirmDialog({
          title: activate ? 'Activate Fee Structure' : 'Deactivate Fee Structure',
          message: activate
            ? 'This creates a new effective-dated version using the saved amounts. No historical invoice will change.'
            : 'This stops the fee structure from applying to future billing periods. Existing obligations and payments will remain unchanged.',
          confirmText: activate ? 'Activate' : 'Deactivate',
          isDestructive: !activate,
          onConfirm: action,
        });
      });
    });

    const generateMonthlyBtn = container.querySelector('#generate-monthly-obligations-btn');
    generateMonthlyBtn?.addEventListener('click', async () => {
      generateMonthlyBtn.disabled = true;
      generateMonthlyBtn.textContent = `Generating ${activeMonth}…`;
      try {
        const result = await Data.generateMonthlyInvoices(activeMonth);
        await Synchronization.refreshResources(['invoices', 'fee-ledger', 'payments', 'receipts', 'financial-summary']);
        const missingCount = (result.classes_without_fee_structure || []).length;
        Components.showToast(
          `Generated ${result.generated} invoices; ${result.already_exists} already existed.${missingCount ? ` ${missingCount} classes need fee setup.` : ''}`,
          missingCount ? 'warning' : 'success',
          5000
        );
        this.render(container);
      } catch (error) {
        Components.showToast(error.message || 'Monthly obligations could not be generated.', 'error', 5000);
        generateMonthlyBtn.disabled = false;
        generateMonthlyBtn.textContent = `Generate ${activeMonth} Obligations`;
      }
    });

    // Fee Ledger events
    const monthInput = container.querySelector('#fee-month-input');
    if (monthInput) {
      monthInput.addEventListener('change', (e) => {
        activeMonth = e.target.value;
        Data.setFeeLedgerMonth(activeMonth);
        this.render(container);
        Synchronization.refreshResources(['fee-ledger']);
      });
    }

    const classFilter = container.querySelector('#fee-class-filter');
    if (classFilter) {
      classFilter.addEventListener('change', (e) => {
        feeClassFilter = e.target.value;
        this.render(container);
      });
    }

    const searchInput = container.querySelector('#fee-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', (e) => {
        feeSearch = e.target.value;
        this.render(container);
      });
    }

    const exportBtn = container.querySelector('#export-fees-btn');
    if (exportBtn) {
      exportBtn.addEventListener('click', () => this.exportFeeLedger(ledger));
    }

    const recordBtn = container.querySelector('#record-payment-btn');
    if (recordBtn) {
      recordBtn.addEventListener('click', () => this.openRecordPaymentModal(null, container));
    }

    container.querySelectorAll('.quick-pay-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        this.openRecordPaymentModal(btn.dataset.id, container);
      });
    });

    container.querySelectorAll('.view-history-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        this.openPaymentHistoryModal(btn.dataset.id);
      });
    });

    // Income & Expenses events
    const addIncomeBtn = container.querySelector('#add-income-btn');
    if (addIncomeBtn) {
      addIncomeBtn.addEventListener('click', () => this.openIncomeExpenseModal('income', null, container));
    }

    const addExpenseBtn = container.querySelector('#add-expense-btn');
    if (addExpenseBtn) {
      addExpenseBtn.addEventListener('click', () => this.openIncomeExpenseModal('expense', null, container));
    }

    const iePrintBtn = container.querySelector('#ie-print-btn');
    if (iePrintBtn) iePrintBtn.addEventListener('click', () => Components.triggerPrint({ orientation: 'portrait' }));

    const iePdfBtn = container.querySelector('#ie-pdf-btn');
    if (iePdfBtn) iePdfBtn.addEventListener('click', () => Components.triggerPrint({ orientation: 'portrait' }));

    const ieExcelBtn = container.querySelector('#ie-excel-btn');
    if (ieExcelBtn) {
      ieExcelBtn.addEventListener('click', () => {
        const entries = this._getFilteredIncomeExpenseEntries();
        const headers = ['Date', 'Type', 'Title', 'Category', 'Description', 'Method', 'Reference Number', 'Notes', `Amount (${currency})`];
        const rows = entries.map(e => [
          e.date,
          e.entryType === 'income' ? 'Other Income' : 'Expense',
          e.title,
          e.category,
          e.description || '',
          e.paymentMethod,
          e.referenceNumber || '',
          e.notes || '',
          (e.entryType === 'income' ? 1 : -1) * (parseFloat(e.amount) || 0)
        ]);
        Components.exportToExcel(
          `AL_IMAAMA_Income_Expenses_${new Date().toISOString().split('T')[0]}.xlsx`,
          'Income and Expenses',
          headers,
          rows
        );
        Components.showToast('Income & Expenses exported to Excel (.xlsx).', 'success');
      });
    }

    const ieSearchInput = container.querySelector('#ie-search-input');
    if (ieSearchInput) {
      ieSearchInput.addEventListener('input', (e) => {
        ieSearch = e.target.value;
        this.render(container);
      });
    }

    const ieTypeSelect = container.querySelector('#ie-type-filter');
    if (ieTypeSelect) {
      ieTypeSelect.addEventListener('change', (e) => {
        ieTypeFilter = e.target.value;
        this.render(container);
      });
    }

    const ieCatSelect = container.querySelector('#ie-category-filter');
    if (ieCatSelect) {
      ieCatSelect.addEventListener('change', (e) => {
        ieCategoryFilter = e.target.value;
        this.render(container);
      });
    }

    const ieMethodSelect = container.querySelector('#ie-method-filter');
    if (ieMethodSelect) {
      ieMethodSelect.addEventListener('change', (e) => {
        ieMethodFilter = e.target.value;
        this.render(container);
      });
    }

    const ieStartInput = container.querySelector('#ie-start-date');
    if (ieStartInput) {
      ieStartInput.addEventListener('change', (e) => {
        ieStartDate = e.target.value;
        this.render(container);
      });
    }

    const ieEndInput = container.querySelector('#ie-end-date');
    if (ieEndInput) {
      ieEndInput.addEventListener('change', (e) => {
        ieEndDate = e.target.value;
        this.render(container);
      });
    }

    const ieClearBtn = container.querySelector('#ie-clear-filters');
    if (ieClearBtn) {
      ieClearBtn.addEventListener('click', () => {
        ieSearch = '';
        ieTypeFilter = '';
        ieCategoryFilter = '';
        ieMethodFilter = '';
        ieStartDate = '';
        ieEndDate = '';
        this.render(container);
      });
    }

    container.querySelectorAll('.edit-ie-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const type = btn.dataset.type;
        const id = btn.dataset.id;
        const existing = type === 'income'
          ? Data.getIncomes().find(i => i.id === id)
          : Data.getExpenses().find(e => e.id === id);
        if (existing) this.openIncomeExpenseModal(type, existing, container);
      });
    });

    container.querySelectorAll('.delete-ie-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const type = btn.dataset.type;
        const id = btn.dataset.id;
        const existing = type === 'income'
          ? Data.getIncomes().find(i => i.id === id)
          : Data.getExpenses().find(e => e.id === id);
        if (!existing) return;

        Components.confirmDialog({
          title: `Delete ${type === 'income' ? 'Income' : 'Expense'}: ${existing.title}`,
          messageHtml: trustedHtml`Are you sure you want to permanently remove <strong>${existing.title}</strong> (${currency}${(parseFloat(existing.amount) || 0).toFixed(2)})? Financial totals will recalculate immediately.`,
          confirmText: 'Delete Entry',
          isDestructive: true,
          onConfirm: async () => {
            try {
              if (type === 'income') {
                await Data.deleteIncome(id);
              } else {
                await Data.deleteExpense(id);
              }
              Components.showToast(`${type === 'income' ? 'Income' : 'Expense'} entry deleted.`, 'success');
              this.render(container);
            } catch (err) {
              Components.showToast(
                err?.message || `Failed to delete ${type === 'income' ? 'income' : 'expense'} entry.`,
                'error'
              );
            }
          }
        });
      });
    });

    // Transaction History events
    const histTypeSelect = container.querySelector('#hist-type-filter');
    if (histTypeSelect) {
      histTypeSelect.addEventListener('change', (e) => {
        histTypeFilter = e.target.value;
        this.render(container);
      });
    }

    const histSearchInput = container.querySelector('#hist-search-input');
    if (histSearchInput) {
      histSearchInput.addEventListener('input', (e) => {
        histSearch = e.target.value;
        this.render(container);
      });
    }

    const histExcelBtn = container.querySelector('#hist-excel-btn');
    if (histExcelBtn) {
      histExcelBtn.addEventListener('click', () => {
        const entries = this._getUnifiedHistoryEntries();
        const headers = ['Date', 'Source', 'Title / Student', 'Category', 'Method', 'Reference', `Amount (${currency})`];
        const rows = entries.map(r => [
          r.date,
          r.kind === 'fee' ? 'Student Fee' : r.kind === 'income' ? 'Other Income' : 'Expense',
          r.title,
          r.category,
          r.method,
          r.ref || '',
          (r.isOutflow ? -1 : 1) * r.amount
        ]);
        Components.exportToExcel(
          `AL_IMAAMA_Transactions_${new Date().toISOString().split('T')[0]}.xlsx`,
          'Transactions',
          headers,
          rows
        );
        Components.showToast('Transaction history exported to Excel (.xlsx).', 'success');
      });
    }

    container.querySelectorAll('.hist-receipt-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const p = Data.getPayments().find(x => x.id === btn.dataset.id);
        if (!p) return;
        const student = Data.getStudentById(p.studentId);
        const studentClass = student ? Data.getClassById(student.classId) : null;
        if (student) Components.showReceiptModal(p, student, studentClass, settings);
      });
    });
  },

  openIncomeExpenseModal(type = 'income', existing = null, parentContainer) {
    const isEdit = !!existing;
    const isIncome = type === 'income';
    const user = Auth.getCurrentUser();
    const requiredModule = isIncome ? 'income' : 'expenses';
    const requiredAction = isEdit ? 'edit' : 'add';
    if (user && !Permissions.hasPermission(user, requiredModule, requiredAction)) {
      Components.showToast(
        `Permission denied: You do not have permission to ${isEdit ? 'edit' : 'record'} ${isIncome ? 'income' : 'expense'} entries.`,
        'error'
      );
      return;
    }
    const settings = Data.getSettings();
    const currency = settings.currencySymbol || '$';
    const today = new Date().toISOString().split('T')[0];
    const presetCats = isIncome ? INCOME_CATEGORIES : EXPENSE_CATEGORIES;

    const content = `
      <form id="ie-form" class="space-y-4 text-xs">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">1. Title <span class="text-rose-500">*</span></label>
            <input type="text" name="title" required placeholder="${isIncome ? 'e.g. Community Waqf Donation' : 'e.g. Monthly Electricity Bill'}" value="${isEdit ? escapeHtml(existing.title || '') : ''}" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600"/>
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">2. Category <span class="text-rose-500">*</span></label>
            <input list="ie-cat-datalist" name="category" required placeholder="Select or type category" value="${escapeHtml(isEdit ? (existing.category || '') : presetCats[0])}" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600"/>
            <datalist id="ie-cat-datalist">
              ${presetCats.map(c => `<option value="${escapeHtml(c)}">`).join('')}
            </datalist>
          </div>
        </div>

        <div>
          <label class="block font-semibold text-slate-700 mb-1">3. Description</label>
          <input type="text" name="description" placeholder="Brief explanation of the transaction..." value="${isEdit ? escapeHtml(existing.description || '') : ''}" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600"/>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">4. Amount (${escapeHtml(currency)}) <span class="text-rose-500">*</span></label>
            <input type="number" name="amount" step="0.01" min="0.01" required value="${isEdit ? escapeHtml(existing.amount ?? '') : ''}" placeholder="0.00" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-mono font-bold"/>
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">5. Payment Method <span class="text-rose-500">*</span></label>
            <select name="paymentMethod" required class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium">
              <option value="Cash" ${isEdit && existing.paymentMethod === 'Cash' ? 'selected' : ''}>Cash</option>
              <option value="ZAAD" ${isEdit && existing.paymentMethod === 'ZAAD' ? 'selected' : ''}>ZAAD</option>
              <option value="eDahab" ${isEdit && existing.paymentMethod === 'eDahab' ? 'selected' : ''}>eDahab</option>
            </select>
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">6. Date <span class="text-rose-500">*</span></label>
            <input type="date" name="date" required value="${escapeHtml(isEdit ? (existing.date || today) : today)}" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600"/>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">7. Reference Number</label>
            <input type="text" name="referenceNumber" placeholder="${isIncome ? 'e.g. INC-2026-101' : 'e.g. EXP-2026-101'}" value="${isEdit ? escapeHtml(existing.referenceNumber || '') : ''}" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-mono"/>
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">8. Notes</label>
            <input type="text" name="notes" placeholder="Optional internal remarks..." value="${isEdit ? escapeHtml(existing.notes || '') : ''}" class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600"/>
          </div>
        </div>

        <div class="flex items-center justify-end gap-3 pt-4 border-t border-slate-100">
          <button type="button" id="ie-modal-cancel" class="px-4 py-2 text-xs font-medium text-slate-600 bg-white border border-slate-200 rounded-lg hover:bg-slate-50">Cancel</button>
          <button type="submit" class="px-4 py-2 text-xs font-semibold text-white ${isIncome ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-rose-600 hover:bg-rose-700'} rounded-lg shadow-sm">
            ${isEdit ? 'Update Entry' : (isIncome ? 'Save Income Entry' : 'Save Expense Entry')}
          </button>
        </div>
      </form>
    `;

    const title = isEdit
      ? `Edit ${isIncome ? 'Income' : 'Expense'}: ${existing.title}`
      : (isIncome ? 'Record Other Income' : 'Record Institutional Expense');

    Components.openModal(content, title, { maxWidth: 'max-w-xl' });
    document.getElementById('ie-modal-cancel').addEventListener('click', () => Components.closeModal());

    document.getElementById('ie-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const form = e.target;
      const submitBtn = form.querySelector('button[type="submit"]');
      const originalLabel = submitBtn ? submitBtn.textContent : '';
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = isEdit ? 'Updating...' : 'Saving...';
      }

      const fd = new FormData(form);
      const payload = {
        title: fd.get('title'),
        category: fd.get('category'),
        description: fd.get('description'),
        amount: fd.get('amount'),
        paymentMethod: fd.get('paymentMethod'),
        date: fd.get('date'),
        referenceNumber: fd.get('referenceNumber'),
        notes: fd.get('notes')
      };

      try {
        if (isIncome) {
          if (isEdit) {
            await Data.updateIncome(existing.id, payload);
            Components.showToast(`Income "${payload.title}" updated.`, 'success');
          } else {
            await Data.addIncome(payload);
            Components.showToast(`Income "${payload.title}" recorded.`, 'success');
          }
        } else {
          if (isEdit) {
            await Data.updateExpense(existing.id, payload);
            Components.showToast(`Expense "${payload.title}" updated.`, 'success');
          } else {
            await Data.addExpense(payload);
            Components.showToast(`Expense "${payload.title}" recorded.`, 'success');
          }
        }

        Components.closeModal();
        this.render(parentContainer);
      } catch (err) {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = originalLabel;
        }
        Components.showToast(
          err?.message || `Failed to save ${isIncome ? 'income' : 'expense'} entry.`,
          'error'
        );
      }
    });
  },

  openRecordPaymentModal(preselectedStudentId = null, parentContainer) {
    const students = Data.getStudents();
    const settings = Data.getSettings();
    const currency = settings.currencySymbol || '$';
    const classes = Data.getClasses();

    const selectedStudent = preselectedStudentId ? Data.getStudentById(preselectedStudentId) : students[0];
    const initialLedgerRow = selectedStudent
      ? Data.getStudentFeeLedger(activeMonth).find(item => item.studentId === selectedStudent.id)
      : null;
    const initialRemaining = initialLedgerRow ? initialLedgerRow.outstandingBalance : 0;
    const hasInitialInvoice = selectedStudent && Data.getInvoices(selectedStudent.id).some(invoice =>
      invoice.month === activeMonth && (invoice.status || '').toLowerCase() !== 'cancelled'
    );
    const today = new Date().toISOString().split('T')[0];

    const content = `
      <form id="record-payment-form" class="space-y-4 text-xs">
        <div>
          <label class="block font-semibold text-slate-700 mb-1">Select Student <span class="text-rose-500">*</span></label>
          <select name="studentId" id="pay-student-select" required class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-semibold text-slate-800">
            ${students.map(s => {
              const cls = classes.find(c => c.id === s.classId);
              return `
                <option value="${escapeHtml(s.id)}" ${selectedStudent && selectedStudent.id === s.id ? 'selected' : ''}>
                  ${escapeHtml(s.fullName)} (${escapeHtml(s.admissionNumber || 'Student')} · ${escapeHtml(cls ? cls.name : '')})
                </option>
              `;
            }).join('')}
          </select>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Fee Type</label>
            <input name="feeCategory" id="pay-category-select" type="text" value="Monthly Fee" readonly class="w-full px-3 py-2 bg-slate-100 border border-slate-200 rounded-lg font-medium" />
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Billing Month <span class="text-rose-500">*</span></label>
            <input
              type="month"
              name="month"
              id="pay-month-input"
              required
              value="${escapeHtml(activeMonth)}"
              class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium text-slate-800"
            />
          </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Amount Due (${escapeHtml(currency)})</label>
            <input
              type="number"
              name="amountDue"
              id="pay-amount-due"
              readonly
              value="${initialRemaining.toFixed(2)}"
              class="w-full px-3 py-2 bg-slate-100 border border-slate-200 rounded-lg font-mono font-bold text-slate-700 cursor-not-allowed"
            />
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Amount Paid (${escapeHtml(currency)}) <span class="text-rose-500">*</span></label>
            <input
              type="number"
              name="amountPaid"
              id="pay-amount-paid"
              step="0.01"
              min="0.01"
              max="${initialRemaining.toFixed(2)}"
              required
              value="${initialRemaining.toFixed(2)}"
              class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-mono font-bold text-emerald-700"
            />
          </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Payment Method <span class="text-rose-500">*</span></label>
            <select name="paymentMethod" required class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-medium">
              <option value="ZAAD">ZAAD Mobile Money</option>
              <option value="eDahab">eDahab Mobile Money</option>
              <option value="Cash">Cash at Bursar</option>
            </select>
          </div>
          <div>
            <label class="block font-semibold text-slate-700 mb-1">Payment Date <span class="text-rose-500">*</span></label>
            <input
              type="date"
              name="paymentDate"
              required
              value="${today}"
              class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 text-slate-800"
            />
          </div>
        </div>

        <div>
          <label class="block font-semibold text-slate-700 mb-1">Transaction Reference (Optional)</label>
          <input
            type="text"
            name="transactionRef"
            placeholder="e.g. ZAAD-789012 or Cash Receipt #104"
            class="w-full px-3 py-2 bg-white border border-slate-200 rounded-lg focus:ring-2 focus:ring-blue-600 font-mono"
          />
        </div>

        <div class="p-3 bg-slate-50 border border-slate-200 rounded-lg flex items-center justify-between text-xs text-slate-600">
          <span>Remaining Balance for this obligation:</span>
          <span id="remaining-balance-preview" class="font-bold font-mono text-emerald-600 tabular-nums">${escapeHtml(currency)}0.00</span>
        </div>
        <p id="payment-invoice-warning" class="${hasInitialInvoice ? 'hidden' : ''} rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">Generate a monthly obligation for this student and billing month before recording payment.</p>

        <div class="flex items-center justify-end gap-3 pt-4 border-t border-slate-100">
          <button type="button" id="modal-cancel-pay" class="px-4 py-2 text-xs font-medium text-slate-600 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors">
            Cancel
          </button>
          <button type="submit" ${!hasInitialInvoice || initialRemaining <= 0 ? 'disabled' : ''} class="px-4 py-2 text-xs font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition-colors disabled:opacity-50">
            Record Transaction & Issue Receipt
          </button>
        </div>
      </form>
    `;

    Components.openModal(content, 'Record Tuition & Fee Payment', { maxWidth: 'max-w-md' });

    document.getElementById('modal-cancel-pay').addEventListener('click', () => Components.closeModal());

    const dueInput = document.getElementById('pay-amount-due');
    const paidInput = document.getElementById('pay-amount-paid');
    const balancePreview = document.getElementById('remaining-balance-preview');
    const studentSelect = document.getElementById('pay-student-select');
    const monthInput = document.getElementById('pay-month-input');
    const paymentSubmit = document.querySelector('#record-payment-form button[type="submit"]');
    const invoiceWarning = document.getElementById('payment-invoice-warning');

    const refreshPaymentAmounts = () => {
      const row = Data.getStudentFeeLedger(monthInput.value).find(item => item.studentId === studentSelect.value);
      const due = row?.outstandingBalance ?? 0;
      const invoice = Data.getInvoices(studentSelect.value).find(item =>
        item.month === monthInput.value && (item.status || '').toLowerCase() !== 'cancelled'
      );
      const remaining = Math.max(0, due);
      dueInput.value = remaining.toFixed(2);
      paidInput.value = remaining.toFixed(2);
      paidInput.max = remaining.toFixed(2);
      if (paymentSubmit) paymentSubmit.disabled = !invoice || remaining <= 0;
      if (invoiceWarning) invoiceWarning.classList.toggle('hidden', !!invoice);
      updatePreview();
    };

    const updatePreview = () => {
      const due = parseFloat(dueInput.value) || 0;
      const paid = parseFloat(paidInput.value) || 0;
      const validPaid = Math.min(Math.max(0, paid), due);
      const rem = Math.max(0, due - validPaid);
      balancePreview.textContent = `${currency}${rem.toFixed(2)}`;
      balancePreview.className = rem > 0 ? 'font-bold font-mono text-rose-600' : 'font-bold font-mono text-emerald-600';
    };

    studentSelect?.addEventListener('change', refreshPaymentAmounts);
    monthInput?.addEventListener('change', refreshPaymentAmounts);

    if (paidInput) {
      paidInput.addEventListener('input', updatePreview);
      paidInput.addEventListener('change', () => {
        const maxAmount = parseFloat(dueInput.value) || 0;
        if ((parseFloat(paidInput.value) || 0) > maxAmount) paidInput.value = maxAmount.toFixed(2);
        updatePreview();
      });
    }
    updatePreview();

    document.getElementById('record-payment-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const form = e.target;
      const submitBtn = form.querySelector('button[type="submit"]');
      const origText = submitBtn ? submitBtn.innerHTML : '';
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="inline-block animate-spin mr-2">⟳</span> Recording...';
      }

      const formData = new FormData(form);
      const user = Auth.getCurrentUser();
      const idempotencyKey = `idem-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`;

      // Resolve matching invoice if available
      const invoices = Data.getInvoices(formData.get('studentId'));
      const activeInvoice = invoices.find(inv => inv.month === formData.get('month') && !['paid', 'cancelled'].includes((inv.status || '').toLowerCase()));

      if (!activeInvoice) {
        Components.showToast('Generate the monthly obligation before recording payment.', 'warning', 5000);
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.innerHTML = origText;
        }
        return;
      }

      const paymentPayload = {
        studentId: formData.get('studentId'),
        invoiceId: activeInvoice ? activeInvoice.id : null,
        feeCategory: 'Monthly Fee',
        month: formData.get('month'),
        amountDue: formData.get('amountDue'),
        amountPaid: formData.get('amountPaid'),
        paymentMethod: formData.get('paymentMethod'),
        paymentDate: formData.get('paymentDate'),
        transactionRef: formData.get('transactionRef') || `TXN-${Date.now().toString().slice(-6)}`,
        idempotencyKey: idempotencyKey,
        recordedBy: user ? user.fullName : 'Administrator'
      };

      try {
        // ── Step 1: Create PENDING local record and get confirmation promise ──
        // Data.recordPayment is async and returns { localRecord, confirmationPromise }.
        // We must await it so the PENDING record is written before we proceed.
        const { localRecord, confirmationPromise } = await Data.recordPayment(paymentPayload);

        // Close the modal immediately — the PENDING record is now saved locally.
        Components.closeModal();

        // Show a neutral "submitted" notice — NOT a success toast.
        // Success is only confirmed after the backend responds.
        Components.showToast(
          `Payment submitted — awaiting confirmation from server...`,
          'info'
        );

        // Re-render so the PENDING badge is visible in the ledger.
        if (parentContainer) this.render(parentContainer);

        // ── Step 2: Await backend confirmation asynchronously ─────────────────
        // This runs after the modal is closed and the view has re-rendered.
        // The user can continue using the UI while confirmation is in-flight.
        const student = Data.getStudentById(paymentPayload.studentId);
        const studentClass = classes.find(c => c.id === (student ? student.classId : ''));

        confirmationPromise.then((confirmedPayment) => {
          // Backend returned an authoritative receipt — show success + receipt.
          Components.showToast(
            `✓ ${paymentPayload.feeCategory} payment of ${currency}${parseFloat(paymentPayload.amountPaid).toFixed(2)} confirmed via ${paymentPayload.paymentMethod}.`,
            'success'
          );
          // Pass the confirmed payment record (not the wrapper) to the receipt modal.
          if (student) {
            Components.showReceiptModal(confirmedPayment, student, studentClass, settings);
          }
          Synchronization.refreshResources(['payments', 'receipts', 'invoices', 'fee-ledger', 'financial-summary']);
          // Re-render ledger — payment is now CONFIRMED and will appear in totals.
          if (parentContainer) this.render(parentContainer);
        }).catch((confirmErr) => {
          // Backend rejected or network failure — do NOT show success or receipt.
          const isPending = !confirmErr.status || confirmErr.status >= 500;
          const msg = isPending
            ? `Payment is pending confirmation. It will be retried automatically.`
            : (confirmErr.message || 'Payment confirmation failed. Please check the payment status.');
          Components.showToast(msg, isPending ? 'warning' : 'error');
          // Re-render so PENDING/FAILED badge is visible.
          if (parentContainer) this.render(parentContainer);
        });

      } catch (err) {
        // submitPayment() itself threw (e.g. permission denied, in-flight duplicate).
        Components.showToast(err.message || 'Failed to submit payment.', 'error');
      } finally {
        // Re-enable the submit button once the local record is written (or on error).
        // The button is re-enabled here, not after backend confirmation, so the user
        // can submit a NEW payment while the previous one awaits confirmation.
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.innerHTML = origText;
        }
      }
    });
  },

  openPaymentHistoryModal(studentId) {
    const student = Data.getStudentById(studentId);
    if (!student) return;

    const payments = Data.getPayments({ studentId });
    const settings = Data.getSettings();
    const currency = settings.currencySymbol || '$';
    const classes = Data.getClasses();
    const studentClass = classes.find(c => c.id === student.classId);

    const content = `
      <div class="space-y-4">
        <div class="flex items-center justify-between pb-3 border-b border-slate-200">
          <div>
            <h3 class="text-sm font-bold text-slate-900">${escapeHtml(student.fullName)}</h3>
            <p class="text-xs text-slate-500 font-mono">Student ID: ${escapeHtml(student.admissionNumber || '—')} · Class: ${escapeHtml(studentClass ? studentClass.name : 'N/A')}</p>
          </div>
          <span class="text-xs text-slate-500">${payments.length} transactions recorded</span>
        </div>

        <div class="max-h-72 overflow-y-auto custom-scrollbar border border-slate-200 rounded-lg">
          <table class="w-full text-left text-xs text-slate-600">
            <thead class="bg-slate-50 text-slate-700 font-semibold border-b border-slate-200">
              <tr>
                <th class="py-2.5 px-3">Date</th>
                <th class="py-2.5 px-3">Category</th>
                <th class="py-2.5 px-3">Month</th>
                <th class="py-2.5 px-3">Method</th>
                <th class="py-2.5 px-3 text-right">Amount</th>
                <th class="py-2.5 px-3 text-right">Receipt</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              ${payments.length > 0 ? payments.map(p => `
                <tr class="hover:bg-slate-50">
                  <td class="py-2 px-3 tabular-nums">${escapeHtml(p.paymentDate)}</td>
                  <td class="py-2 px-3 font-medium text-slate-800">${escapeHtml(p.feeCategory)}</td>
                  <td class="py-2 px-3 font-mono text-slate-500">${escapeHtml(p.month)}</td>
                  <td class="py-2 px-3"><span class="px-1.5 py-0.5 rounded bg-slate-100 text-[10px] font-mono">${escapeHtml(p.paymentMethod)}</span></td>
                  <td class="py-2 px-3 text-right tabular-nums font-bold text-emerald-600">${escapeHtml(currency)}${p.amountPaid.toFixed(2)}</td>
                  <td class="py-2 px-3 text-right">
                    <button class="view-single-receipt-btn text-blue-600 hover:underline font-semibold" data-id="${escapeHtml(p.id)}">
                      Print
                    </button>
                  </td>
                </tr>
              `).join('') : `
                <tr><td colspan="6" class="p-6 text-center text-slate-400">No payment transactions recorded for this student.</td></tr>
              `}
            </tbody>
          </table>
        </div>
      </div>
    `;

    Components.openModal(content, `Payment Ledger: ${student.fullName}`, { maxWidth: 'max-w-xl' });

    document.querySelectorAll('.view-single-receipt-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const pay = payments.find(p => p.id === btn.dataset.id);
        if (pay) Components.showReceiptModal(pay, student, studentClass, settings);
      });
    });
  },

  exportFeeLedger(ledger) {
    const settings = Data.getSettings();
    const currency = settings.currencySymbol || '$';

    const headers = ['Student ID', 'Full Name', 'Class', `Monthly Fee (${currency})`, `Amount Paid (${currency})`, `Outstanding Balance (${currency})`, 'Payment Status'];
    const rows = ledger.map(item => [
      item.admissionNumber,
      item.studentName,
      item.className,
      item.monthlyFee,
      item.totalPaid,
      item.outstandingBalance,
      item.status,
    ]);

    Components.exportToExcel(
      `AL_IMAAMA_Fee_Ledger_${activeMonth}.xlsx`,
      'Fee Ledger',
      headers,
      rows
    );
    Components.showToast('Fee ledger exported to Excel (.xlsx) successfully.', 'success');
  }
};
