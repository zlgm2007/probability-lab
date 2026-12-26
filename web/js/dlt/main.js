/* 体彩 · 大乐透 · 概率实验室 — 入口：事件绑定与初始化 */
'use strict';

function initDlt() {
  // 顶部导航
  $('#mainNav').addEventListener('click', (e) => {
    const btn = e.target.closest('.nav-btn');
    if (btn) switchTab(btn.dataset.tab);
  });
  // 全局跳转按钮（data-goto）
  document.addEventListener('click', (e) => {
    const go = e.target.closest('[data-goto]');
    if (!go) return;
    if (go.tagName === 'A') e.preventDefault();
    switchTab(go.dataset.goto);
  });
  $('#refreshBtn').addEventListener('click', refreshDataNow);

  // ---------------- 总览：前区 / 后区频率切换
  $('#freqSwitch').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-freq]');
    if (!btn) return;
    state.freqKind = btn.dataset.freq;
    $$('#freqSwitch .seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
    renderOverviewFreq();
  });

  // ---------------- 智能选号
  $('#modelGrid').addEventListener('click', (e) => {
    const item = e.target.closest('.model-item');
    if (!item) return;
    if (state.planner.model === item.dataset.model && state.planner.plan) return;
    state.planner.model = item.dataset.model;
    syncPlannerControls();
    generatePlan({ notify: false });
  });
  $('#budgetChips').addEventListener('click', (e) => {
    const chip = e.target.closest('.chip');
    if (!chip) return;
    $('#budgetInput').value = chip.dataset.budget;
    updateBudgetHint();
    $$('#budgetChips .chip').forEach((c) => c.classList.toggle('active', c === chip));
  });
  $('#budgetInput').addEventListener('input', () => {
    updateBudgetHint();
    const b = Number($('#budgetInput').value);
    $$('#budgetChips .chip').forEach((c) => c.classList.toggle('active', Number(c.dataset.budget) === b));
  });
  $('#plannerAppended').addEventListener('change', () => {
    updateBudgetHint();
    state.planner.appended = $('#plannerAppended').checked;
    // 若曲线页还没改过，保持两页追加开关一致
    if ($('#curveAppended') && !$('#curveAppended').dataset.touched) {
      $('#curveAppended').checked = state.planner.appended;
      state.curve.appended = state.planner.appended;
    }
  });
  $('#generateBtn').addEventListener('click', () => generatePlan({ notify: true }));
  $('#generateAllBtn').addEventListener('click', generateAllPlans);
  $('#planResult').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-action]');
    if (btn) onPlanAction(btn.dataset.action);
  });
  $('#batchResult').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-batch-action]');
    if (btn) onBatchAction(btn.dataset.batchAction, btn.dataset.modelKey);
  });
  $('#refreshPredictions').addEventListener('click', async () => {
    await loadPredictions();
    toast('已刷新大乐透留档记录');
  });
  $('#predictionList').addEventListener('click', (e) => {
    if (e.target.closest('[data-goto]')) return;
    const item = e.target.closest('.prediction-item');
    if (item) openArchiveDetail(item.dataset.pid);
  });
  $('#predictionList').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const item = e.target.closest('.prediction-item');
    if (item) { e.preventDefault(); openArchiveDetail(item.dataset.pid); }
  });

  // ---------------- 加注模拟
  $('#curveModelSelect').addEventListener('change', () => {
    state.curve.model = $('#curveModelSelect').value;
    loadCurve();
  });
  $('#curveAppended').addEventListener('change', () => {
    $('#curveAppended').dataset.touched = '1';
    state.curve.appended = $('#curveAppended').checked;
    loadCurve();
  });
  $('#curveTable').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-curve-budget]');
    if (!btn) return;
    const p = state.planner;
    p.model = state.curve.model;
    p.budget = Number(btn.dataset.curveBudget);
    p.appended = !!state.curve.appended;
    p.loadedOnce = false;
    switchTab('planner');
    generatePlan({ notify: true });
  });

  // ---------------- 走势分析
  $('#trendWindowChips').addEventListener('click', (e) => {
    const chip = e.target.closest('.chip');
    if (!chip) return;
    state.trendWindow = chip.dataset.window === 'all' ? 'all' : Number(chip.dataset.window);
    $$('#trendWindowChips .chip').forEach((c) => c.classList.toggle('active', c === chip));
    loadTrends();
  });

  // ---------------- 算法回测：每期投注方式切换
  $('#btModeChips').addEventListener('click', (e) => {
    const chip = e.target.closest('.chip');
    if (!chip) return;
    const mode = chip.dataset.btTickets;
    if (state.bt.mode === mode && state.bt.data[mode]) return;
    state.bt.mode = mode;
    loadBacktest();
  });

  // ---------------- 预测留档
  $('#archiveModel').addEventListener('change', loadArchive);
  ['archiveState', 'archiveSource', 'archiveAppended'].forEach((id) => {
    $(`#${id}`).addEventListener('change', loadArchive);
  });
  $('#archiveIssue').addEventListener('input', debounce(() => { if (state.tab === 'archive') loadArchive(); }, 350));
  $('#archiveRefresh').addEventListener('click', async () => {
    await loadArchive();
    toast('已刷新大乐透留档记录');
  });
  $('#archiveExport').addEventListener('click', () => {
    window.location.href = `${API_BASE}/api/dlt/predictions/export${archiveQuery()}`;
    toast('正在导出当前筛选结果 CSV…');
  });
  $('#archiveTableBody').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-arch-action]');
    if (!btn) return;
    const tr = btn.closest('tr');
    const pid = tr && tr.dataset.pid;
    if (!pid) return;
    if (btn.dataset.archAction === 'detail') {
      openArchiveDetail(pid);
    } else if (btn.dataset.archAction === 'delete') {
      const it = (state.archive.data && state.archive.data.items || []).find((x) => String(x.id) === String(pid));
      if (it) openDeleteConfirm(it);
    }
  });
  $('#archiveModalClose').addEventListener('click', closeArchiveDetail);
  $('#archiveModal').addEventListener('click', (e) => { if (e.target.id === 'archiveModal') closeArchiveDetail(); });
  $('#archiveModalExport').addEventListener('click', () => {
    const pid = state.archive.detailPid;
    if (!pid) return;
    window.location.href = `${API_BASE}/api/dlt/predictions/tickets.csv?id=${encodeURIComponent(pid)}`;
    toast('正在导出该记录全部投注明细 CSV…');
  });
  $('#archiveModalDelete').addEventListener('click', () => {
    const d = state.archive.detail;
    if (!d) return;
    if (!$('#archiveDeleteModal').hidden) { closeDeleteConfirm(); return; }
    openDeleteConfirm({
      id: d.id, target_issue: d.target_issue, model_name: d.model_name,
      tickets_count: d.tickets_count, budget: d.budget, appended: d.appended, evaluated: d.evaluated,
    });
    $('#archiveDeleteModal').classList.add('on-top');
  });
  $('#archiveDeleteCancel').addEventListener('click', () => {
    closeDeleteConfirm();
    $('#archiveDeleteModal').classList.remove('on-top');
  });
  $('#archiveDeleteConfirm').addEventListener('click', () => {
    confirmDelete().finally(() => $('#archiveDeleteModal').classList.remove('on-top'));
  });
  $('#archiveDeleteModal').addEventListener('click', (e) => {
    if (e.target.id === 'archiveDeleteModal') { closeDeleteConfirm(); $('#archiveDeleteModal').classList.remove('on-top'); }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (!$('#archiveDeleteModal').hidden) { closeDeleteConfirm(); $('#archiveDeleteModal').classList.remove('on-top'); }
      else if (!$('#archiveModal').hidden) closeArchiveDetail();
    }
  });

  // ---------------- 规则玩法：奖级表模式切换
  $('#prizeModeToggle').addEventListener('click', (e) => {
    const btn = e.target.closest('.seg-btn');
    if (!btn) return;
    state.rulesMode = btn.dataset.mode;
    renderRulesPrize();
  });

  // ---------------- 窗口尺寸变化
  window.addEventListener('resize', debounce(resizeVisibleCharts, 150));

  // ---------------- 初始化
  const tab = (location.hash || '').replace('#', '');
  switchTab(TAB_LOADERS[tab] ? tab : 'overview');
  // 预热留档列表（智能选号页下方的“最近预测留档”）
  loadPredictions();
  // 预热模型列表，便于各页复用
  loadModels().then(() => {
    if (state.tab === 'planner') initPlanChartIfLoaded();
  }).catch(() => {});
}

function initPlanChartIfLoaded() {
  if (state.planner.plan && state.tab === 'planner') {
    syncPlannerControls();
    initPlanChart(state.planner.plan);
  }
}

document.addEventListener('DOMContentLoaded', initDlt);