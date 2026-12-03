/* Advisor dashboard: AJAX tables, review modal, grading, milestones and Chart.js. */
(function () {
  'use strict';
  const root = document.getElementById('advisor-app');
  if (!root) return;
  const { api, h, toast, debounce, fmtDate, fmtDateTime, badge, busy, validateForm, STATUS_BADGE, RISK_BADGE } = window.OJT;
  const $ = (id) => document.getElementById(id);
  let riskChart = null, progressChart = null, currentPlacement = null, gradeId = null;
  const RISK_COLORS = { high: '#dc2626', medium: '#f59e0b', low: '#16a34a', completed: '#2563eb' };

  // ------------------------------------------------------------------ summary + charts
  async function loadSummary() {
    const d = await api('/api/advisor/summary/');
    $('st-total').textContent = d.total_students;
    $('st-high').textContent = d.risk.high;
    $('st-logs').textContent = d.pending_logs;
    $('st-subs').textContent = d.ungraded;
  }

  async function loadCharts() {
    const d = await api('/api/advisor/chart/');
    const keys = ['high', 'medium', 'low', 'completed'];
    const rdata = keys.map((k) => d.risk[k]);
    if (riskChart) { riskChart.data.datasets[0].data = rdata; riskChart.update(); }
    else riskChart = new Chart($('risk-chart'), {
      type: 'doughnut',
      data: { labels: ['High', 'Medium', 'Low', 'Completed'], datasets: [{ data: rdata, backgroundColor: keys.map((k) => RISK_COLORS[k]) }] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } },
    });
    if (progressChart) { progressChart.data.labels = d.progress.labels; progressChart.data.datasets[0].data = d.progress.percent; progressChart.update(); }
    else progressChart = new Chart($('progress-chart'), {
      type: 'bar',
      data: { labels: d.progress.labels, datasets: [{ label: 'Approved progress %', data: d.progress.percent, backgroundColor: '#14532d' }] },
      options: { indexAxis: 'y', responsive: true, maintainAspectRatio: false, scales: { x: { min: 0, max: 100 } }, plugins: { legend: { display: false } } },
    });
  }

  // ------------------------------------------------------------------ students table (AJAX filter)
  async function loadStudents() {
    const params = new URLSearchParams({ risk: $('f-risk').value, q: $('f-search').value.trim() });
    const { students } = await api(`/api/advisor/students/?${params}`);
    // keep export links in sync with the active filter
    $('export-csv').href = `/reports/advisor/students.csv?${params}`;
    $('export-pdf').href = `/reports/advisor/students.pdf?${params}`;
    const body = $('students-body');
    body.replaceChildren();
    if (!students.length) { body.append(h('tr', {}, h('td', { colspan: 7, class: 'text-center text-muted py-4' }, 'No students match.'))); return; }
    students.forEach((s) => body.append(
      h('tr', {},
        h('td', {}, h('div', { class: 'fw-semibold' }, s.name), h('div', { class: 'small text-muted' }, `@${s.username}`)),
        h('td', { class: 'd-none d-md-table-cell' }, s.company),
        h('td', {},
          h('div', { class: 'progress', style: 'height:10px' }, h('div', { class: 'progress-bar bg-green', style: `width:${s.percent}%` })),
          h('div', { class: 'small text-muted mt-1' }, `${s.approved.toFixed(1)} / ${s.required} h (${s.percent}%)`)),
        h('td', { class: 'd-none d-lg-table-cell' }, s.pending_logs ? badge({ p: 'text-bg-warning' }, 'p', s.pending_logs) : '0'),
        h('td', { class: 'd-none d-lg-table-cell small' }, s.last_log ? fmtDate(s.last_log) : 'Never'),
        h('td', {}, badge(RISK_BADGE, s.risk, s.risk)),
        h('td', { class: 'text-end' }, h('button', { class: 'btn btn-sm btn-outline-gold', type: 'button', onclick: () => openReview(s.id) }, 'Review')))));
  }
  const reloadStudents = debounce(() => loadStudents().catch((e) => toast(e.message, 'error')), 300);
  $('f-risk').addEventListener('change', reloadStudents);
  $('f-search').addEventListener('input', reloadStudents);

  // ------------------------------------------------------------------ review modal
  const reviewModal = new bootstrap.Modal($('reviewModal'));

  async function openReview(placementId) {
    currentPlacement = placementId;
    await renderReview();
    reviewModal.show();
  }

  async function renderReview() {
    const d = await api(`/api/advisor/students/${currentPlacement}/logs/`);
    $('rv-name').textContent = d.student.name;
    $('rv-sub').textContent = `${d.student.company} - ${d.summary.approved.toFixed(1)} of ${d.summary.required} h approved`;
    $('rv-bar').style.width = `${d.summary.percent}%`;
    const body = $('rv-body');
    body.replaceChildren();
    if (!d.logs.length) body.append(h('tr', {}, h('td', { colspan: 5, class: 'text-center text-muted py-4' }, 'No logs yet.')));
    d.logs.forEach((l) => body.append(reviewRow(l)));
  }

  function reviewRow(l) {
    const remarks = h('input', { class: 'form-control form-control-sm mb-1', placeholder: 'Remarks (required to reject)', maxlength: 500, value: l.remarks || '', 'aria-label': 'Remarks' });
    const mk = (action, cls, label) => h('button', { class: `btn btn-sm ${cls}`, type: 'button', onclick: (e) => busy(e.currentTarget, async () => {
      const res = await api(`/api/advisor/logs/${l.id}/review/`, { method: 'POST', body: { action, remarks: remarks.value } });
      toast(action === 'approve' ? 'Log approved.' : 'Log rejected.');
      await Promise.all([renderReview(), loadStudents(), loadSummary(), loadCharts()]);
    }) }, label);
    const controls = l.clock_out
      ? h('div', {}, remarks, h('div', { class: 'd-flex gap-1' }, mk('approve', 'btn-success', 'Approve'), mk('reject', 'btn-outline-danger', 'Reject')))
      : h('span', { class: 'small text-muted' }, 'Still clocked in');
    return h('tr', {},
      h('td', { class: 'text-nowrap' }, fmtDate(l.date), h('div', { class: 'small text-muted' }, l.clock_out ? `${new Date(l.clock_in).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} - ${new Date(l.clock_out).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : '')),
      h('td', {}, l.clock_out ? l.hours.toFixed(2) : '-'),
      h('td', { class: 'task-cell' }, l.tasks),
      h('td', {}, badge(STATUS_BADGE, l.status)),
      h('td', {}, controls));
  }

  $('rv-approve-all').addEventListener('click', (e) => busy(e.currentTarget, async () => {
    const res = await api(`/api/advisor/students/${currentPlacement}/approve-all/`, { method: 'POST', body: {} });
    toast(res.approved ? `${res.approved} log(s) approved.` : 'Nothing pending to approve.', res.approved ? 'success' : 'warning');
    await Promise.all([renderReview(), loadStudents(), loadSummary(), loadCharts()]);
  }));

  // ------------------------------------------------------------------ submissions + grading
  async function loadSubmissions() {
    const params = new URLSearchParams({ status: $('s-status').value, q: $('s-search').value.trim() });
    const { submissions } = await api(`/api/advisor/submissions/?${params}`);
    const body = $('subs-body');
    body.replaceChildren();
    if (!submissions.length) { body.append(h('tr', {}, h('td', { colspan: 5, class: 'text-center text-muted py-4' }, 'No submissions found.'))); return; }
    submissions.forEach((s) => body.append(h('tr', {},
      h('td', {}, s.student),
      h('td', {}, `Wk ${s.week}: ${s.milestone}`, h('div', {}, h('a', { class: 'small', href: s.download_url }, h('i', { class: 'bi bi-download me-1' }), s.name))),
      h('td', { class: 'd-none d-md-table-cell small' }, fmtDateTime(s.uploaded_at), s.late ? h('span', { class: 'badge text-bg-danger ms-1' }, 'Late') : null),
      h('td', {}, s.graded ? `${s.score}/${s.max_score}` : badge({ p: 'text-bg-warning' }, 'p', 'Ungraded')),
      h('td', { class: 'text-end' }, h('button', { class: 'btn btn-sm btn-outline-gold', type: 'button', onclick: () => openGrade(s) }, s.graded ? 'Regrade' : 'Grade')))));
  }
  const reloadSubs = debounce(() => loadSubmissions().catch((e) => toast(e.message, 'error')), 300);
  $('s-status').addEventListener('change', reloadSubs);
  $('s-search').addEventListener('input', reloadSubs);

  const gradeModal = new bootstrap.Modal($('gradeModal'));
  function openGrade(s) {
    gradeId = s.id;
    $('gr-title').textContent = `${s.student} - ${s.milestone}`;
    $('gr-max').textContent = `(0 - ${s.max_score})`;
    $('gr-score').max = s.max_score;
    $('gr-score').value = s.graded ? s.score : '';
    $('gr-feedback').value = s.feedback || '';
    $('grade-form').classList.remove('was-validated');
    gradeModal.show();
  }
  $('grade-form').addEventListener('submit', (e) => {
    e.preventDefault();
    if (!validateForm(e.target)) return;
    busy(e.target.querySelector('[type=submit]'), async () => {
      await api(`/api/advisor/submissions/${gradeId}/grade/`, { method: 'POST', body: { score: $('gr-score').value, feedback: $('gr-feedback').value } });
      gradeModal.hide(); toast('Grade saved.');
      await Promise.all([loadSubmissions(), loadSummary(), loadStudents()]);
    });
  });

  // ------------------------------------------------------------------ milestones
  async function loadMilestones() {
    const { milestones } = await api('/api/advisor/milestones/');
    const body = $('milestones-body');
    body.replaceChildren();
    if (!milestones.length) { body.append(h('tr', {}, h('td', { colspan: 5, class: 'text-center text-muted py-3' }, 'No milestones yet.'))); return; }
    milestones.forEach((m) => body.append(h('tr', { dataset: { id: m.id } },
      h('td', {}, m.week), h('td', {}, m.title), h('td', { class: 'text-nowrap' }, fmtDate(m.due_date)), h('td', {}, m.submissions),
      h('td', { class: 'text-end' }, h('button', { class: 'btn btn-sm btn-outline-danger', type: 'button', 'aria-label': 'Delete milestone', onclick: (e) => deleteMilestone(m, e.currentTarget) }, h('i', { class: 'bi bi-trash3' }))))));
  }

  function deleteMilestone(m, btn) {
    busy(btn, async () => {
      await api(`/api/advisor/milestones/${m.id}/`, { method: 'DELETE' });
      const row = document.querySelector(`#milestones-body tr[data-id="${m.id}"]`);
      if (row) row.remove();                                  // inline row deletion, no reload
      toast('Milestone deleted.');
    });
  }

  $('milestone-form').addEventListener('submit', (e) => {
    e.preventDefault();
    if (!validateForm(e.target)) return;
    busy(e.target.querySelector('[type=submit]'), async () => {
      await api('/api/advisor/milestones/', { method: 'POST', body: {
        title: $('m-title').value, description: $('m-desc').value, week_number: $('m-week').value, due_date: $('m-due').value, max_score: $('m-max').value } });
      e.target.reset(); $('m-max').value = 100; e.target.classList.remove('was-validated');
      toast('Milestone created.');
      await loadMilestones();
    });
  });

  // ------------------------------------------------------------------ boot
  Promise.all([loadSummary(), loadCharts(), loadStudents(), loadSubmissions(), loadMilestones()]).catch((e) => toast(e.message, 'error'));
})();
