/* Shared helpers: CSRF-aware fetch wrapper, XSS-safe DOM builder, toasts, formatting. */
(function () {
  'use strict';

  const csrfToken = () => {
    const m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.content : '';
  };

  /** fetch() wrapper: sends the CSRF token on unsafe methods, normalises errors. */
  async function api(url, { method = 'GET', body, form } = {}) {
    const opts = {
      method,
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
    };
    if (method !== 'GET') opts.headers['X-CSRFToken'] = csrfToken();
    if (form) {
      opts.body = form;                       // multipart: browser sets the boundary header itself
    } else if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    let data = null;
    try { data = await res.json(); } catch (_) { /* non-JSON response */ }
    if (res.status === 401 && data && data.redirect) { window.location.href = data.redirect; }
    if (!res.ok || (data && data.ok === false)) {
      const err = new Error((data && data.error) || `Request failed (${res.status})`);
      err.status = res.status;
      err.errors = (data && data.errors) || {};
      throw err;
    }
    return data;
  }

  /**
   * h('tr', {class:'x', onclick: fn}, 'text', childNode)
   * Text is always inserted via createTextNode, so user-supplied strings can never become markup (XSS-safe).
   */
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (k === 'class') el.className = v;
      else if (k === 'dataset') Object.assign(el.dataset, v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const c of children.flat()) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  function toast(message, type = 'success') {
    const box = document.getElementById('toasts');
    if (!box) return;
    const colour = { success: 'text-bg-success', error: 'text-bg-danger', warning: 'text-bg-warning' }[type] || 'text-bg-secondary';
    const el = h('div', { class: `toast align-items-center border-0 ${colour}`, role: 'status' },
      h('div', { class: 'd-flex' },
        h('div', { class: 'toast-body' }, message),
        h('button', { type: 'button', class: 'btn-close btn-close-white me-2 m-auto', 'data-bs-dismiss': 'toast', 'aria-label': 'Close' })));
    box.append(el);
    const t = new bootstrap.Toast(el, { delay: 4000 });
    el.addEventListener('hidden.bs.toast', () => el.remove());
    t.show();
  }

  const debounce = (fn, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
  const fmtDate = (iso) => new Date(iso + 'T00:00:00').toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
  const fmtTime = (iso) => iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '-';
  const fmtDateTime = (iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });

  const STATUS_BADGE = { pending: 'text-bg-warning', approved: 'text-bg-success', rejected: 'text-bg-danger' };
  const RISK_BADGE = { high: 'text-bg-danger', medium: 'text-bg-warning', low: 'text-bg-success', completed: 'text-bg-primary' };
  const badge = (map, key, label) => h('span', { class: `badge ${map[key] || 'text-bg-secondary'}` }, label || key);

  function retryable(id, load, title) {
    const status = document.getElementById(id);
    let request = 0;
    return async function refresh() {
      const version = ++request;
      try {
        await load(() => version === request);
        if (version === request) status.replaceChildren();
        return version === request;
      } catch (error) {
        if (version !== request) return false;
        const retry = h('button', { type: 'button', class: 'btn btn-sm btn-outline-danger' }, 'Retry');
        retry.addEventListener('click', async () => {
          retry.disabled = true;
          await refresh();
        });
        status.replaceChildren(h('div', { class: 'alert alert-danger d-flex flex-wrap align-items-center gap-2', role: 'alert' },
          h('div', { class: 'flex-grow-1' }, h('strong', {}, title), h('div', { class: 'small' }, error.message)), retry));
        return false;
      }
    };
  }

  /** Runs `work`, disabling `btn` meanwhile; surfaces errors as toasts. */
  async function busy(btn, work) {
    if (btn) btn.disabled = true;
    try { return await work(); }
    catch (e) { toast(e.message, 'error'); }
    finally { if (btn) btn.disabled = false; }
  }

  /** Bootstrap-style client-side validation with instant visual feedback. */
  function validateForm(form) {
    form.classList.add('was-validated');
    return form.checkValidity();
  }

  window.OJT = { api, h, toast, debounce, fmtDate, fmtTime, fmtDateTime, badge, busy, retryable, validateForm, STATUS_BADGE, RISK_BADGE };
})();


/* Sidebar toggle: collapses/expands the fixed sidebar on desktop (remembered); on mobile Bootstrap's offcanvas handles it. */
(function () {
  'use strict';
  const btn = document.getElementById('appMenuToggle');
  if (!btn) return;
  const root = document.documentElement;
  const desktop = window.matchMedia('(min-width: 992px)');
  const sync = () => btn.setAttribute('aria-expanded', desktop.matches ? String(!root.classList.contains('sidebar-collapsed')) : 'false');
  const drawer = document.getElementById('appSidebar');
  btn.addEventListener('click', () => {
    if (!desktop.matches) {                     // below lg: open/close the offcanvas drawer
      if (drawer && window.bootstrap) bootstrap.Offcanvas.getOrCreateInstance(drawer).toggle();
      return;
    }
    const collapsed = root.classList.toggle('sidebar-collapsed');
    try { localStorage.setItem('sidebarCollapsed', collapsed ? '1' : '0'); } catch (_) { /* storage unavailable */ }
    sync();
  });
  desktop.addEventListener('change', sync);
  if (drawer) {
    drawer.addEventListener('shown.bs.offcanvas', () => btn.setAttribute('aria-expanded', 'true'));
    drawer.addEventListener('hidden.bs.offcanvas', () => btn.setAttribute('aria-expanded', 'false'));
  }
  sync();
})();
