import { ApiClient } from './api.js';
import { Data } from './data.js';

const CHANNEL_NAME = 'alimaama:data-invalidation';
const REFRESH_INTERVAL_MS = 90_000;
const ROUTE_RESOURCES = {
  dashboard: ['dashboard', 'students', 'payments', 'attendance', 'financial-summary', 'reports'],
  students: ['students', 'classes'], classes: ['classes', 'teachers'], subjects: ['subjects'],
  teachers: ['teachers', 'classes'], attendance: ['attendance', 'students', 'classes'],
  'attendance-history': ['attendance', 'students', 'classes'], examinations: ['examinations', 'subjects', 'students', 'classes'],
  results: ['results', 'examinations', 'subjects', 'students', 'classes'], 'marks-history': ['examinations', 'students', 'subjects'],
  promotion: ['promotion', 'students', 'classes', 'examinations'],
  payments: ['fee-structures', 'fee-ledger', 'invoices', 'payments', 'receipts', 'financial-summary'],
  reports: ['reports', 'students', 'payments', 'attendance', 'examinations', 'fee-structures', 'invoices', 'financial-summary'], certificates: ['students'],
  users: ['users'], settings: ['settings'],
  'academic-years': ['academic-years', 'classes'],
  'settings/academic-years': ['academic-years', 'classes'],
};

let router;
let channel;
let interval;
let refreshPromise;
let refreshQueued = false;
let latestResources = new Set();
let observer;
let lastSyncedAt = null;
let mutationRefreshTimer;

function activeRouteIsAffected(resources) {
  const required = ROUTE_RESOURCES[router?.currentRoute] || [];
  return resources.some(resource => required.includes(resource));
}

function hasUnsavedWork() {
  const viewport = document.getElementById('main-content-viewport');
  if (!viewport) return false;
  if (document.getElementById('active-modal-backdrop')) return true;
  return [...viewport.querySelectorAll('input, textarea, select')].some(control => {
    if (control.type === 'checkbox' || control.type === 'radio') return control.checked !== control.defaultChecked;
    if (control.tagName === 'SELECT') {
      const options = [...control.options];
      const selected = options.map((option, index) => option.selected ? index : -1).filter(index => index >= 0);
      let defaults = options.map((option, index) => option.defaultSelected ? index : -1).filter(index => index >= 0);
      // Browsers implicitly select the first option in a single select when no
      // option has a `selected` attribute. That is its default state, not an
      // unsaved user edit.
      if (!control.multiple && defaults.length === 0 && options.length) defaults = [0];
      return selected.length !== defaults.length || selected.some((index, offset) => index !== defaults[offset]);
    }
    return control.value !== control.defaultValue;
  });
}

function setSyncState(state, timestamp = null) {
  const indicator = document.getElementById('sync-status');
  if (!indicator) return;
  const labels = { syncing: 'Syncing…', current: 'Up to date', offline: 'Offline', failed: 'Refresh failed', pending: 'New data available' };
  indicator.textContent = labels[state] || labels.current;
  indicator.dataset.state = state;
  indicator.title = timestamp ? `Last synchronized ${new Date(timestamp).toLocaleTimeString()}` : labels[state];
}

async function synchronize({ render = false, force = false } = {}) {
  if (!ApiClient.hasToken() || !navigator.onLine) {
    if (!navigator.onLine) setSyncState('offline');
    return false;
  }
  if (refreshPromise) {
    refreshQueued = true;
    return refreshPromise;
  }
  if (!force && lastSyncedAt && Date.now() - new Date(lastSyncedAt).getTime() < 15_000) return true;
  setSyncState('syncing');
  refreshPromise = (async () => {
    let ok;
    try {
      const resources = [...latestResources];
      ok = await Data.syncFromBackend(resources.length ? resources : null);
    } catch { ok = false; }
    if (!ok) {
      setSyncState(navigator.onLine ? 'failed' : 'offline');
      return false;
    }
    lastSyncedAt = new Date().toISOString();
    setSyncState('current', lastSyncedAt);
    if (render && !refreshQueued && activeRouteIsAffected([...latestResources])) {
      if (hasUnsavedWork()) setSyncState('pending', lastSyncedAt);
      else {
        router?.refreshCurrentView();
        latestResources.clear();
      }
    }
    return true;
  })();
  try { return await refreshPromise; }
  finally {
    refreshPromise = null;
    if (refreshQueued) {
      refreshQueued = false;
      latestResources = new Set(ROUTE_RESOURCES[router?.currentRoute] || []);
      synchronize({ render: true, force: true });
    }
  }
}

function onChange(change, broadcast = false) {
  if (!change || !Array.isArray(change.resources)) return;
  Data.invalidateSyncResources(change.resources);
  change.resources.forEach(resource => latestResources.add(resource));
  if (broadcast) {
    const message = { resources: change.resources, at: Date.now() };
    if (channel) channel.postMessage(message);
    else localStorage.setItem('alimaama:data-invalidation', JSON.stringify(message));
  }
  window.clearTimeout(mutationRefreshTimer);
  mutationRefreshTimer = window.setTimeout(() => synchronize({ render: true, force: true }), 250);
}

function refreshCurrentRoute(force = false) {
  latestResources = new Set(ROUTE_RESOURCES[router?.currentRoute] || []);
  return synchronize({ render: true, force });
}

export const Synchronization = {
  init(appRouter) {
    router = appRouter;
    window.addEventListener('alimaama:data-change', event => onChange(event.detail, true));
    window.addEventListener('online', () => refreshCurrentRoute(true));
    window.addEventListener('offline', () => setSyncState('offline'));
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') refreshCurrentRoute(true);
    });
    if ('BroadcastChannel' in window) {
      channel = new BroadcastChannel(CHANNEL_NAME);
      channel.addEventListener('message', event => onChange(event.data));
    } else {
      window.addEventListener('storage', event => {
        if (event.key !== 'alimaama:data-invalidation' || !event.newValue) return;
        try { onChange(JSON.parse(event.newValue)); } catch { /* Ignore malformed invalidation. */ }
      });
    }
    observer = new MutationObserver(() => {
      if (document.visibilityState === 'visible' && !hasUnsavedWork() && latestResources.size && activeRouteIsAffected([...latestResources])) {
        setTimeout(() => {
          if (!hasUnsavedWork()) {
            router?.refreshCurrentView();
            latestResources.clear();
            if (lastSyncedAt) setSyncState('current', lastSyncedAt);
          }
        }, 0);
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
    interval = window.setInterval(() => {
      if (document.visibilityState === 'visible' && ['dashboard', 'payments'].includes(router?.currentRoute)) refreshCurrentRoute();
    }, REFRESH_INTERVAL_MS);
  },

  syncNow() { return synchronize(); },
  refreshForRoute(route) {
    latestResources = new Set(ROUTE_RESOURCES[route] || []);
    // Route entry is an explicit user refresh boundary. The 15-second
    // background throttle must not suppress a newly opened module (or its
    // first render after data arrives), especially when leaving the dashboard.
    return synchronize({ render: true, force: true });
  },
  refreshResources(resources, { force = true } = {}) {
    window.clearTimeout(mutationRefreshTimer);
    for (const resource of resources) latestResources.add(resource);
    return synchronize({ render: true, force });
  },
};
