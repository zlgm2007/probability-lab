/* 事件绑定与启动 */
'use strict';
/* ================================================================== 初始化 / 事件绑定 */
function bindEvents() {
  $$('.nav-btn').forEach((b) => b.addEventListener('click', () => switchTab(b.dataset.tab)));
  document.addEventListener('click', (e) => {
    const goto = e.target.closest('[data-goto]');
    if (goto) {
      e.preventDefault();
      switchTab(goto.dataset.goto);
    }
  });

  // 总览频次切换
  $('#freqSwitch').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-freq]');
    if (!btn) return;
    state.freqKind = btn.dataset.freq;
    $$('#freqSwitch .seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
    renderOverviewFreq();
  });

  // 模型卡片
  $('#modelGrid').addEventListener('click', (e) => {
    const card = e.target.closest('[data-model]');
    if (!card) return;
    const key = card.dataset.model;
    if (state.planner.model === key) return;
    state.planner.model = key;
    syncPlannerControls();
    if (state.tab === 'planner') generatePlan({ notify: true });
  });

  // 预算快捷
  $('#budgetChips').addEventListener('click', (e) => {
    const chip = e.target.closest('[data-budget]');
    if (!chip) return;
    $('#budgetInput').value = chip.dataset.budget;
    $$('#budgetChips .chip').forEach((c) => c.classList.toggle('active', c === chip));
    updateBudgetHint();
    generatePlan({ notify: true });
  });
  $('#budgetInput').addEventListener('input', () => {
    const raw = $('#budgetInput').value.trim();
    $$('#budgetChips .chip').forEach((c) => c.classList.toggle('active', c.dataset.budget === raw));
    updateBudgetHint();
    showPlanError('');
  });
  $('#budgetInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') generatePlan({ notify: true }); });
  $('#plannerSpecial').addEventListener('change', () => {
    state.planner.special = $('#plannerSpecial').checked;
    if (state.tab === 'planner') generatePlan({ notify: true });
  });
  $('#generateBtn').addEventListener('click', () => generatePlan({ notify: true }));
  $('#generateAllBtn').addEventListener('click', () => generateAllPlans());

  // 方案按钮
  $('#planResult').addEventListener('click', (e) => {
    const act = e.target.closest('[data-action]');
    if (act) onPlanAction(act.dataset.action);
  });
  // 全部投注（批量）结果区按钮
  $('#batchResult').addEventListener('click', (e) => {
    const act = e.target.closest('[data-batch-action]');
    if (act) onBatchAction(act.dataset.batchAction, act.dataset.modelKey);
  });
  $('#refreshPredictions').addEventListener('click', loadPredictions);

  // 加注模拟
  $('#curveModelSelect').addEventListener('change', () => {
    state.curve.model = $('#curveModelSelect').value;
    loadCurve();
  });
  $('#curveSpecial').addEventListener('change', () => {
    state.curve.special = $('#curveSpecial').checked;
    loadCurve();
  });
  $('#curveTable').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-curve-budget]');
    if (!btn) return;
    const b = Number(btn.dataset.curveBudget);
    const cur = state.curve;
    state.planner.model = cur.model;
    state.planner.budget = b;
    state.planner.special = cur.special;
    state.planner.seed = undefined;
    syncPlannerControls();
    switchTab('planner');
    ensurePlanner(true);
  });

  // 走势
  $('#trendWindowChips').addEventListener('click', (e) => {
    const chip = e.target.closest('[data-window]');
    if (!chip) return;
    const w = chip.dataset.window === 'all' ? 'all' : Number(chip.dataset.window);
    loadTrends(w);
  });

  // 预测留档：筛选 / 刷新 / 导出 CSV
  $('#archiveRefresh').addEventListener('click', loadArchive);
  $('#archiveExport').addEventListener('click', exportArchiveCsv);
  ['#archiveModel', '#archiveState', '#archiveSource'].forEach((sel) => {
    $(sel).addEventListener('change', loadArchive);
  });
  $('#archiveIssue').addEventListener('keydown', (e) => { if (e.key === 'Enter') loadArchive(); });
  $('#archiveIssue').addEventListener('input', debounce(loadArchive, 350));

  // 预测留档：点击整行 / 键盘回车查看该记录的全部预测明细；点击「删除」弹确认框
  $('#archiveTableBody').addEventListener('click', (e) => {
    const del = e.target.closest('[data-delete-pid]');
    if (del) {
      e.preventDefault();
      e.stopPropagation();
      openDeleteConfirm(del.dataset.deletePid);
      return;
    }
    const row = e.target.closest('tr[data-pid]');
    if (row) openArchiveDetail(row.dataset.pid);
  });
  $('#archiveTableBody').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    if (e.target.closest('button')) return;
    const row = e.target.closest('tr[data-pid]');
    if (!row) return;
    e.preventDefault();
    openArchiveDetail(row.dataset.pid);
  });
  $('#archiveModalClose').addEventListener('click', closeArchiveDetail);
  $('#archiveModalExport').addEventListener('click', exportArchiveDetailCsv);
  $('#archiveModalDelete').addEventListener('click', () => {
    if (state.archive.detailPid) openDeleteConfirm(state.archive.detailPid);
  });
  $('#archiveModal').addEventListener('click', (e) => {
    if (e.target.id === 'archiveModal') closeArchiveDetail();
  });
  $('#archiveDeleteCancel').addEventListener('click', closeDeleteConfirm);
  $('#archiveDeleteConfirm').addEventListener('click', confirmDeleteArchive);
  $('#archiveDeleteModal').addEventListener('click', (e) => {
    if (e.target.id === 'archiveDeleteModal') closeDeleteConfirm();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (!$('#archiveDeleteModal').hidden) { closeDeleteConfirm(); return; }
    closeArchiveDetail();
  });
  // 智能选号页「最近预测留档」列表同样支持点击查看明细
  $('#predictionList').addEventListener('click', (e) => {
    const item = e.target.closest('.prediction-item[data-pid]');
    if (item) openArchiveDetail(item.dataset.pid);
  });
  $('#predictionList').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const item = e.target.closest('.prediction-item[data-pid]');
    if (!item) return;
    e.preventDefault();
    openArchiveDetail(item.dataset.pid);
  });

  // 回测：每期注数切换
  $('#btModeChips').addEventListener('click', (e) => {
    const chip = e.target.closest('[data-bt-tickets]');
    if (!chip) return;
    setBtMode(chip.dataset.btTickets);
  });

  // 检查更新（手动抓取官网新开奖并重算模型）
  $('#refreshBtn').addEventListener('click', refreshDataNow);

  // 规则
  $('#prizeModeToggle').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-special]');
    if (!btn) return;
    state.rulesSpecial = btn.dataset.special === '1';
    renderRulesPrize();
  });

  window.addEventListener('resize', debounce(resizeVisibleCharts, 140));
}

async function init() {
  bindEvents();
  // 先加载总览与模型（不阻塞渲染）
  const overviewPromise = loadOverview().catch((e) => {
    $('#dataStatus').textContent = '数据加载失败';
    toast(e.message, true);
  });
  const modelsPromise = loadModels().catch((e) => toast(e.message, true));
  await Promise.all([overviewPromise, modelsPromise]);
  loadPredictions();
  const hash = (location.hash || '').replace('#', '');
  switchTab(TAB_LOADERS[hash] ? hash : 'overview');
}

document.addEventListener('DOMContentLoaded', init);
