/* Student dashboard. Every data interaction uses fetch() - no full page reloads. */
(function () {
  'use strict';
  const root = document.getElementById('student-app');
  if (!root || !document.getElementById('logs-body')) return;
  const { api, h, toast, debounce, fmtDate, fmtTime, fmtDateTime, badge, busy, validateForm, STATUS_BADGE, RISK_BADGE } = window.OJT;
  const $ = (id) => document.getElementById(id);
  let chart = null, timer = null, openLog = null, editId = null, deleteId = null, maxUploadMb = 5;

  // ------------------------------------------------------------------ summary + clock
  async function loadSummary() {
    const d = await api('/api/student/summary/');
    const s = d.summary;
    $('pct-text').textContent = `${s.percent}%`;
    $('bar-approved').style.width = `${s.percent}%`;
    $('bar-pending').style.width = `${Math.max(0, +(s.projected - s.percent).toFixed(1))}%`;
    $('st-approved').textContent = s.approved.toFixed(1);
    $('st-pending').textContent = s.pending.toFixed(1);
    $('st-remaining').textContent = s.remaining.toFixed(1);
    $('st-days').textContent = s.days_left;
    const rb = $('risk-badge');
    rb.className = `badge ${RISK_BADGE[s.risk] || 'text-bg-secondary'}`;
    rb.textContent = s.risk === 'completed' ? 'Completed' : `${s.risk[0].toUpperCase()}${s.risk.slice(1)} risk`;
    renderClock(d);
  }

  function renderClock(d) {
    const idle = $('clock-idle'), open = $('clock-open'), done = $('clock-done'), warn = $('clock-warning');
    [idle, open, done, warn].forEach((el) => el.classList.add('d-none'));
    clearInterval(timer);
    openLog = d.open_log;
    if (openLog) {
      open.classList.remove('d-none');
      $('since').textContent = `Clocked in ${fmtDateTime(openLog.clock_in)}`;
      if (openLog.date !== d.today_date) {
        warn.textContent = `This log is from ${fmtDate(openLog.date)}. Clock out to close it.`;
        warn.classList.remove('d-none');
      }
      const tick = () => {
        const secs = Math.max(0, Math.floor((Date.now() - new Date(openLog.clock_in).getTime()) / 1000));
        const p = (n) => String(n).padStart(2, '0');
        $('timer').textContent = `${p(Math.floor(secs / 3600))}:${p(Math.floor((secs % 3600) / 60))}:${p(secs % 60)}`;
      };
      tick(); timer = setInterval(tick, 1000);
    } else if (d.today && d.today.clock_out) {
      done.classList.remove('d-none');
      $('done-text').textContent = `Day complete: ${d.today.hours.toFixed(2)} h logged (${d.today.status}).`;
    } else {
      idle.classList.remove('d-none');
    }
  }

  $('btn-clock-in').addEventListener('click', (e) => busy(e.currentTarget, async () => {
    await api('/api/student/clock-in/', { method: 'POST', body: {} });
    toast('Clocked in. Have a productive day!');
    await refreshAll();
  }));

  $('clock-out-form').addEventListener('submit', (e) => {
    e.preventDefault();
    if (!validateForm(e.target)) return;
    busy(e.target.querySelector('button'), async () => {
      await api('/api/student/clock-out/', { method: 'POST', body: { tasks: $('tasks').value } });
      $('tasks').value = '';
      e.target.classList.remove('was-validated');
      toast('Clocked out. Your log was sent for review.');
      await refreshAll();
    });
  });

  // ------------------------------------------------------------------ chart
  async function loadChart() {
    const { chart: c } = await api('/api/student/chart/');
    const datasets = [
      { label: 'Approved', data: c.approved, backgroundColor: '#14532d' },
      { label: 'Pending', data: c.pending, backgroundColor: '#f59e0b' },
      { label: 'Rejected', data: c.rejected, backgroundColor: '#dc2626' },
    ];
    if (chart) { chart.data.labels = c.labels; chart.data.datasets.forEach((ds, i) => { ds.data = datasets[i].data; }); chart.update(); return; }
    chart = new Chart($('hours-chart'), {
      type: 'bar',
      data: { labels: c.labels, datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        scales: { x: { stacked: true, ticks: { maxRotation: 0, autoSkip: true } }, y: { stacked: true, beginAtZero: true, title: { display: true, text: 'Hours' } } },
        plugins: { legend: { position: 'bottom' } },
      },
    });
  }

  // ------------------------------------------------------------------ logs table
  async function loadLogs() {
    const params = new URLSearchParams({ status: $('f-status').value, q: $('f-search').value.trim() });
    const { logs } = await api(`/api/student/logs/?${params}`);
    const body = $('logs-body');
    body.replaceChildren();
    if (!logs.length) {
      body.append(h('tr', {}, h('td', { colspan: 7, class: 'text-center text-muted py-4' }, 'No logs found.')));
      return;
    }
    logs.forEach((l) => body.append(logRow(l)));
  }

  function logRow(l) {
    const actions = h('td', { class: 'text-end text-nowrap' });
    if (l.editable) actions.append(h('button', { class: 'btn btn-sm btn-outline-secondary me-1', title: 'Edit tasks', 'aria-label': 'Edit log', onclick: () => openEdit(l) }, h('i', { class: 'bi bi-pencil' })));
    if (l.deletable) actions.append(h('button', { class: 'btn btn-sm btn-outline-danger', title: 'Delete', 'aria-label': 'Delete log', onclick: () => openDelete(l.id) }, h('i', { class: 'bi bi-trash3' })));
    const tasks = h('td', { class: 'task-cell' }, l.tasks || (l.clock_out ? '' : 'Still clocked in...'));
    if (l.remarks) tasks.append(h('div', { class: 'small text-danger mt-1' }, h('i', { class: 'bi bi-chat-left-text me-1' }), `Advisor: ${l.remarks}`));
    return h('tr', { dataset: { id: l.id } },
      h('td', { class: 'text-nowrap' }, fmtDate(l.date)), h('td', {}, fmtTime(l.clock_in)), h('td', {}, fmtTime(l.clock_out)),
      h('td', {}, l.clock_out ? l.hours.toFixed(2) : '-'), tasks, h('td', {}, badge(STATUS_BADGE, l.status)), actions);
  }

  const editModal = new bootstrap.Modal($('editModal'));
  const deleteModal = new bootstrap.Modal($('deleteModal'));

  function openEdit(l) { editId = l.id; $('edit-tasks').value = l.tasks; $('edit-form').classList.remove('was-validated'); editModal.show(); }
  $('edit-form').addEventListener('submit', (e) => {
    e.preventDefault();
    if (!validateForm(e.target)) return;
    busy(e.target.querySelector('[type=submit]'), async () => {
      await api(`/api/student/logs/${editId}/`, { method: 'PATCH', body: { tasks: $('edit-tasks').value } });
      editModal.hide(); toast('Log updated and re-submitted for review.');
      await refreshAll();
    });
  });

  function openDelete(id) { deleteId = id; deleteModal.show(); }
  $('confirm-delete').addEventListener('click', (e) => busy(e.currentTarget, async () => {
    await api(`/api/student/logs/${deleteId}/`, { method: 'DELETE' });
    deleteModal.hide();
    const row = document.querySelector(`#logs-body tr[data-id="${deleteId}"]`);     // inline row removal, no reload
    if (row) row.remove();
    toast('Log deleted.');
    await Promise.all([loadSummary(), loadChart()]);
  }));

  const reloadLogs = debounce(() => loadLogs().catch((e) => toast(e.message, 'error')), 300);
  $('f-status').addEventListener('change', reloadLogs);
  $('f-search').addEventListener('input', reloadLogs);

  // ------------------------------------------------------------------ weekly reports
  async function loadMilestones() {
    const d = await api('/api/student/milestones/');
    maxUploadMb = d.max_upload_mb;
    const box = $('milestones');
    box.replaceChildren();
    if (!d.milestones.length) { box.append(h('div', { class: 'col-12 text-muted' }, 'Your advisor has not published any milestones yet.')); return; }
    d.milestones.forEach((m) => box.append(milestoneCard(m)));
  }

  function milestoneCard(m) {
    const s = m.submission;
    const state = s ? (s.graded ? 'graded' : 'submitted') : (m.overdue ? 'overdue' : '');
    const statusLine = s
      ? (s.graded
          ? h('div', {}, badge({ g: 'text-bg-success' }, 'g', `Graded ${s.score}/${s.max_score}`), s.feedback ? h('p', { class: 'small mt-2 mb-0' }, `"${s.feedback}"`) : null)
          : h('div', {}, badge({ p: 'text-bg-warning' }, 'p', 'Awaiting grade'), s.late ? h('span', { class: 'badge text-bg-danger ms-1' }, 'Late') : null))
      : h('div', {}, badge({ n: m.overdue ? 'text-bg-danger' : 'text-bg-secondary' }, 'n', m.overdue ? 'Overdue' : 'Not submitted'));

    const body = h('div', { class: 'card-body' },
      h('div', { class: 'd-flex justify-content-between' }, h('h3', { class: 'h6 mb-1' }, `Week ${m.week}: ${m.title}`), h('span', { class: 'small text-muted' }, `Due ${fmtDate(m.due_date)}`)),
      m.description ? h('p', { class: 'small text-muted' }, m.description) : null,
      statusLine);

    if (s) body.append(h('a', { class: 'small d-inline-block mt-2', href: s.download_url }, h('i', { class: 'bi bi-download me-1' }), `${s.name} (${s.size_kb} KB)`));

    if (!(s && s.graded)) {
      const input = h('input', { type: 'file', class: 'form-control form-control-sm', accept: 'application/pdf,.pdf', 'aria-label': `PDF for ${m.title}` });
      const btn = h('button', { class: 'btn btn-sm btn-gold', type: 'button' }, h('i', { class: 'bi bi-upload me-1' }), s ? 'Replace' : 'Upload');
      btn.addEventListener('click', () => uploadReport(m, input, btn));
      body.append(h('div', { class: 'input-group mt-3' }, input, btn));
    }
    return h('div', { class: 'col-md-6 col-xl-4' }, h('div', { class: `card h-100 milestone-card ${state}` }, body));
  }

  function uploadReport(m, input, btn) {
    const f = input.files[0];
    if (!f) { toast('Choose a PDF file first.', 'warning'); return; }
    // client-side pre-checks (the server re-validates size, MIME type and file signature)
    if (!/\.pdf$/i.test(f.name) || f.type !== 'application/pdf') { toast('Only PDF files are allowed.', 'error'); return; }
    if (f.size > maxUploadMb * 1024 * 1024) { toast(`File is larger than ${maxUploadMb} MB.`, 'error'); return; }
    busy(btn, async () => {
      const form = new FormData();
      form.append('milestone_id', m.id);
      form.append('file', f);
      await api('/api/student/submissions/', { method: 'POST', form });
      toast('Report uploaded.');
      await loadMilestones();
    });
  }

  // ------------------------------------------------------------------ boot
  async function refreshAll() {
    await Promise.all([loadSummary(), loadChart(), loadLogs(), loadMilestones()]);
  }
  refreshAll().catch((e) => toast(e.message, 'error'));
})();
