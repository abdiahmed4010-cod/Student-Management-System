/**
 * AL-IMAAMA - Centralized REST API Client & JWT Manager (Stage 3.8)
 *
 * Implements:
 * - Centralized API base URL configuration (/api/v1).
 * - Automatic Authorization header injection (Bearer <access_token>).
 * - In-memory access token storage and HttpOnly cookie refresh transport.
 * - Safe 401 token refresh queue & retry flow.
 * - Standardized error parsing for DRF responses.
 * - Namespaced endpoint clients: auth, users, finances, academics, students, attendance, examinations, settings.
 *
 * Authoritative Specifications:
 * - documentation/phase-1/FRONTEND_API_MAPPING.md
 * - documentation/phase-2/DJANGO_MODEL_SPECIFICATIONS.md
 */

const API_BASE_URL = (typeof window !== 'undefined' && window.__API_BASE_URL__) || '/api/v1';

// Legacy browser-storage token keys (purged unconditionally; tokens are NEVER stored in localStorage/sessionStorage)
const LEGACY_TOKEN_KEYS = {
  ACCESS: 'alimaama_access_token',
  REFRESH: 'alimaama_refresh_token',
};

export class ApiError extends Error {
  constructor(message, status = 0, data = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

// Short-lived access token held strictly in memory (never written to localStorage/sessionStorage).
// Refresh tokens are managed exclusively via backend HttpOnly Secure SameSite cookies.
let inMemoryAccessToken = null;
let activeRefreshPromise = null;
let authFailureHandler = null;

function purgeLegacyBrowserTokens() {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.removeItem(LEGACY_TOKEN_KEYS.ACCESS);
      localStorage.removeItem(LEGACY_TOKEN_KEYS.REFRESH);
    }
  } catch {
    // Ignore storage unavailability
  }
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.removeItem(LEGACY_TOKEN_KEYS.ACCESS);
      sessionStorage.removeItem(LEGACY_TOKEN_KEYS.REFRESH);
    }
  } catch {
    // Ignore storage unavailability
  }
}

// Proactively clear any legacy persisted tokens from earlier versions on load
purgeLegacyBrowserTokens();

export const ApiClient = {
  setAuthFailureHandler(handler) {
    authFailureHandler = typeof handler === 'function' ? handler : null;
  },

  getAccessToken() {
    return inMemoryAccessToken;
  },

  getRefreshToken() {
    // Refresh tokens live exclusively in HttpOnly cookies and are never exposed to JavaScript.
    return null;
  },

  setAccessToken(access) {
    inMemoryAccessToken = typeof access === 'string' && access.trim() ? access.trim() : null;
    purgeLegacyBrowserTokens();
  },

  setTokens(access) {
    // Only the short-lived access token is held in memory; refresh tokens are ignored client-side.
    this.setAccessToken(access);
  },

  clearTokens() {
    inMemoryAccessToken = null;
    purgeLegacyBrowserTokens();
  },

  hasToken() {
    return !!this.getAccessToken();
  },

  formatError(data, defaultMsg = 'An unexpected error occurred.') {
    if (!data) return defaultMsg;
    if (typeof data === 'string') return data;
    if (data.detail) return data.detail;
    if (data.error) return data.error;
    if (data.message) return data.message;

    // Field validation errors: { field: ["error1", "error2"] }
    const fieldErrors = Object.entries(data)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : v}`)
      .join(' | ');

    return fieldErrors || defaultMsg;
  },

  async request(endpoint, options = {}) {
    const url = endpoint.startsWith('http')
      ? endpoint
      : `${API_BASE_URL}${endpoint.startsWith('/') ? '' : '/'}${endpoint}`;

    const headers = {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      ...(options.headers || {}),
    };

    // Attach Bearer token unless skipAuth is requested
    const accessToken = this.getAccessToken();
    if (accessToken && !options.skipAuth) {
      headers['Authorization'] = `Bearer ${accessToken}`;
    }

    const config = {
      credentials: 'same-origin',
      ...options,
      headers,
    };

    if (config.body && typeof config.body === 'object' && !(config.body instanceof FormData)) {
      config.body = JSON.stringify(config.body);
    }

    try {
      const response = await fetch(url, config);

      // Handle 401 Unauthorized -> Single shared HttpOnly-cookie refresh attempt (max 1 retry)
      if (response.status === 401 && !options._retry && !options.skipAuth) {
        try {
          if (!activeRefreshPromise) {
            activeRefreshPromise = this.refreshToken().finally(() => {
              activeRefreshPromise = null;
            });
          }
          await activeRefreshPromise;
        } catch (refreshErr) {
          this.clearTokens();
          if (authFailureHandler) {
            try { authFailureHandler(); } catch { /* ignore cleanup errors */ }
          }
          if (typeof window !== 'undefined' && window.location) {
            window.location.hash = '#login';
          }
          throw refreshErr;
        }

        // Retry original request exactly once with the refreshed in-memory access token
        return this.request(endpoint, { ...options, _retry: true });
      }

      // 204 No Content
      if (response.status === 204) {
        return null;
      }

      let data;
      const contentType = response.headers.get('content-type') || '';
      if (contentType.includes('application/json')) {
        data = await response.json();
      } else {
        data = await response.text();
      }

      if (!response.ok) {
        const errorMsg = this.formatError(data, `Request failed with status ${response.status}`);
        throw new ApiError(errorMsg, response.status, data);
      }

      // Publish invalidation metadata only after the backend accepted a mutation.
      if (!['GET', 'HEAD', 'OPTIONS'].includes(String(config.method || 'GET').toUpperCase())) {
        const change = describeDataChange(url, String(config.method || 'POST').toUpperCase());
        if (change && typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
          window.dispatchEvent(new CustomEvent('alimaama:data-change', { detail: change }));
        }
      }

      return data;
    } catch (err) {
      if (err instanceof ApiError) throw err;
      throw new ApiError(err.message || 'Network connection failed.', 0, null);
    }
  },

  async get(endpoint, params = {}, options = {}) {
    let url = endpoint;
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        query.append(k, v);
      }
    });
    const qs = query.toString();
    if (qs) {
      url += (url.includes('?') ? '&' : '?') + qs;
    }
    return this.request(url, { ...options, method: 'GET' });
  },

  async post(endpoint, body = {}, options = {}) {
    return this.request(endpoint, { ...options, method: 'POST', body });
  },

  async put(endpoint, body = {}, options = {}) {
    return this.request(endpoint, { ...options, method: 'PUT', body });
  },

  async patch(endpoint, body = {}, options = {}) {
    return this.request(endpoint, { ...options, method: 'PATCH', body });
  },

  async delete(endpoint, options = {}) {
    return this.request(endpoint, { ...options, method: 'DELETE' });
  },

  async refreshToken() {
    const res = await fetch(`${API_BASE_URL}/auth/token/refresh/`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        'X-Auth-Transport': 'cookie',
      },
      body: JSON.stringify({}),
    });

    if (!res.ok) {
      this.clearTokens();
      let errData = null;
      try { errData = await res.json(); } catch { /* non-JSON error */ }
      throw new ApiError(
        this.formatError(errData, 'Session expired. Please sign in again.'),
        res.status,
        errData
      );
    }

    const data = await res.json();
    if (!data || typeof data.access !== 'string' || !data.access.trim()) {
      this.clearTokens();
      throw new ApiError('Invalid token refresh response.', 401, data);
    }
    this.setAccessToken(data.access);
    return data.access;
  },
};

function describeDataChange(url, method) {
  const baseUrl = typeof window !== 'undefined' && window.location?.href ? window.location.href : 'http://localhost/';
  const path = new URL(url, baseUrl).pathname;
  const action = method === 'POST' ? 'created' : method === 'DELETE' ? 'deleted' : 'updated';
  const resource = (name, resources) => ({ event: `${name}.${action}`, resources });
  if (/\/students\/promote\//.test(path) || /\/students\/[^/]+\/promote\//.test(path) || /\/promotions\//.test(path)) return { event: 'promotion.completed', resources: ['promotion', 'students', 'classes', 'reports'] };
  if (/\/generate-monthly-invoices\//.test(path) || /\/invoices\//.test(path)) {
    return resource('invoice', ['invoices', 'fee-ledger', 'payments', 'receipts', 'financial-summary', 'dashboard', 'reports']);
  }
  if (/\/monthly-fee-structures\/[^/]+\/(?:activate|deactivate)\//.test(path) || /\/monthly-fee-structures\//.test(path) || /\/fee-structures\//.test(path)) {
    return resource('fee_structure', ['fee-structures', 'fee-ledger', 'financial-summary', 'reports']);
  }
  if (/\/payments\/|\/transactions\//.test(path)) {
    return resource('payment', ['payments', 'receipts', 'invoices', 'fee-ledger', 'financial-summary', 'dashboard', 'reports']);
  }
  if (/\/students\//.test(path)) return resource('student', ['students', 'classes', 'fee-ledger', 'reports', 'dashboard']);
  if (/\/subjects\//.test(path)) return resource('subject', ['subjects', 'examinations', 'reports']);
  if (/\/examinations\//.test(path)) return resource('marks', ['examinations', 'results', 'reports']);
  if (/\/classes\//.test(path)) return resource('class', ['classes', 'students', 'attendance', 'examinations', 'reports']);
  if (/\/attendance\//.test(path)) return resource('attendance', ['attendance', 'reports', 'dashboard']);
  if (/\/(incomes|expenses)\//.test(path)) return resource('finance_entry', ['financial-summary', 'reports', 'dashboard']);
  if (/\/teachers\//.test(path)) return resource('teacher', ['teachers', 'classes']);
  if (/\/users\//.test(path)) return resource('user', ['users']);
  if (/\/settings\//.test(path)) return resource('settings', ['settings', 'dashboard', 'reports']);
  return null;
}

// =========================================================================
// Namespaced API Domain Services
// =========================================================================

export const API = {
  hasToken() {
    return ApiClient.hasToken();
  },
  // --- AUTH ---
  auth: {
    login(email, password) {
      return ApiClient.post(
        '/auth/token/',
        { email, password },
        {
          skipAuth: true,
          headers: {
            'X-Auth-Transport': 'cookie',
            'X-Requested-With': 'XMLHttpRequest',
          },
        }
      );
    },
    refreshToken() {
      return ApiClient.refreshToken();
    },
    verifyToken(token) {
      return ApiClient.post('/auth/token/verify/', { token }, { skipAuth: true });
    },
    getCurrentUser() {
      return ApiClient.get('/auth/me/');
    },
    logout() {
      return ApiClient.post(
        '/auth/logout/',
        {},
        {
          headers: {
            'X-Auth-Transport': 'cookie',
            'X-Requested-With': 'XMLHttpRequest',
          },
        }
      );
    },
    changePassword(currentPassword, newPassword, confirmPassword) {
      return ApiClient.post('/auth/change-password/', {
        currentPassword,
        newPassword,
        confirmPassword,
      });
    },
    requestPasswordReset(email) {
      return ApiClient.post(
        '/auth/password-reset/',
        { email },
        { skipAuth: true }
      );
    },
    confirmPasswordReset(uid, token, newPassword, confirmPassword) {
      return ApiClient.post(
        '/auth/password-reset/confirm/',
        {
          uid,
          token,
          new_password: newPassword,
          confirm_password: confirmPassword,
        },
        { skipAuth: true }
      );
    },
  },

  // --- USERS & RBAC ---
  users: {
    list(params) {
      return ApiClient.get('/users/', params);
    },
    get(id) {
      return ApiClient.get(`/users/${id}/`);
    },
    create(userData) {
      return ApiClient.post('/users/', userData);
    },
    update(id, userData) {
      return ApiClient.patch(`/users/${id}/`, userData);
    },
    delete(id) {
      return ApiClient.delete(`/users/${id}/`);
    },
    resetPassword(id, newPassword) {
      return ApiClient.post(`/users/${id}/reset-password/`, { newPassword });
    },
    savePermissions(id, permissions) {
      return ApiClient.put(`/users/${id}/permissions/`, { permissions });
    },
    applyProfile(id, profile) {
      return ApiClient.post(`/users/${id}/apply-profile/`, { profile });
    },
    me() {
      return ApiClient.get('/users/me/');
    },
  },

  // --- FINANCES & PAYMENTS ---
  finances: {
    // Fee Structures
    feeStructures: {
      list(params) {
        return ApiClient.get('/finances/fee-structures/', params);
      },
      get(id) {
        return ApiClient.get(`/finances/fee-structures/${id}/`);
      },
      create(data) {
        return ApiClient.post('/finances/fee-structures/', data);
      },
      update(id, data) {
        return ApiClient.patch(`/finances/fee-structures/${id}/`, data);
      },
      delete(id) {
        return ApiClient.delete(`/finances/fee-structures/${id}/`);
      },
    },

    monthlyFeeStructures: {
      list(params) {
        return ApiClient.get('/finances/monthly-fee-structures/', params);
      },
      create(data) {
        return ApiClient.post('/finances/monthly-fee-structures/', data);
      },
      update(id, data) {
        return ApiClient.patch(`/finances/monthly-fee-structures/${id}/`, data);
      },
      deactivate(id) {
        return ApiClient.post(`/finances/monthly-fee-structures/${id}/deactivate/`, {});
      },
      activate(id) {
        return ApiClient.post(`/finances/monthly-fee-structures/${id}/activate/`, {});
      },
      generateMonthlyInvoices(month) {
        return ApiClient.post('/finances/monthly-fee-structures/generate-monthly-invoices/', { month });
      },
    },

    // Student Invoices
    invoices: {
      list(params) {
        return ApiClient.get('/finances/invoices/', params);
      },
      get(id) {
        return ApiClient.get(`/finances/invoices/${id}/`);
      },
      create(invoiceData) {
        return ApiClient.post('/finances/invoices/', invoiceData);
      },
      cancel(id, reason = '') {
        return ApiClient.post(`/finances/invoices/${id}/cancel/`, { reason });
      },
    },

    // Payments & Transactions
    payments: {
      list(params) {
        return ApiClient.get('/payments/transactions/', params);
      },
      get(id) {
        return ApiClient.get(`/payments/transactions/${id}/`);
      },
      create(paymentData, idempotencyKey = null) {
        const headers = {};
        if (idempotencyKey) {
          headers['Idempotency-Key'] = idempotencyKey;
        }
        return ApiClient.post('/payments/transactions/', paymentData, { headers });
      },
      reverse(id, reason) {
        return ApiClient.post(`/payments/transactions/${id}/reverse/`, { reason });
      },
      refund(id, amount, reason) {
        return ApiClient.post(`/payments/transactions/${id}/refund/`, { amount, reason });
      },
      receipt(identifier) {
        return ApiClient.get(`/payments/receipt/${identifier}/`);
      },
      ledger(params) {
        return ApiClient.get('/payments/ledger/', params);
      },
    },

    // Incomes
    incomes: {
      list(params) {
        return ApiClient.get('/finances/incomes/', params);
      },
      get(id) {
        return ApiClient.get(`/finances/incomes/${id}/`);
      },
      create(data) {
        return ApiClient.post('/finances/incomes/', data);
      },
      update(id, data) {
        return ApiClient.patch(`/finances/incomes/${id}/`, data);
      },
      delete(id) {
        return ApiClient.delete(`/finances/incomes/${id}/`);
      },
    },

    // Expenses
    expenses: {
      list(params) {
        return ApiClient.get('/finances/expenses/', params);
      },
      get(id) {
        return ApiClient.get(`/finances/expenses/${id}/`);
      },
      create(data) {
        return ApiClient.post('/finances/expenses/', data);
      },
      update(id, data) {
        return ApiClient.patch(`/finances/expenses/${id}/`, data);
      },
      delete(id) {
        return ApiClient.delete(`/finances/expenses/${id}/`);
      },
    },

    // Overview
    overview(params) {
      return ApiClient.get('/finances/overview/', params);
    },
  },

  // --- ACADEMICS ---
  academicYears: {
    list(params) {
      return ApiClient.get('/academic-years/', params);
    },
    current() {
      return ApiClient.get('/academic-years/current/');
    },
    get(id) {
      return ApiClient.get(`/academic-years/${id}/`);
    },
    create(data) {
      return ApiClient.post('/academic-years/', data);
    },
    update(id, data) {
      return ApiClient.patch(`/academic-years/${id}/`, data);
    },
    setCurrent(id) {
      return ApiClient.post(`/academic-years/${id}/set-current/`);
    },
    close(id, data = {}) {
      return ApiClient.post(`/academic-years/${id}/close/`, data);
    },
    delete(id) {
      return ApiClient.delete(`/academic-years/${id}/`);
    },
  },

  classes: {
    list(params) {
      return ApiClient.get('/classes/', params);
    },
    academicYears() {
      return ApiClient.get('/classes/academic-years/');
    },
    get(id) {
      return ApiClient.get(`/classes/${id}/`);
    },
    create(data) {
      return ApiClient.post('/classes/', data);
    },
    update(id, data) {
      return ApiClient.patch(`/classes/${id}/`, data);
    },
    delete(id) {
      return ApiClient.delete(`/classes/${id}/`);
    },
  },

  subjects: {
    list(params) {
      return ApiClient.get('/subjects/', params);
    },
    get(id) {
      return ApiClient.get(`/subjects/${id}/`);
    },
    create(data) {
      return ApiClient.post('/subjects/', data);
    },
    update(id, data) {
      return ApiClient.patch(`/subjects/${id}/`, data);
    },
    delete(id) {
      return ApiClient.delete(`/subjects/${id}/`);
    },
  },

  teachers: {
    list(params) {
      return ApiClient.get('/teachers/', params);
    },
    get(id) {
      return ApiClient.get(`/teachers/${id}/`);
    },
    create(data) {
      return ApiClient.post('/teachers/', data);
    },
    update(id, data) {
      return ApiClient.patch(`/teachers/${id}/`, data);
    },
    delete(id) {
      return ApiClient.delete(`/teachers/${id}/`);
    },
  },

  // --- STUDENTS ---
  students: {
    list(params) {
      return ApiClient.get('/students/', params);
    },
    get(id) {
      return ApiClient.get(`/students/${id}/`);
    },
    create(data) {
      return ApiClient.post('/students/', data);
    },
    update(id, data) {
      return ApiClient.patch(`/students/${id}/`, data);
    },
    delete(id) {
      return ApiClient.delete(`/students/${id}/`);
    },
    promote(payload) {
      return ApiClient.post('/students/promote/', payload);
    },
    promotions() {
      return ApiClient.get('/students/promotions/');
    },
    nextId() {
      return ApiClient.get('/students/next-id/');
    },
  },

  // --- ATTENDANCE ---
  attendance: {
    list(params) {
      return ApiClient.get('/attendance/', params);
    },
    batch(batchData) {
      return ApiClient.post('/attendance/batch/', batchData);
    },
    recordBatch(batchData) {
      return ApiClient.post('/attendance/batch/', batchData);
    },
    update(id, data) {
      return ApiClient.patch(`/attendance/${id}/`, data);
    },
    sessions(params) {
      return ApiClient.get('/attendance/sessions/', params);
    },
  },

  // --- EXAMINATIONS ---
  examinations: {
    list(params) {
      return ApiClient.get('/examinations/', params);
    },
    saveMarks(marksPayload) {
      return ApiClient.post('/examinations/save-marks/', marksPayload);
    },
    historical(params) {
      return ApiClient.get('/examinations/historical/', params);
    },
  },

  // --- SETTINGS ---
  settings: {
    get() {
      return ApiClient.get('/settings/');
    },
    update(data) {
      return ApiClient.patch('/settings/', data);
    },
    patch(data) {
      return ApiClient.patch('/settings/', data);
    },
  },

  // --- DASHBOARD METRICS (Stage 3.9 / DEP-08) ---
  dashboard: {
    metrics(params) {
      return params ? ApiClient.get('/dashboard/metrics/', params) : ApiClient.get('/dashboard/metrics/');
    },
  },
};
