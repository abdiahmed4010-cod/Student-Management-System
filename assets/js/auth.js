/**
 * AL-IMAAMA - Authentication Module (Stage 3.8)
 *
 * Connects frontend authentication flow with Django REST SimpleJWT backend:
 * - Real JWT token acquisition (/api/v1/auth/token/).
 * - JWT token storage and management in ApiClient.
 * - Current user profile and effective permissions sync (/api/v1/auth/me/).
 * - Secure logout with refresh token blacklisting (/api/v1/auth/logout/).
 * - Password recovery integration.
 * - Backend-authoritative authentication with fail-closed profile validation.
 *
 * Authoritative Specifications:
 * - documentation/phase-1/FRONTEND_API_MAPPING.md (Section 2.1)
 * - documentation/phase-2/DJANGO_MODEL_SPECIFICATIONS.md (Section 2.1)
 */

import { ApiClient, API, ApiError } from './api.js';
import { Storage } from './storage.js';
import { Data } from './data.js';

const VALID_ROLES = new Set(['ADMIN', 'TEACHER']);

function buildValidatedSessionUser(userObj, fallbackEmail = '') {
  if (!userObj || typeof userObj !== 'object') return null;
  const role = userObj.role;
  if (!VALID_ROLES.has(role)) return null;
  if (!userObj.id) return null;
  if (userObj.is_active === false || userObj.status === 'Deactivated') return null;
  const isSuperuser = role === 'ADMIN' && Boolean(userObj.is_superuser);
  const rawPerms = userObj.effective_permissions ?? userObj.permissions;
  const permissions = rawPerms && typeof rawPerms === 'object' ? rawPerms : {};

  return {
    id: userObj.id,
    fullName: userObj.fullName || userObj.full_name || fallbackEmail,
    email: userObj.email || fallbackEmail,
    role,
    status: userObj.status || 'Active',
    is_superuser: isSuperuser,
    teacherId: userObj.teacherId || (userObj.teacher ? (userObj.teacher.id || String(userObj.teacher)) : ''),
    permissions,
    loginAt: new Date().toISOString(),
  };
}

export const Auth = {
  clearLocalSession() {
    ApiClient.clearTokens();
    Storage.remove(Storage.KEYS.SESSION);
    Data.clearFinancialCache();
    Data.clearAcademicYearCache();
    Data.clearAcademicCache();
  },

  getCurrentUser() {
    const session = Storage.get(Storage.KEYS.SESSION, null);
    if (!session || !VALID_ROLES.has(session.role)) return null;

    // Attach enriched teacher details if user is a teacher
    if (session.role === 'TEACHER') {
      const teacher =
        session.teacherDetails ||
        (session.email ? Data.getTeacherByEmail(session.email) : null) ||
        (session.teacherId ? Data.getTeacherById(session.teacherId) : null);
      session.teacherDetails = teacher || null;
    }
    return session;
  },

  isAuthenticated() {
    return !!this.getCurrentUser();
  },

  async login(email, password, rememberMe = false) {
    const cleanEmail = (email || '').trim().toLowerCase();
    const cleanPass = (password || '').trim();

    if (!cleanEmail || !cleanPass) {
      return { success: false, error: 'Please enter both email and password.' };
    }

    try {
      // 1. Attempt Real Backend JWT Authentication (refresh token stored in HttpOnly cookie)
      const tokenData = await API.auth.login(cleanEmail, cleanPass);
      if (!tokenData || typeof tokenData.access !== 'string' || !tokenData.access.trim()) {
        this.clearLocalSession();
        return {
          success: false,
          error: 'Authentication failed: invalid credential response from server.',
        };
      }

      // Hold short-lived access token strictly in memory (never write refresh/access to localStorage)
      ApiClient.setAccessToken(tokenData.access);

      // Extract & verify authoritative user profile (fail closed — NEVER default missing profile to ADMIN)
      let userObj = tokenData.user;
      if (!userObj) {
        try {
          userObj = await API.auth.getCurrentUser();
        } catch {
          userObj = null;
        }
      }

      const sessionData = buildValidatedSessionUser(userObj, cleanEmail);
      if (!sessionData) {
        this.clearLocalSession();
        return {
          success: false,
          error: 'Unable to verify your account profile or role. Please contact an administrator.',
        };
      }

      // Clear any previous user's cached financial, academic-year & academic data before establishing the new session
      Data.clearFinancialCache();
      Data.clearAcademicYearCache();
      Data.clearAcademicCache();
      Storage.set(Storage.KEYS.SESSION, sessionData);

      if (rememberMe) {
        localStorage.setItem('alimaama_remembered_email', cleanEmail);
      } else {
        localStorage.removeItem('alimaama_remembered_email');
      }

      return { success: true, user: sessionData };
    } catch (apiErr) {
      this.clearLocalSession();
      // Backend authentication is strictly authoritative; offline password fallback is prohibited.
      if (apiErr.status === 0) {
        return {
          success: false,
          error: 'Unable to reach the AL-IMAAMA backend server. Please verify your connection or ensure backend services are operational.',
        };
      }

      return {
        success: false,
        error: apiErr.message || 'Invalid credentials. Check email and password.',
      };
    }
  },

  async restoreSession() {
    if (!this.isAuthenticated()) return false;
    if (API.hasToken()) return true;
    try {
      await ApiClient.refreshToken();
      const user = await this.refreshCurrentUser();
      return !!user;
    } catch {
      this.clearLocalSession();
      return false;
    }
  },

  async logout() {
    let serverRevoked = false;
    let warning = null;
    try {
      const res = await API.auth.logout();
      serverRevoked = Boolean(res && res.success !== false && res.revoked !== false);
      if (!serverRevoked) {
        warning = (res && res.detail) || 'Local session cleared, but server token revocation could not be confirmed.';
      }
    } catch (err) {
      serverRevoked = false;
      warning = err?.message || 'Local session cleared, but server token revocation failed.';
    } finally {
      this.clearLocalSession();
    }
    return { success: true, serverRevoked, warning };
  },

  async refreshCurrentUser() {
    try {
      const user = await API.auth.getCurrentUser();
      const validated = buildValidatedSessionUser(user);
      if (!validated) {
        this.clearLocalSession();
        return null;
      }
      const session = Storage.get(Storage.KEYS.SESSION, {}) || {};
      const updated = {
        ...session,
        ...validated,
        loginAt: session.loginAt || validated.loginAt,
      };
      Storage.set(Storage.KEYS.SESSION, updated);
      Data.pruneUnauthorizedFinancialCache(updated);
      Data.pruneUnauthorizedAcademicYearCache(updated);
      return updated;
    } catch (err) {
      if (err && (err.status === 401 || err.status === 403)) {
        this.clearLocalSession();
        return null;
      }
      // Retain existing validated session only on transient network failure
      return this.getCurrentUser();
    }
  },

  getRememberedEmail() {
    return (
      localStorage.getItem('alimaama_remembered_email') ||
      localStorage.getItem('studently_remembered_email') ||
      ''
    );
  },

  async changePassword(currentPassword, newPassword, confirmPassword) {
    const cur = String(currentPassword || '');
    const next = String(newPassword || '');
    const conf = confirmPassword !== undefined ? String(confirmPassword) : next;

    if (!cur) {
      return { success: false, error: 'Current password is required.' };
    }
    if (!next || next.length < 8) {
      return { success: false, error: 'New password must be at least 8 characters long.' };
    }
    if (next !== conf) {
      return { success: false, error: 'New password and confirmation do not match.' };
    }
    if (cur === next) {
      return { success: false, error: 'New password must be different from the current password.' };
    }
    if (!API.hasToken()) {
      return { success: false, error: 'A backend login session is required to change your password. Please sign in again.' };
    }

    try {
      const res = await API.auth.changePassword(cur, next, conf);
      return {
        success: true,
        message: res?.detail || 'Your password has been updated successfully.',
      };
    } catch (err) {
      return {
        success: false,
        error: err?.message || 'Unable to update password. Please verify your current password and try again.',
      };
    }
  },

  async requestPasswordReset(email) {
    const cleanEmail = String(email || '').trim().toLowerCase();
    if (!cleanEmail) {
      return { success: false, error: 'Please enter your email address.' };
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      return { success: false, error: 'Please enter a valid email address.' };
    }

    try {
      const res = await API.auth.requestPasswordReset(cleanEmail);
      return {
        success: true,
        message:
          res?.detail ||
          'If an eligible account exists for this email, password reset instructions will be sent.',
      };
    } catch (err) {
      if (err?.status === 0) {
        return {
          success: false,
          error:
            'Unable to reach the AL-IMAAMA backend server. Please verify your connection and try again.',
        };
      }
      return {
        success: false,
        status: err?.status || 0,
        error:
          err?.message ||
          'Unable to process your password reset request right now. Please try again later.',
      };
    }
  },

  async confirmPasswordReset(uid, token, newPassword, confirmPassword) {
    const cleanUid = String(uid || '').trim();
    const cleanToken = String(token || '').trim();
    const next = String(newPassword || '');
    const conf = confirmPassword !== undefined ? String(confirmPassword) : '';

    if (!cleanUid || !cleanToken) {
      return {
        success: false,
        invalidLink: true,
        error: 'This password reset link is invalid or has expired. Please request a new password reset.',
      };
    }
    if (!next || next.length < 8) {
      return { success: false, error: 'New password must be at least 8 characters long.' };
    }
    if (next !== conf) {
      return { success: false, error: 'New password and confirmation do not match.' };
    }

    try {
      const res = await API.auth.confirmPasswordReset(cleanUid, cleanToken, next, conf);
      this.clearLocalSession();
      return {
        success: true,
        message:
          res?.detail ||
          'Your password has been reset successfully. You can now sign in with your new password.',
      };
    } catch (err) {
      if (err?.status === 0) {
        return {
          success: false,
          error:
            'Unable to reach the AL-IMAAMA backend server. Please verify your connection and try again.',
        };
      }
      return {
        success: false,
        status: err?.status || 0,
        error:
          err?.message ||
          'Unable to reset your password. The link may be invalid or expired.',
      };
    }
  },

  async resetPassword(uid, token, newPassword, confirmPassword) {
    return this.confirmPasswordReset(uid, token, newPassword, confirmPassword);
  },
};

ApiClient.setAuthFailureHandler(() => Auth.clearLocalSession());
