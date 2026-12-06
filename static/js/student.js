/* Student dashboard. Every data interaction uses fetch() - no full page reloads. */
(function () {
  'use strict';
  const root = document.getElementById('student-app');
  if (!root || !document.getElementById('logs-body')) return;
  const { api, h, toast, debounce, fmtDate, fmtTime, fmtDateTime, badge, busy, retryable, validateForm, STATUS_BADGE, RISK_BADGE } = window.OJT;
  const $ = (id) => document.getElementById(id);
  let chart = null, timer = null, openLog = null, editId = null, deleteId = null, maxUploadMb = 5;

  let attentionLogsReady = false;
  let attentionReportsReady = false;

  // ------------------------------------------------------------------ summary + clock
  const loadSummary = retryable('attendance-error', async (isCurrent) => {
    const d = await api('/api/student/summary/');
    if (!isCurrent()) return;
    const s = d.summary;
    $('pct-text').textContent = `${s.percent}%`;
    $('bar-approved').closest('.progress').setAttribute('aria-valuenow', s.percent);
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
  }, 'Could not load attendance.');

  function renderClock(d) {
    const idle = $('clock-idle'), open = $('clock-open'), done = $('clock-done'), warn = $('clock-warning');
    [idle, open, done, warn].forEach((el) => el.classList.add('d-none'));
    clearInterval(timer);
    openLog = d.open_log;
    if (openLog) {
      $('open-log-correction').href = openLog.correction_url;
      open.classList.remove('d-none');
      $('since').textContent = `Clocked in ${fmtDateTime(openLog.clock_in)}`;
      if (openLog.date !== d.today_date) {
        warn.textContent = `This log is from ${fmtDate(openLog.date)}. If your shift already ended, request a time correction with your actual clock-out.`;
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
  const loadChart = retryable('student-chart-error', async (isCurrent) => {
    const { chart: c } = await api('/api/student/chart/');
    if (!isCurrent()) return;
    const datasets = [
      { label: 'Approved', data: c.approved, backgroundColor: '#137659' },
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
  }, 'Could not load your hours chart.');

  // ------------------------------------------------------------------ logs table
  const loadLogs = retryable('student-logs-error', async (isCurrent) => {
    const params = new URLSearchParams({ status: $('f-status').value, q: $('f-search').value.trim() });
    const { logs } = await api(`/api/student/logs/?${params}`);
    if (!isCurrent()) return;
    const body = $('logs-body');
    body.replaceChildren();
    if (!logs.length) {
      body.append(h('tr', {}, h('td', { colspan: 7, class: 'text-center text-muted py-4' }, 'No logs found.')));
      return;
    }
    logs.forEach((l) => body.append(logRow(l)));
  }, 'Could not load daily logs.');

  function logRow(l) {
    const actions = h('td', { class: 'text-end text-nowrap' },
      h('a', { class: 'btn btn-sm btn-outline-gold me-1', href: l.correction_url, title: 'Request time correction', 'aria-label': 'Request time correction' },
        h('i', { class: 'bi bi-clock-history', 'aria-hidden': 'true' })));
    if (l.editable) {
      const label = l.status === 'rejected' ? 'Revise log' : 'Edit log';
      actions.append(h('button', { class: 'btn btn-sm btn-outline-secondary me-1', title: label, 'aria-label': label, onclick: () => openEdit(l) },
        h('i', { class: 'bi bi-pencil', 'aria-hidden': 'true' })));
    }
    if (l.deletable) actions.append(h('button', { class: 'btn btn-sm btn-outline-danger', title: 'Delete', 'aria-label': 'Delete log', onclick: () => openDelete(l.id) }, h('i', { class: 'bi bi-trash3' })));
    const tasks = h('td', { class: 'task-cell', 'data-label': 'Tasks' }, l.tasks || (l.clock_out ? '' : 'Still clocked in...'));
    if (l.remarks) tasks.append(h('div', { class: 'small text-danger mt-1' }, h('i', { class: 'bi bi-chat-left-text me-1' }), `Advisor: ${l.remarks}`));
    return h('tr', { dataset: { id: l.id } },
      h('td', { class: 'text-nowrap' }, fmtDate(l.date)), h('td', { 'data-label': 'Clock in' }, fmtTime(l.clock_in)), h('td', { 'data-label': 'Clock out' }, fmtTime(l.clock_out)),
      h('td', { 'data-label': 'Hours' }, l.clock_out ? l.hours.toFixed(2) : '-'), tasks, h('td', { 'data-label': 'Status' }, badge(STATUS_BADGE, l.status)), actions);
  }

  const editModal = new bootstrap.Modal($('editModal'));
  const deleteModal = new bootstrap.Modal($('deleteModal'));

  function openEdit(l) {
    editId = l.id;
    $('edit-title').textContent = l.status === 'rejected' ? 'Revise rejected log' : 'Edit task log';
    $('edit-remarks').textContent = l.remarks;
    $('edit-remarks').hidden = !l.remarks;
    $('edit-error').hidden = true;
    $('edit-tasks').value = l.tasks;
    $('edit-form').classList.remove('was-validated');
    editModal.show();
  }
  $('edit-form').addEventListener('submit', (e) => {
    e.preventDefault();
    if (!validateForm(e.target)) return;
    busy(e.target.querySelector('[type=submit]'), async () => {
      const error = $('edit-error');
      error.hidden = true;
      try {
        await api(`/api/student/logs/${editId}/`, { method: 'PATCH', body: { tasks: $('edit-tasks').value } });
      } catch (e) {
        error.textContent = e.message;
        error.hidden = false;
        return;
      }
      editModal.hide(); toast('Log updated and re-submitted for review.');
      await refreshAll();
    });
  });

  function openDelete(id) { deleteId = id; deleteModal.show(); }
  $('confirm-delete').addEventListener('click', (e) => busy(e.currentTarget, async () => {
    await api(`/api/student/logs/${deleteId}/`, { method: 'DELETE' });
    deleteModal.hide();
    toast('Log deleted.');
    await refreshAll();
  }));

  const reloadLogs = debounce(loadLogs);
  $('f-status').addEventListener('change', loadLogs);
  $('f-search').addEventListener('input', reloadLogs);

  // ------------------------------------------------------------------ weekly reports
  const loadMilestones = retryable('student-reports-error', async (isCurrent) => {
    const d = await api('/api/student/milestones/');
    if (!isCurrent()) return;
    attentionReportsReady = true;
    renderReportAttention(d.milestones);
    updateAttentionStatus();
    maxUploadMb = d.max_upload_mb;
    const count = d.milestones.filter((milestone) => milestone.reminder).length;
    $('student-reminder-count').textContent = count;
    $('student-reminder-count').hidden = !count;
    const box = $('milestones');
    box.replaceChildren();
    if (!d.milestones.length) { box.append(h('div', { class: 'col-12 text-muted' }, 'Your advisor has not published any milestones yet.')); return; }
    d.milestones.forEach((m) => box.append(milestoneCard(m)));
  }, 'Could not load weekly reports.');

  function milestoneCard(m) {
    const s = m.submission;
    const state = s ? (s.graded ? 'graded' : 'submitted') : (m.overdue ? 'overdue' : '');
    const statusLine = s
      ? (s.graded
          ? h('div', {}, badge({ g: 'text-bg-success' }, 'g', `Graded ${s.score}/${s.max_score}`), s.feedback ? h('p', { class: 'small mt-2 mb-0' }, `"${s.feedback}"`) : null)
          : h('div', {}, badge({ p: 'text-bg-warning' }, 'p', 'Awaiting grade'), s.late ? h('span', { class: 'badge text-bg-danger ms-1' }, 'Late') : null))
      : h('div', {}, badge({ n: m.overdue ? 'text-bg-danger' : 'text-bg-secondary' }, 'n', m.overdue ? 'Overdue' : 'Not submitted'));

    const body = h('div', { class: 'card-body' },
      h('div', { class: 'd-flex flex-wrap justify-content-between gap-2' }, h('h3', { class: 'h6 mb-1' }, `Week ${m.week}: ${m.title}`), h('span', { class: 'small text-muted' }, `Due ${fmtDate(m.due_date)}`)),
      m.description ? h('p', { class: 'small text-muted' }, m.description) : null,
      statusLine);

    if (s) body.append(h('a', { class: 'small d-inline-block mt-2', href: s.download_url }, h('i', { class: 'bi bi-download me-1' }), `${s.name} (${s.size_kb} KB)`));

    if (!(s && s.graded)) {
      const input = h('input', { type: 'file', id: `report-file-${m.id}`, class: 'form-control form-control-sm', accept: 'application/pdf,.pdf', 'aria-label': `PDF for ${m.title}` });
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

  const loadAttentionLogs = retryable('attention-error', async (isCurrent) => {
    const { logs } = await api('/api/student/logs/?status=rejected&limit=3');
    if (!isCurrent()) return;
    $('attention-logs').replaceChildren(...logs.filter((log) => log.editable).map((log) =>
      attentionItem(fmtDate(log.date), log.remarks || 'Your advisor requested a revision.', 'Fix log', () => openEdit(log))));
    attentionLogsReady = true;
    updateAttentionStatus();
  }, 'Could not load rejected logs.');

  function renderReportAttention(milestones) {
    const reports = milestones.filter((m) => !m.submission)
      .sort((a, b) => a.due_date.localeCompare(b.due_date)).slice(0, 3);
    $('attention-reports').replaceChildren(...reports.map((m) =>
      attentionItem(m.title, `${m.overdue ? 'Overdue since' : 'Due'} ${fmtDate(m.due_date)}`, 'Upload PDF', () => {
        bootstrap.Tab.getOrCreateInstance(root.querySelector('[data-bs-target="#tab-reports"]')).show();
        const input = $(`report-file-${m.id}`);
        if (input) {
          input.focus();
          input.click();
        }
      })));
  }

  function attentionItem(title, detail, label, action) {
    return h('li', { class: 'list-group-item px-0 d-flex flex-wrap align-items-center justify-content-between gap-2' },
      h('div', {}, h('div', { class: 'fw-semibold' }, title), h('div', { class: 'small text-muted' }, detail)),
      h('button', { class: 'btn btn-sm btn-outline-gold', type: 'button', onclick: action }, label));
  }

  function updateAttentionStatus() {
    const status = $('attention-empty');
    const hasItems = $('attention-logs').children.length || $('attention-reports').children.length;
    status.hidden = Boolean(hasItems);
    status.replaceChildren();
    if (hasItems) return;
    if (attentionLogsReady && attentionReportsReady) {
      status.textContent = 'You’re all caught up.';
    } else if (!attentionReportsReady) {
      status.append('Check ', h('button', { class: 'btn btn-link p-0 align-baseline', type: 'button', onclick: () => {
        const tab = root.querySelector('[data-bs-target="#tab-reports"]');
        bootstrap.Tab.getOrCreateInstance(tab).show();
        tab.focus();
      } }, 'Weekly reports'), ' for report status.');
    }
  }


  // ------------------------------------------------------------------ attendance calendar
  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  const STATE_LABEL = { approved: 'Approved', pending: 'Pending approval', rejected: 'Rejected', open: 'Currently clocked in', none: 'No attendance recorded' };
  const pad = (n) => String(n).padStart(2, '0');
  let calMonth = null;      // 'YYYY-MM' currently displayed
  let calSelected = null;   // 'YYYY-MM-DD'
  let calData = null;

  const shiftMonth = (ym, delta) => {
    const [y, m] = ym.split('-').map(Number);
    const idx = y * 12 + (m - 1) + delta;
    return `${Math.floor(idx / 12)}-${pad((idx % 12) + 1)}`;
  };

  const loadCalendar = retryable('calendar-error', async (isCurrent) => {
    const { calendar } = await api(`/api/student/calendar/${calMonth ? `?month=${calMonth}` : ''}`);
    if (!isCurrent()) return;
    calData = calendar;
    calMonth = calendar.month;
    if (!calSelected) calSelected = calendar.today.slice(0, 7) === calMonth ? calendar.today : null;
    renderCalendar();
  }, 'Could not load the attendance calendar.');

  function dayState(iso, byDate) {
    const log = byDate.get(iso);
    if (log) return log.state;
    if (calData.open_date === iso) return 'open';
    return 'none';
  }

  function renderCalendar() {
    const [y, m] = calMonth.split('-').map(Number);
    $('cal-title').textContent = `${MONTHS[m - 1]} ${y}`;
    const first = calData.start.slice(0, 7), last = calData.end.slice(0, 7);
    $('cal-prev').disabled = calMonth <= first;
    $('cal-next').disabled = calMonth >= last;
    const byDate = new Map(calData.days.map((l) => [l.date, l]));
    const lead = new Date(Date.UTC(y, m - 1, 1)).getUTCDay();
    const daysInMonth = new Date(Date.UTC(y, m, 0)).getUTCDate();
    const cells = [];
    for (let i = 0; i < lead; i++) cells.push(h('span', { class: 'cal-cell cal-blank', 'aria-hidden': 'true' }));
    for (let d = 1; d <= daysInMonth; d++) {
      const iso = `${y}-${pad(m)}-${pad(d)}`;
      const inPeriod = iso >= calData.start && iso <= calData.end;
      const future = iso > calData.today;
      const state = dayState(iso, byDate);
      const log = byDate.get(iso);
      const disabled = !inPeriod && !log;
      const stateClass = disabled ? 'cal-off' : (state === 'none' ? (future ? 'cal-future' : 'cal-none') : `cal-${state}`);
      const label = `${fmtDate(iso)}: ${disabled ? 'outside your OJT period' : (state === 'none' && future ? 'upcoming' : STATE_LABEL[state])}${log && log.clock_out ? `, ${log.hours.toFixed(2)} hours` : ''}`;
      cells.push(h('button', {
        type: 'button', class: `cal-cell ${stateClass}${iso === calData.today ? ' cal-today' : ''}${iso === calSelected ? ' cal-selected' : ''}`,
        'aria-label': label, 'aria-pressed': iso === calSelected ? 'true' : 'false', disabled: disabled || null,
        onclick: () => { calSelected = iso; renderCalendar(); },
      }, h('span', { class: 'cal-num' }, d), log && log.clock_out ? h('span', { class: 'cal-hours' }, `${log.hours.toFixed(1)}h`) : null));
    }
    $('cal-grid').replaceChildren(...cells);
    renderCalendarDetail(byDate);
  }

  function renderCalendarDetail(byDate) {
    const box = $('cal-detail');
    if (!calSelected || calSelected.slice(0, 7) !== calMonth) {
      box.replaceChildren(h('p', { class: 'text-muted mb-0' }, 'Select a date to see its daily log.'));
      return;
    }
    const log = byDate.get(calSelected);
    const title = h('h3', { class: 'h6 mb-2' }, fmtDate(calSelected));
    if (!log) {
      const open = calData.open_date === calSelected;
      box.replaceChildren(title, h('p', { class: 'text-muted mb-0' }, open
        ? 'You are still clocked in from this date. Clock out or request a time correction.'
        : (calSelected > calData.today ? 'This date has not happened yet.'
          : (calSelected < calData.start || calSelected > calData.end ? 'This date is outside your OJT period.' : 'No attendance recorded for this date.'))));
      return;
    }
    const tasks = h('p', { class: 'task-cell mb-2' }, log.tasks || (log.clock_out ? 'No tasks recorded.' : 'Still clocked in…'));
    const actions = h('div', { class: 'd-flex flex-wrap gap-2 mt-3' },
      h('a', { class: 'btn btn-sm btn-outline-gold', href: log.correction_url }, h('i', { class: 'bi bi-clock-history me-1', 'aria-hidden': 'true' }), 'Request correction'),
      log.editable ? h('button', { class: 'btn btn-sm btn-outline-secondary', type: 'button', onclick: () => openEdit(log) },
        h('i', { class: 'bi bi-pencil me-1', 'aria-hidden': 'true' }), log.status === 'rejected' ? 'Revise log' : 'Edit log') : null);
    box.replaceChildren(...[
      h('div', { class: 'd-flex justify-content-between align-items-start gap-2' }, title,
        log.clock_out ? badge(STATUS_BADGE, log.status, STATUS_LABEL[log.status]) : h('span', { class: 'badge text-bg-primary' }, 'Clocked in')),
      h('dl', { class: 'cal-facts' },
        h('div', {}, h('dt', {}, 'Clock in'), h('dd', {}, fmtTime(log.clock_in))),
        h('div', {}, h('dt', {}, 'Clock out'), h('dd', {}, log.clock_out ? fmtTime(log.clock_out) : '—')),
        h('div', {}, h('dt', {}, 'Hours'), h('dd', {}, log.clock_out ? log.hours.toFixed(2) : '—'))),
      tasks,
      log.remarks ? h('div', { class: 'small text-danger' }, h('i', { class: 'bi bi-chat-left-text me-1', 'aria-hidden': 'true' }), `Advisor: ${log.remarks}`) : null,
      actions].filter(Boolean));
  }

  const STATUS_LABEL = { pending: 'Pending', approved: 'Approved', rejected: 'Rejected' };
  $('cal-prev').addEventListener('click', () => { calMonth = shiftMonth(calMonth, -1); calSelected = null; loadCalendar(); });
  $('cal-next').addEventListener('click', () => { calMonth = shiftMonth(calMonth, 1); calSelected = null; loadCalendar(); });
  $('cal-today').addEventListener('click', () => { calMonth = null; calSelected = null; loadCalendar(); });

  // ------------------------------------------------------------------ boot
  async function refreshAll() {
    await Promise.all([loadSummary(), loadChart(), loadLogs(), loadAttentionLogs(), loadMilestones(), loadCalendar()]);
    updateAttentionStatus();
  }
  if (location.hash === '#weekly-reports') {
    bootstrap.Tab.getOrCreateInstance(root.querySelector('[data-bs-target="#tab-reports"]')).show();
    $('tab-reports').scrollIntoView();
  }
  refreshAll();
})();
