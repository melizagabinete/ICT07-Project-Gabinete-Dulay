/* Advisor dashboard: AJAX tables, review modal, grading, milestones and Chart.js. */
(function () {
  'use strict';
  const root = document.getElementById('advisor-app');
  if (!root) return;
  const { api, h, toast, debounce, fmtDate, fmtDateTime, fmtTime, badge, busy, retryable, validateForm, STATUS_BADGE, RISK_BADGE } = window.OJT;
  const $ = (id) => document.getElementById(id);
  let riskChart = null, progressChart = null, currentPlacement = null, gradeId = null;
  let pendingIds = [];
  let reviewSnapshot = null;
  let reviewSaving = false;
  let reviewTrigger = null;
  const RISK_COLORS = { high: '#dc2626', medium: '#f59e0b', low: '#16a34a', completed: '#2563eb' };

  // ------------------------------------------------------------------ summary + charts
  const loadSummary = retryable('advisor-summary-error', async (isCurrent) => {
    const d = await api('/api/advisor/summary/');
    if (!isCurrent()) return;
    $('st-total').textContent = d.total_students;
    $('st-high').textContent = d.risk.high;
    $('st-logs').textContent = d.pending_logs;
    $('st-subs').textContent = d.ungraded;
    $('st-corrections').textContent = d.pending_corrections;
    $('st-overdue').textContent = d.overdue_reports;
    const counters = { 'advisor-correction-count': d.pending_corrections, 'advisor-alert-count': d.alerts };
    Object.entries(counters).forEach(([id, count]) => {
      $(id).textContent = count;
      $(id).hidden = !count;
    });
  }, 'Could not load advisor totals.');

  const loadCharts = retryable('advisor-charts-error', async (isCurrent) => {
    const d = await api('/api/advisor/chart/');
    if (!isCurrent()) return;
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
      data: { labels: d.progress.labels, datasets: [{ label: 'Approved progress %', data: d.progress.percent, backgroundColor: '#137659' }] },
      options: { indexAxis: 'y', responsive: true, maintainAspectRatio: false, scales: { x: { min: 0, max: 100 } }, plugins: { legend: { display: false } } },
    });
  }, 'Could not load advisor charts.');

  // ------------------------------------------------------------------ students table (AJAX filter)
  const loadStudents = retryable('advisor-students-error', async (isCurrent) => {
    const params = new URLSearchParams({ risk: $('f-risk').value, q: $('f-search').value.trim() });
    if ($('f-pending').checked) params.set('pending', '1');
    const { students } = await api(`/api/advisor/students/?${params}`);
    if (!isCurrent()) return;
    params.delete('pending');
    // keep export links in sync with the active filter
    $('export-csv').href = `/reports/advisor/students.csv?${params}`;
    $('export-pdf').href = `/reports/advisor/students.pdf?${params}`;
    const body = $('students-body');
    body.replaceChildren();
    if (!students.length) { body.append(h('tr', {}, h('td', { colspan: 8, class: 'text-center text-muted py-4' }, $('f-pending').checked ? 'No students match the pending review filter.' : 'No students match.'))); return; }
    students.forEach((s) => body.append(
      h('tr', {},
        h('td', {}, h('div', { class: 'fw-semibold' }, s.name), h('div', { class: 'small text-muted' }, `@${s.username}`)),
        h('td', { class: 'd-none d-md-table-cell', 'data-label': 'Company' }, s.company),
        h('td', { 'data-label': 'Progress' },
          h('div', { class: 'progress', style: 'height:10px' }, h('div', { class: 'progress-bar bg-green', style: `width:${s.percent}%` })),
          h('div', { class: 'small text-muted mt-1' }, `${s.approved.toFixed(1)} / ${s.required} h (${s.percent}%)`)),
        h('td', { class: 'd-none d-lg-table-cell', 'data-label': 'Pending logs' }, s.pending_logs ? badge({ p: 'text-bg-warning' }, 'p', s.pending_logs) : '0'),
        h('td', { class: 'd-none d-lg-table-cell', 'data-label': 'Overdue reports' }, s.overdue_reports ? badge({ o: 'text-bg-danger' }, 'o', s.overdue_reports) : '0'),
        h('td', { class: 'd-none d-lg-table-cell small', 'data-label': 'Last log' }, s.last_log ? fmtDate(s.last_log) : 'Never'),
        h('td', { 'data-label': 'Risk' }, badge(RISK_BADGE, s.risk, s.risk)),
        h('td', { class: 'text-end' }, h('button', { class: 'btn btn-sm btn-outline-gold', type: 'button', onclick: (e) => openReview(s.id, e.currentTarget) }, 'Review')))));
  }, 'Could not load students.');
  const reloadStudents = debounce(loadStudents);
  $('f-risk').addEventListener('change', loadStudents);
  $('f-pending').addEventListener('change', loadStudents);
  $('f-search').addEventListener('input', reloadStudents);

  // ------------------------------------------------------------------ review modal
  const reviewModal = new bootstrap.Modal($('reviewModal'));

  function openReview(placementId, trigger) {
    currentPlacement = placementId;
    reviewTrigger = trigger;
    pendingIds = [];
    updateBulkButton();
    $('rv-name').textContent = 'Review attendance';
    $('rv-sub').textContent = '';
    $('rv-bar').style.width = '0%';
    $('rv-error').replaceChildren(h('p', { class: 'text-muted mb-0', role: 'status' }, 'Loading logs…'));
    $('rv-body').replaceChildren();
    reviewModal.show();
    renderReview();
  }

  $('reviewModal').addEventListener('hidden.bs.modal', () => {
    refreshReviewFocus();
    currentPlacement = null;
  });

  function refreshReviewFocus() {
    (reviewTrigger?.isConnected ? reviewTrigger : $('f-pending')).focus();
  }

  const renderReview = retryable('rv-error', async (isCurrent) => {
    const placement = currentPlacement;
    if (placement === null) return;
    const pendingOnly = $('f-pending').checked;
    const d = await api(`/api/advisor/students/${placement}/logs/${pendingOnly ? '?pending=1' : ''}`);
    if (!isCurrent() || currentPlacement !== placement) return;
    $('rv-name').textContent = d.student.name;
    updateReviewProgress(d.student.company, d.summary);
    pendingIds = d.pending_ids;
    reviewSnapshot = d.review_snapshot;
    updateBulkButton();
    $('rv-body').replaceChildren(...d.logs.map(reviewCard));
    if (!d.logs.length) {
      $('rv-body').append(h('p', { class: 'text-muted mb-0' }, pendingOnly ? 'No logs left to review.' : 'No logs yet.'));
    }
  }, 'Could not load attendance logs.');

  function updateReviewProgress(company, summary) {
    $('rv-sub').textContent = `${company} · ${summary.approved.toFixed(1)} of ${summary.required} h approved`;
    $('rv-sub').dataset.company = company;
    $('rv-bar').style.width = `${summary.percent}%`;
  }

  function updateBulkButton() {
    const button = $('rv-approve-all');
    button.disabled = reviewSaving || !pendingIds.length;
    button.textContent = pendingIds.length ? `Approve all pending (${pendingIds.length})` : 'Approve all pending';
  }

  function reviewCard(log) {
    const canReview = log.clock_out && log.status === 'pending';
    const label = `rv-remarks-${log.id}`;
    const remarks = h('textarea', { id: label, class: 'form-control mb-2', rows: 2, maxlength: 500 }, log.remarks || '');
    const actions = h('fieldset', { class: 'mb-0' },
      h('label', { class: 'form-label mb-1 small fw-semibold', for: label }, 'Remarks (required to reject)'),
      remarks, h('div', { class: 'd-flex flex-wrap gap-2' },
        h('button', { class: 'btn btn-sm btn-success', type: 'button', onclick: () => save('approve') }, 'Approve'),
        h('button', { class: 'btn btn-sm btn-outline-danger', type: 'button', onclick: () => save('reject') }, 'Reject')));
    const error = h('div', { class: 'small text-danger mt-2', role: 'alert' });
    const card = h('article', { class: 'review-card border rounded-3 p-3' },
      h('div', { class: 'd-flex flex-wrap align-items-start justify-content-between gap-2 mb-2' },
        h('div', {},
          h('h3', { class: 'h6 mb-1' }, fmtDate(log.date)),
          h('div', { class: 'small text-muted' },
            log.clock_out ? `${fmtTime(log.clock_in)} – ${fmtTime(log.clock_out)} · ${log.hours.toFixed(2)} h` : `Clocked in at ${fmtTime(log.clock_in)}`)),
        badge(STATUS_BADGE, log.status)),
      h('p', { class: 'task-cell mb-3' }, log.tasks || (log.clock_out ? 'No tasks recorded.' : 'Still clocked in.')),
      ...(log.supervisor_reviews || []).map((review) => h('aside', { class: 'review-decision mb-3' },
        h('div', { class: 'small fw-semibold' }, 'Supervisor review · ', review.recommendation),
        h('p', { class: 'mb-1' }, review.note),
        h('div', { class: 'small text-muted' }, review.supervisor, review.current ? '' : ' · Earlier log version'))),
      canReview ? actions : decisionDetails(),
      canReview ? error : null);

    function decisionDetails() {
      if (!log.clock_out) return null;
      const message = log.status === 'rejected'
        ? 'The student can revise and resubmit this log.'
        : 'These hours are included in the student’s approved total.';
      return h('div', { class: 'review-decision' },
        h('div', { class: 'small fw-semibold' }, h('i', { class: 'bi bi-lock me-1', 'aria-hidden': 'true' }),
          log.status === 'rejected' ? 'Returned for revision' : 'Approved hours'),
        log.reviewed_at ? h('div', { class: 'small text-muted' }, 'Reviewed ', fmtDateTime(log.reviewed_at)) : null,
        log.remarks ? h('p', { class: 'mb-1 mt-2' }, log.remarks) : null,
        h('div', { class: 'small text-muted' }, message));
    }

    async function save(action) {
      if (reviewSaving) return;
      if (action === 'reject' && !remarks.value.trim()) {
        error.textContent = 'Enter remarks before rejecting this log.';
        remarks.focus();
        return;
      }
      const placement = currentPlacement;
      reviewSaving = true;
      actions.disabled = true;
      updateBulkButton();
      error.textContent = '';
      try {
        const result = await api(`/api/advisor/logs/${log.id}/review/`, { method: 'POST', body: { action, remarks: remarks.value, version: log.version } });
        if (currentPlacement === placement && card.isConnected) {
          pendingIds = pendingIds.filter((id) => id !== log.id);
          updateReviewProgress($('rv-sub').dataset.company, result.summary);
          if ($('f-pending').checked) {
            card.remove();
            if (!$('rv-body').children.length) await renderReview();
          } else {
            card.replaceWith(reviewCard(result.log));
          }
          $('reviewModal').querySelector('.btn-close').focus();
        }
        toast(action === 'approve' ? 'Log approved.' : 'Log rejected.');
        await Promise.all([loadStudents(), loadSummary(), loadCharts(), loadOverview()]);
      } catch (e) {
        error.textContent = e.message;
        if (e.status === 409) {
          actions.hidden = true;
          error.append(' ', h('button', {
            type: 'button', class: 'btn btn-sm btn-outline-secondary',
            onclick: () => Promise.all([renderReview(), loadStudents(), loadSummary(), loadOverview()]),
          }, 'Refresh logs'));
        }
      } finally {
        reviewSaving = false;
        actions.disabled = false;
        updateBulkButton();
      }
    }

    return card;
  }

  $('rv-approve-all').addEventListener('click', async () => {
    const ids = pendingIds;
    if (reviewSaving || !ids.length) return;
    const label = ids.length === 1 ? 'log' : 'logs';
    if (!window.confirm(`Approve ${ids.length} pending ${label} for ${$('rv-name').textContent}?`)) return;
    const placement = currentPlacement;
    reviewSaving = true;
    updateBulkButton();
    try {
      const result = await api(`/api/advisor/students/${placement}/approve-all/`, { method: 'POST', body: { log_ids: ids, review_snapshot: reviewSnapshot } });
      toast(result.approved ? `Approved ${result.approved} of ${ids.length} pending ${label}.` : 'No selected logs were still pending in the version you reviewed.', result.approved ? 'success' : 'warning');
      if (currentPlacement === placement) {
        pendingIds = [];
        await renderReview();
      }
      await Promise.all([loadStudents(), loadSummary(), loadCharts(), loadOverview()]);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      reviewSaving = false;
      updateBulkButton();
    }
  });

  // ------------------------------------------------------------------ submissions + grading
  const loadSubmissions = retryable('advisor-subs-error', async (isCurrent) => {
    const params = new URLSearchParams({ status: $('s-status').value, q: $('s-search').value.trim() });
    const { submissions } = await api(`/api/advisor/submissions/?${params}`);
    if (!isCurrent()) return;
    const body = $('subs-body');
    body.replaceChildren();
    if (!submissions.length) { body.append(h('tr', {}, h('td', { colspan: 5, class: 'text-center text-muted py-4' }, 'No submissions found.'))); return; }
    submissions.forEach((s) => body.append(h('tr', {},
      h('td', {}, s.student),
      h('td', { 'data-label': 'Milestone' }, `Wk ${s.week}: ${s.milestone}`, h('div', {}, h('a', { class: 'small', href: s.download_url }, h('i', { class: 'bi bi-download me-1' }), s.name))),
      h('td', { class: 'd-none d-md-table-cell small', 'data-label': 'Submitted' }, fmtDateTime(s.uploaded_at), s.late ? h('span', { class: 'badge text-bg-danger ms-1' }, 'Late') : null),
      h('td', { 'data-label': 'Score' }, s.graded ? `${s.score}/${s.max_score}` : badge({ p: 'text-bg-warning' }, 'p', 'Ungraded')),
      h('td', { class: 'text-end' }, h('button', { class: 'btn btn-sm btn-outline-gold', type: 'button', onclick: () => openGrade(s) }, s.graded ? 'Regrade' : 'Grade')))));
  }, 'Could not load submissions.');
  const reloadSubs = debounce(loadSubmissions);
  $('s-status').addEventListener('change', loadSubmissions);
  $('s-search').addEventListener('input', reloadSubs);

  function openQueue(tab, focus, load) {
    bootstrap.Tab.getOrCreateInstance(root.querySelector(`[data-bs-target="#${tab}"]`)).show();
    $(focus).focus();
    load();
  }

  $('queue-logs').addEventListener('click', () => {
    $('f-pending').checked = true;
    $('f-risk').value = '';
    $('f-search').value = '';
    openQueue('tab-students', 'f-pending', loadStudents);
  });

  $('queue-reports').addEventListener('click', () => {
    $('s-status').value = 'pending';
    $('s-search').value = '';
    openQueue('tab-subs', 's-status', loadSubmissions);
  });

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
      await Promise.all([loadSubmissions(), loadSummary(), loadStudents(), loadOverview()]);
    });
  });

  // ------------------------------------------------------------------ milestones
  const loadMilestones = retryable('advisor-milestones-error', async (isCurrent) => {
    const { milestones } = await api('/api/advisor/milestones/');
    if (!isCurrent()) return;
    const body = $('milestones-body');
    body.replaceChildren();
    if (!milestones.length) { body.append(h('tr', {}, h('td', { colspan: 5, class: 'text-center text-muted py-3' }, 'No milestones yet.'))); return; }
    milestones.forEach((m) => body.append(h('tr', { dataset: { id: m.id } },
      h('td', { 'data-label': 'Week' }, m.week), h('td', {}, m.title), h('td', { class: 'text-nowrap', 'data-label': 'Due' }, fmtDate(m.due_date)), h('td', { 'data-label': 'Submissions' }, m.submissions),
      h('td', { class: 'text-end' }, h('button', { class: 'btn btn-sm btn-outline-danger', type: 'button', 'aria-label': 'Delete milestone', onclick: (e) => deleteMilestone(m, e.currentTarget) }, h('i', { class: 'bi bi-trash3' }))))));
  }, 'Could not load milestones.');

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


  // ------------------------------------------------------------------ cohort overview
  let rankingAll = [], rankingExpanded = false;
  const ACTIVITY_ICON = {
    log_submitted: ['bi-journal-check', ''], log_approved: ['bi-check2-circle', ''], log_rejected: ['bi-arrow-return-left', 'bad'],
    report_submitted: ['bi-file-earmark-arrow-up', ''], report_graded: ['bi-patch-check', ''], correction_requested: ['bi-clock-history', 'warn'],
  };

  function timeAgo(iso) {
    const secs = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
    if (secs < 60) return 'just now';
    if (secs < 3600) return `${Math.floor(secs / 60)} min ago`;
    if (secs < 86400) return `${Math.floor(secs / 3600)} h ago`;
    if (secs < 7 * 86400) return `${Math.floor(secs / 86400)} d ago`;
    return fmtDate(iso.slice(0, 10));
  }

  const empty = (text) => h('li', { class: 'text-muted' }, text);

  function renderAttention(rows) {
    $('ov-attention').replaceChildren(...(rows.length ? rows.map((s) => h('li', {},
      h('div', { class: 'd-flex flex-wrap justify-content-between align-items-start gap-2' },
        h('div', {}, h('div', { class: 'fw-semibold' }, s.name, ' ', badge(RISK_BADGE, s.risk, s.risk)),
          h('div', { class: 'small text-muted' }, `${s.company} · ${s.approved.toFixed(1)} / ${s.required} h (${s.percent}%)`)),
        h('button', { class: 'btn btn-sm btn-outline-gold', type: 'button', onclick: (e) => openReview(s.id, e.currentTarget) }, 'Review')),
      h('div', {}, ...s.reasons.map((r) => h('span', { class: 'reason-chip' }, r))))) : [empty('Nobody needs attention right now. Nice work!')]));
  }

  function renderRanking() {
    const rows = rankingExpanded ? rankingAll : rankingAll.slice(0, 5);
    $('ov-rank-toggle').hidden = rankingAll.length <= 5;
    $('ov-rank-toggle').textContent = rankingExpanded ? 'Show top 5' : `Show all ${rankingAll.length}`;
    $('ov-ranking').replaceChildren(...(rows.length ? rows.map((r) => h('li', { class: 'rank-row' },
      h('span', { class: 'rank-num', 'aria-label': `Rank ${r.rank}` }, r.rank),
      h('div', { class: 'min-w-0' }, h('div', { class: 'fw-semibold' }, r.name),
        h('div', { class: 'progress mt-1', style: 'height:8px', role: 'progressbar', 'aria-label': `${r.name} progress`, 'aria-valuenow': r.percent, 'aria-valuemin': 0, 'aria-valuemax': 100 },
          h('div', { class: 'progress-bar bg-green', style: `width:${r.percent}%` }))),
      h('div', { class: 'text-end small' }, h('div', { class: 'fw-semibold' }, `${r.approved.toFixed(1)} h`), h('div', { class: 'text-muted' }, `${r.percent}%`)))) : [empty('No students yet.')]));
  }

  function renderRiskWatch(rows) {
    $('ov-risk').replaceChildren(...(rows.length ? rows.map((s) => h('li', {},
      h('div', { class: 'd-flex flex-wrap justify-content-between align-items-start gap-2' },
        h('div', {}, h('div', { class: 'fw-semibold' }, s.name, ' ', badge(RISK_BADGE, s.risk, s.risk)),
          h('div', { class: 'small text-muted' }, `Expected ${s.expected_percent}% · actual ${s.percent}%${s.behind_by ? ` · ${s.behind_by}% behind` : ''}`)),
        h('button', { class: 'btn btn-sm btn-outline-gold', type: 'button', onclick: (e) => openReview(s.id, e.currentTarget) }, 'Review')),
      h('div', { class: 'small text-muted mt-1' }, s.last_log ? `Last log ${fmtDate(s.last_log)} (${s.idle_days} day${s.idle_days === 1 ? '' : 's'} ago)` : 'No attendance logged yet'))) : [empty('No students are falling behind.')]));
  }

  function renderActivity(events) {
    $('ov-activity').replaceChildren(...(events.length ? events.map((ev) => {
      const [icon, tone] = ACTIVITY_ICON[ev.type] || ['bi-dot', ''];
      return h('li', { class: 'd-flex gap-2 align-items-start' },
        h('span', { class: `activity-icon ${tone}` }, h('i', { class: `bi ${icon}`, 'aria-hidden': 'true' })),
        h('div', { class: 'min-w-0' }, h('div', { class: 'small' }, ev.text), h('div', { class: 'small text-muted' }, timeAgo(ev.at))));
    }) : [empty('No recent activity yet.')]));
  }

  const loadOverview = retryable('advisor-overview-error', async (isCurrent) => {
    const d = await api('/api/advisor/overview/');
    if (!isCurrent()) return;
    rankingAll = d.ranking;
    renderAttention(d.attention);
    renderRanking();
    renderRiskWatch(d.risk_watch);
    renderActivity(d.activity);
  }, 'Could not load the cohort overview.');
  $('ov-rank-toggle').addEventListener('click', () => { rankingExpanded = !rankingExpanded; renderRanking(); });

  // ------------------------------------------------------------------ boot
  Promise.all([loadSummary(), loadOverview(), loadCharts(), loadStudents(), loadSubmissions(), loadMilestones()]);
})();
