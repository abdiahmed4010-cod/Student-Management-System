/**
 * AL-IMAAMA - Master Application Initialization
 * Coordinates storage initialization, session restoration, router lifecycle, and DOM mount.
 */

import { Storage } from './storage.js';
import { Router } from './router.js';
import { Auth } from './auth.js';
import { Data } from './data.js';
import { API } from './api.js';
import { Synchronization } from './synchronization.js';

document.addEventListener('DOMContentLoaded', async () => {
  // 1. Initialize empty LocalStorage collections and institutional defaults (no demo seeding)
  Storage.init();

  // 2. If session metadata exists after page reload, restore in-memory access token via HttpOnly cookie
  if (Auth.isAuthenticated()) {
    try {
      const restored = API.hasToken() ? true : await Auth.restoreSession();
      if (restored && Auth.isAuthenticated()) {
        await Auth.refreshCurrentUser();
        await Data.syncFromBackend();
      }
    } catch (e) {
      console.warn('Initial session sync warning:', e);
    }
  }

  // 3. Initialize Single-Page Router
  Synchronization.init(Router);
  Router.init();
});
