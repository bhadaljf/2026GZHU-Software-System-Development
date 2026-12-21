// 页面装配：只调 API 与 render，不做规则计算。接口字段见 docs/09_接口清单.md。
const state = {
  runId: localStorage.getItem('sim.runId') || null,
  scale: null,
  page: 1,
  size: 50,
  reasons: [],
  pollTimer: null,
};

const $ = sel => document.querySelector(sel);
const RUN_NAME = { small: '小数据集', large: '15 万大数据集' };
const RUN_STATUS = { small: '运行小数据集', large: '运行 15 万大数据集' };

function normalizeScale(scale) {
  return scale === 'large' ? 'large' : 'small';
}

function runName(scale) {
  return RUN_NAME[normalizeScale(scale)];
}

function runStatus(scale) {
  return RUN_STATUS[normalizeScale(scale)];
}

let connectSeq = 0;

// 案例预设：考生固定，前后 run_id 由后端 CASE_RUNS 决定；C01/C02 对应 5 号 c04/c05。
const CASE_PRESETS = {
  'C01': { sid: 'S03' },
  'C02': { sid: 'S03' },
};

function setStatus(text) {
  $('#status').textContent = text;
}

function showToast(message, kind = 'error') {
  const el = $('#toast');
  el.textContent = message;
  el.className = `toast ${kind}`;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => el.classList.add('hidden'), 5000);
}

async function guard(button, fn) {
  const old = button.disabled;
  button.disabled = true;
  try {
    await fn();
  } catch (err) {
    console.error(err);
    showToast(err.message || String(err));
  } finally {
    button.disabled = old;
  }
}

document.querySelectorAll('#nav button').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('#nav button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const target = btn.dataset.page;
    document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === `page-${target}`));
  });
});

const BALANCE_COLS = [
  { key: 'batch', fmt: r => renderScore(r.batch) },
  { key: 'quota', fmt: r => renderScore(r.quota) },
  { key: 'admitted', fmt: r => renderScore(r.admitted) },
  { key: 'remaining', fmt: r => renderScore(r.remaining) },
];

const DIST_COLS = [
  { key: 'label', fmt: r => String(r.label ?? '') },
  { key: 'count', fmt: r => String(r.count ?? '') },
];

const BATCH_PLAN_COLS = [
  { key: 'plan_id', fmt: r => renderScore(r.plan_id) },
  { key: 'school', fmt: r => renderScore(r.school) },
  { key: 'category', fmt: r => renderCategory(r.category) },
  { key: 'quota_total', fmt: r => renderScore(r.quota_total) },
  { key: 'admitted_count', fmt: r => renderScore(r.admitted_count) },
  { key: 'remaining', fmt: r => renderScore(r.remaining) },
  { key: 'min_score', fmt: r => renderScore(r.min_score) },
];

function schoolAggCols(labelKey) {
  return [
    { key: labelKey, fmt: r => labelKey === 'category' ? renderCategory(r[labelKey]) : renderScore(r[labelKey]) },
    { key: 'plan_count', fmt: r => renderScore(r.plan_count) },
    { key: 'quota_total', fmt: r => renderScore(r.quota_total) },
    { key: 'admitted_count', fmt: r => renderScore(r.admitted_count) },
    { key: 'completion_rate', fmt: r => formatRate(r.completion_rate, r.completion_rate_text) },
    { key: 'unfilled_quota', fmt: r => renderScore(r.unfilled_quota) },
    { key: 'min_score', fmt: r => renderScore(r.min_score) },
    { key: 'max_score', fmt: r => renderScore(r.max_score) },
  ];
}

const SCHOOL_PLAN_COLS = [
  { key: 'plan_id', fmt: r => renderScore(r.plan_id) },
  { key: 'batch', fmt: r => renderScore(r.batch) },
  { key: 'category', fmt: r => renderCategory(r.category) },
  { key: 'quota_total', fmt: r => renderScore(r.quota_total) },
  { key: 'admitted_count', fmt: r => renderScore(r.admitted_count) },
  { key: 'remaining', fmt: r => renderScore(r.remaining) },
  { key: 'min_score', fmt: r => renderScore(r.min_score) },
  { key: 'last_admitted', fmt: r => lastAdmittedText(r.last_admitted) },
];

const QUOTA_COLS = [
  { key: 'plan_id', fmt: r => renderScore(r.plan_id) },
  { key: 'school', fmt: r => renderScore(r.school) },
  { key: 'junior_school', fmt: r => renderScore(r.junior_school) },
  { key: 'quota', fmt: r => renderScore(r.quota) },
  { key: 'admitted_count', fmt: r => renderScore(r.admitted_count) },
  { key: 'remaining', fmt: r => renderScore(r.remaining) },
];

function resetRunPanels() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  renderProgress($('#progress-bar'), $('#progress-text'), { stage: 'idle', done: 0, total: 0 });
  renderBalances([]);
}

function latestRunForScale(rows, scale) {
  return rows
    .filter(r => normalizeScale(r.scale) === scale)
    .sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')))[0];
}

async function connectRun(scale, cachedRows) {
  const targetScale = normalizeScale(scale);
  const seq = ++connectSeq;
  const rows = cachedRows || await API.get('/api/runs');
  if (seq !== connectSeq) return;
  const row = latestRunForScale(rows, targetScale);
  let runId = row ? row.run_id : undefined;
  if (!runId) {
    const data = await API.post('/api/runs', { year: 2026, scale: targetScale });
    if (seq !== connectSeq) return;
    runId = data.run_id;
  }
  state.runId = runId;
  state.scale = targetScale;
  localStorage.setItem('sim.runId', runId);
  localStorage.setItem('sim.scale', targetScale);
  $('#scale').value = targetScale;
  setStatus(runStatus(targetScale));
  $('#run-info').textContent = `当前运行：${runName(targetScale)}`;
  resetRunPanels();
}

async function initRun() {
  const rows = await API.get('/api/runs');
  const savedRunId = localStorage.getItem('sim.runId');
  const savedRow = rows.find(r => r.run_id === savedRunId);
  const savedScale = savedRow
    ? normalizeScale(savedRow.scale)
    : normalizeScale(localStorage.getItem('sim.scale'));
  await connectRun(savedScale, rows);
}

function applyPreconnectedRun() {
  const initial = window.__PRECONNECT__ || {};
  const savedRunId = localStorage.getItem('sim.runId');
  const savedRow = Object.values(initial).find(r => r && r.run_id === savedRunId);
  const savedScale = savedRow
    ? normalizeScale(savedRow.scale)
    : normalizeScale(localStorage.getItem('sim.scale'));
  const run = initial[savedScale] || initial.small || initial.large;
  if (!run || !run.run_id) return false;
  const targetScale = normalizeScale(run.scale || savedScale);
  state.runId = run.run_id;
  state.scale = targetScale;
  localStorage.setItem('sim.runId', run.run_id);
  localStorage.setItem('sim.scale', targetScale);
  $('#scale').value = targetScale;
  setStatus(runStatus(targetScale));
  $('#run-info').textContent = `当前运行：${runName(targetScale)}`;
  return true;
}

function handleConnectError(err, revertScale) {
  console.warn('运行连接失败', err);
  if (revertScale && state.scale) {
    $('#scale').value = state.scale;
    setStatus(runStatus(state.scale));
    $('#run-info').textContent = `当前运行：${runName(state.scale)}`;
  } else {
    state.runId = null;
    setStatus('未运行');
    $('#run-info').textContent = `连接运行失败：${err.message || err}`;
  }
  showToast(err.message || String(err));
}

async function boot() {
  const preconnected = applyPreconnectedRun();
  renderProgress($('#progress-bar'), $('#progress-text'), { stage: 'idle', done: 0, total: 0 });
  renderRows($('#balances tbody'), [], BALANCE_COLS);
  renderRows($('#distribution tbody'), [], DIST_COLS);
  renderRows($('#batch-plans tbody'), [], BATCH_PLAN_COLS);
  renderRows($('#school-batches tbody'), [], schoolAggCols('batch'));
  renderRows($('#school-categories tbody'), [], schoolAggCols('category'));
  renderRows($('#school-plans tbody'), [], SCHOOL_PLAN_COLS);
  renderRows($('#quota-rows tbody'), [], QUOTA_COLS);
  try {
    state.reasons = await API.get('/api/reasons');
  } catch (err) {
    console.warn('原因码未就绪', err);
  }
  try {
    const caseId = $('#case-preset').value;
    if (caseId) await applyCasePreset(caseId);
  } catch (err) {
    console.warn('案例预设未就绪', err);
    showToast(err.message || String(err));
  }
  if (!preconnected) {
    try {
      await initRun();
    } catch (err) {
      handleConnectError(err, false);
    }
  }
}

// ---------- 运行控制 ----------

function renderBalances(balances) {
  renderRows($('#balances tbody'), balances || [], BALANCE_COLS);
}

async function pollProgress() {
  const runId = state.runId;
  if (!runId) return;
  const runLabelText = state.scale ? runName(state.scale) : '当前';
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  let finished = false;

  const tick = async () => {
    if (state.runId !== runId) {
      finished = true;
      if (state.pollTimer) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
      }
      return;
    }
    const p = await API.get(`/api/runs/${runId}/progress`);
    if (state.runId !== runId) return;
    renderProgress($('#progress-bar'), $('#progress-text'), p);
    renderBalances(p.balances);
    if (p.stage === 'done' || p.stage === 'error') {
      finished = true;
      if (state.pollTimer) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
      }
      $('#run-info').textContent = p.stage === 'done'
        ? `${runLabelText}运行已完成。`
        : `${runLabelText}运行失败：${p.detail || ''}`;
    }
  };

  await tick();
  if (finished) return;
  state.pollTimer = setInterval(() => {
    tick().catch(err => {
      if (state.pollTimer) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
      }
      showToast(err.message || String(err));
    });
  }, 800);
}

async function executeBatches(batches) {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  $('#run-info').textContent = `正在执行批次 ${batches.join('、')}…`;
  renderProgress($('#progress-bar'), $('#progress-text'), {
    stage: 'running', done: 0, total: batches.length, balances: [],
  });
  try {
    const data = await API.post(`/api/runs/${state.runId}/execute`, { batches });
    renderProgress($('#progress-bar'), $('#progress-text'), data.progress);
    renderBalances(data.progress && data.progress.balances);
    await pollProgress();
  } catch (err) {
    // 不弹浏览器 alert；用页面提示条和运行提示说明可操作原因。
    renderProgress($('#progress-bar'), $('#progress-text'), {
      stage: 'error', done: 0, total: batches.length, balances: [], detail: err.message,
    });
    $('#run-info').textContent = `执行失败：${err.message}`;
    showToast(err.message || String(err), 'error');
  }
}

// ---------- 考生查询 ----------

function renderStudent(data) {
  const out = $('#student-out');
  out.className = 'card';
  renderKV(out, {
    '考生': data.student_id,
    '姓名': renderScore(data.name),
    '初中': renderScore(data.junior_school),
    '总分': renderScore(data.score),
    '同分序号': renderScore(data.tie_seq),
    '是否录取': data.admitted ? '是' : '否',
    '录取批次': renderScore(data.batch),
    '录取计划': renderScore(data.plan_id),
    '学校': renderScore(data.school),
    '志愿序号': renderScore(data.volunteer_no),
    '录取顺序': renderScore(data.admit_order),
  });
  const title = document.createElement('h3');
  title.textContent = '志愿处理';
  out.appendChild(title);
  const list = document.createElement('div');
  out.appendChild(list);
  renderVolunteers(list, data.volunteers || [], state.reasons);
}

async function loadStudent() {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  const sid = $('#sid').value.trim();
  if (!sid) throw new Error('请输入考生编号');
  const data = await API.get(`/api/students/${encodeURIComponent(sid)}/result`, { run_id: state.runId });
  renderStudent(data);
}

// ---------- 计划与名单 ----------

async function loadPlan(page) {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  const pid = $('#pid').value.trim();
  if (!pid) throw new Error('请输入计划编号');
  const size = Number($('#page-size').value) || 50;
  const data = await API.get(`/api/plans/${encodeURIComponent(pid)}/admissions`, {
    run_id: state.runId,
    page,
    size,
  });

  state.page = page;
  state.size = size;

  const summary = $('#plan-summary');
  summary.className = 'card';
  renderKV(summary, {
    '计划': data.plan_id,
    '学校': renderScore(data.school),
    '批次': renderScore(data.batch),
    '类别': renderCategory(data.category),
    '控制线': renderScore(data.control_line),
    '名额': renderScore(data.quota),
    '转入名额': renderScore(data.carry_in),
    '有效计划数': renderScore(data.quota_total),
    '已录': renderScore(data.admitted_count),
    '余额': renderScore(data.remaining),
    '最低录取分': renderScore(data.min_score),
    '最高录取分': renderScore(data.max_score),
    '末位考生': lastAdmittedText(data.last_admitted),
    '完成情况': Number(data.remaining) > 0 ? '未完成' : '已完成',
  });

  renderRows($('#plan-rows tbody'), data.items || [], [
    { key: 'admit_order', fmt: r => renderScore(r.admit_order) },
    { key: 'student_id', fmt: r => renderScore(r.student_id) },
    { key: 'score', fmt: r => renderScore(r.score) },
    { key: 'volunteer_no', fmt: r => renderScore(r.volunteer_no) },
    { key: 'tie_seq', fmt: r => renderScore(r.tie_seq) },
  ]);

  const total = Number(data.total) || 0;
  const pages = Number(data.total_pages) || Math.max(1, Math.ceil(total / size));
  $('#page-info').textContent = `第 ${data.page} / ${pages} 页，共 ${total} 条`;
  $('#prev').disabled = data.page <= 1;
  $('#next').disabled = data.page >= pages;
}

async function loadQuotaAllocations() {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  const schoolId = $('#quota-school').value.trim();
  const juniorId = $('#quota-junior').value.trim();
  const params = { run_id: state.runId };
  if (schoolId) params.school_id = schoolId;
  if (juniorId) params.junior_id = juniorId;

  const data = await API.get('/api/stats/quota', params);
  const summary = $('#quota-summary');
  const totals = data.summary || {};
  summary.className = 'card';
  renderKV(summary, {
    '运行': state.scale ? runName(state.scale) : renderScore(data.run_id),
    '高中过滤': data.school_id || '全部',
    '初中过滤': data.junior_school_id || '全部',
    '名额合计': renderScore(totals.quota),
    '已录合计': renderScore(totals.admitted_count),
    '余额合计': renderScore(totals.remaining),
  });
  renderRows($('#quota-rows tbody'), data.items || [], QUOTA_COLS);
}

// ---------- 统计 ----------

async function loadBatchStats() {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  const batch = $('#stat-batch').value;
  const data = await API.get(`/api/stats/batch/${batch}`, { run_id: state.runId });
  const out = $('#stats-out');
  out.className = 'card';
  renderKV(out, {
    '批次': renderScore(data.batch),
    '计划数': renderScore(data.plan_count),
    '有效计划数': renderScore(data.quota_total),
    '录取数': renderScore(data.admitted_count),
    '完成率': formatRate(data.completion_rate, data.completion_rate_text),
    '未完成名额': renderScore(data.unfilled_quota),
    '剩余名额': renderScore(data.remaining_quota),
    '未完成计划数': renderScore(data.unfilled_plans),
    '填报人数': renderScore(data.volunteered_students),
    '未录人数': renderScore(data.unadmitted_students),
    '最低录取分': renderScore(data.min_score),
    '最高录取分': renderScore(data.max_score),
  });
  renderRows($('#batch-plans tbody'), data.plans || [], BATCH_PLAN_COLS);
}

async function loadSchoolStats() {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  const sid = $('#school-id').value.trim();
  if (!sid) throw new Error('请输入学校编号');
  const data = await API.get(`/api/stats/school/${encodeURIComponent(sid)}`, { run_id: state.runId });
  const out = $('#school-out');
  const overall = data.overall || {};
  out.className = 'card';
  renderKV(out, {
    '学校': `${data.school_id || ''} ${data.school || ''}`.trim(),
    '计划数': renderScore(overall.plan_count),
    '有效计划数': renderScore(overall.quota_total),
    '录取数': renderScore(overall.admitted_count),
    '完成率': formatRate(overall.completion_rate, overall.completion_rate_text),
    '未完成名额': renderScore(overall.unfilled_quota),
    '剩余名额': renderScore(overall.remaining_quota),
    '未完成计划数': renderScore(overall.unfilled_plans),
    '最低录取分': renderScore(overall.min_score),
    '最高录取分': renderScore(overall.max_score),
  });
  renderRows($('#school-batches tbody'), data.by_batch || [], schoolAggCols('batch'));
  renderRows($('#school-categories tbody'), data.by_category || [], schoolAggCols('category'));
  renderRows($('#school-plans tbody'), data.plans || [], SCHOOL_PLAN_COLS);
}

async function loadDistribution() {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  const batch = $('#stat-batch').value;
  const data = await API.get(`/api/distribution/${batch}`, { run_id: state.runId });
  renderDistribution($('#distribution tbody'), data);
  const lines = data.lines || {};
  $('#distribution-meta').textContent =
    `共 ${data.total ?? 0} 人；最低 ${renderScore(data.min_score)}；最高 ${renderScore(data.max_score)}；` +
    `控制线 L=${renderScore(lines.control_line)}；第一梯度线 G₁=${renderScore(lines.gradient_first)}；` +
    `Δ=${renderScore(lines.gradient_delta)}`;
}

async function exportCsv() {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  await API.download('/api/export/admissions.csv', { run_id: state.runId });
}

async function exportStatsCsv() {
  if (!state.runId) throw new Error('当前没有可用运行，请刷新页面重试');
  await API.download('/api/export/stats.csv', { run_id: state.runId });
}

// ---------- 案例对比 ----------

function renderCaseSide(el, data, otherVolunteers) {
  el.className = 'case-side';
  renderKV(el, {
    '考生': data.student_id,
    '姓名': renderScore(data.name),
    '初中': renderScore(data.junior_school),
    '总分': renderScore(data.score),
    '是否录取': data.admitted ? '是' : '否',
    '录取批次': renderScore(data.batch),
    '录取计划': renderScore(data.plan_id),
    '志愿序号': renderScore(data.volunteer_no),
  });
  const title = document.createElement('h3');
  title.textContent = '志愿处理';
  el.appendChild(title);
  const list = document.createElement('div');
  el.appendChild(list);
  renderVolunteers(list, data.volunteers || [], state.reasons, otherVolunteers);
}

async function loadCasePreset(caseId, sid) {
  const data = await API.get(`/api/cases/${encodeURIComponent(caseId)}`, { student_id: sid });
  renderCaseSide($('#case-before-out'), data.before, data.after.volunteers);
  renderCaseSide($('#case-after-out'), data.after, data.before.volunteers);
}

async function applyCasePreset(caseId) {
  const preset = CASE_PRESETS[caseId];
  if (!preset) return;
  await loadCasePreset(caseId, preset.sid);
}

// ---------- 事件绑定 ----------

$('#scale').addEventListener('change', e => {
  connectRun(e.target.value).catch(err => handleConnectError(err, true));
});
$('#btn-run').addEventListener('click', e => guard(e.currentTarget, () => executeBatches([1, 2, 3, 4])));
$('#btn-batch').addEventListener('click', e => guard(e.currentTarget, () => executeBatches([Number($('#batch-select').value)])));
$('#btn-student').addEventListener('click', e => guard(e.currentTarget, loadStudent));
$('#btn-plan').addEventListener('click', e => guard(e.currentTarget, () => loadPlan(1)));
$('#btn-quota').addEventListener('click', e => guard(e.currentTarget, loadQuotaAllocations));
$('#prev').addEventListener('click', e => guard(e.currentTarget, () => loadPlan(state.page - 1)));
$('#next').addEventListener('click', e => guard(e.currentTarget, () => loadPlan(state.page + 1)));
$('#btn-stats').addEventListener('click', e => guard(e.currentTarget, loadBatchStats));
$('#btn-dist').addEventListener('click', e => guard(e.currentTarget, loadDistribution));
$('#btn-export').addEventListener('click', e => guard(e.currentTarget, exportCsv));
$('#btn-export-stats').addEventListener('click', e => guard(e.currentTarget, exportStatsCsv));
$('#btn-school').addEventListener('click', e => guard(e.currentTarget, loadSchoolStats));
$('#case-preset').addEventListener('change', e => guard(e.currentTarget, () => applyCasePreset(e.target.value)));

$('#page-size').addEventListener('change', () => {
  if ($('#pid').value.trim()) {
    loadPlan(1).catch(err => showToast(err.message || String(err)));
  }
});

[['sid', 'btn-student'], ['pid', 'btn-plan'], ['quota-school', 'btn-quota'],
 ['quota-junior', 'btn-quota'], ['school-id', 'btn-school']]
  .forEach(([input, button]) => {
    $(`#${input}`).addEventListener('keydown', e => {
      if (e.key === 'Enter') $(`#${button}`).click();
    });
  });

boot();
