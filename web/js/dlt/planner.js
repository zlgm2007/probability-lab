/* 大乐透 · 模型与智能选号页：模型列表、预算校验、方案生成与渲染、展开/导出/保存、留档结算 */
'use strict';
/* ================================================================== 模型与智能选号 */
async function loadModels() {
  const data = await api('/models');
  state.models = data.models;
  state.keys = data.keys;
  const map = {};
  state.models.forEach((m) => { map[m.key] = m; });
  state.modelMap = map;
  renderModelGrid();
}

function renderModelGrid() {
  const grid = $('#modelGrid');
  if (!grid || !state.models.length) return;
  grid.innerHTML = state.models.map((m) => {
    const selected = state.planner.model === m.key;
    const pick = m.pick || { fronts: m.top_fronts ? m.top_fronts.slice(0, 5).sort((a, b) => a - b) : [], backs: m.top_backs ? m.top_backs.slice(0, 2).sort((a, b) => a - b) : [] };
    const pickHtml = pick.fronts.map((r) => ball(r, 'red', 'xs')).join('') +
      `<span class="sep"></span>` + pick.backs.map((b) => ball(b, 'blue', 'xs')).join('');
    return `<button type="button" class="model-item ${selected ? 'selected' : ''} ${m.key === 'ensemble' ? 'ensemble' : ''}" data-model="${m.key}" aria-pressed="${selected}">
      <div class="model-top">
        <span class="model-dot" style="background:${m.color}"></span>
        <span class="model-name">${m.name}</span>
        <span class="model-family">${m.family}</span>
      </div>
      <div class="model-desc">${m.desc}</div>
      <div class="model-pick"><span style="font-size:10.5px;color:var(--muted-2);margin-right:2px">当前首选</span>${pickHtml}</div>
    </button>`;
  }).join('');
}

function syncPlannerControls() {
  const p = state.planner;
  $('#budgetInput').value = p.budget;
  $$('#budgetChips .chip').forEach((c) => c.classList.toggle('active', Number(c.dataset.budget) === Number(p.budget)));
  $('#plannerAppended').checked = !!p.appended;
  const m = state.modelMap && state.modelMap[p.model];
  $('#modelSelectedTag').textContent = m ? `当前：${m.name}` : '';
  $$('#modelGrid .model-item').forEach((el) => {
    const on = el.dataset.model === p.model;
    el.classList.toggle('selected', on);
    el.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  updateBudgetHint();
}

function updateBudgetHint() {
  const raw = $('#budgetInput').value.trim();
  const b = Number(raw);
  const appended = $('#plannerAppended').checked;
  const unit = appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE;
  const hint = $('#budgetHint');
  // 切换追加时，预算输入框步进随之变化；若当前预算不是新单价的倍数，自动调整到最近合法值
  const input = $('#budgetInput');
  input.step = unit;
  input.min = unit;
  if (raw && Number.isFinite(b) && b >= unit && b % unit !== 0) {
    const fixed = Math.max(unit, Math.round(b / unit) * unit);
    input.value = fixed;
    $$('#budgetChips .chip').forEach((c) => c.classList.toggle('active', Number(c.dataset.budget) === Number(fixed)));
    return updateBudgetHint();
  }
  if (!raw || !Number.isFinite(b) || b < unit || b > 2000 || b % unit !== 0) {
    hint.innerHTML = `<span style="color:var(--red)">预算需为 ${unit}–2000 之间的${appended ? ' 3 的倍数（追加投注，3 元 / 注）' : '偶数（单注 2 元）'}。</span>`;
  } else {
    const n = b / unit;
    let extra = '';
    if (n >= DLT.BACK_PAIRS_TOTAL) extra = `已覆盖全部 66 个后区对子（每期必中至少 ¥${5 * Math.floor(n / DLT.BACK_PAIRS_TOTAL)} 七等奖）。`;
    else if (appended) extra = `覆盖全部 66 个后区对子需 66 注 / ¥198。`;
    else extra = `覆盖全部 66 个后区对子需 66 注 / ¥132。`;
    hint.textContent = `${b} 元 = ${n} 注 × ¥${unit}（${appended ? '追加投注，一、二等奖 ×1.8' : '基本投注'}）；${extra}`;
  }
}

async function ensurePlanner(force = false) {
  try {
    if (!state.models.length) await loadModels();
  } catch (e) { toast(e.message, true); return; }
  syncPlannerControls();
  if (!state.planner.loadedOnce || force) {
    await generatePlan();
  } else if (state.planner.plan && state.tab === 'planner') {
    initPlanChart(state.planner.plan);
  }
}

function validateBudget(raw, appended = false) {
  const s = String(raw).trim();
  const unit = appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE;
  if (!/^\d+$/.test(s)) return { error: '预算必须是整数金额（元）' };
  const b = Number(s);
  if (b < unit) return { error: `预算至少 ${unit} 元（1 注）` };
  if (b % unit !== 0) {
    return { error: appended ? '追加投注单注 3 元，预算必须为 3 的倍数（如 30、99、198）' : '单注 2 元，预算必须为 2 的倍数（如 10、100、200）' };
  }
  if (b > 2000) return { error: '演示上限为 2000 元；更大金额可按相同规则分批生成' };
  return { value: b };
}

function showPlanError(msg) {
  const el = $('#planError');
  if (!msg) { el.hidden = true; el.textContent = ''; return; }
  el.hidden = false;
  el.textContent = msg;
}

function freshSeed() {
  let s = Math.floor(Math.random() * 900000000) + 1000000;
  if (s === 20261226) s += 1;
  return s;
}

async function generatePlan(opts = {}) {
  const p = state.planner;
  const appended = $('#plannerAppended').checked;
  const check = validateBudget($('#budgetInput').value, appended);
  if (check.error) { showPlanError(check.error); return; }
  p.budget = check.value;
  p.appended = appended;
  // 每次生成都取新的随机种子：同一模型/预算下也会得到一组新的投注单（组号可追溯）
  p.seed = freshSeed();
  if (p.loading) { p.pending = true; if (opts.notify) p.pendingNotify = true; return; }
  p.loading = true;
  showPlanError('');
  const btn = $('#generateBtn');
  const resultEl = $('#planResult');
  const unit = appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE;
  btn.disabled = true;
  btn.dataset.old = btn.innerHTML;
  btn.innerHTML = '计算中 <span class="spinner" style="width:14px;height:14px;margin:0;border-width:2px;border-color:rgba(255,255,255,.4);border-top-color:#fff"></span>';
  if (!p.plan) {
    resultEl.innerHTML = `<div class="card empty-state"><div class="spinner"></div><p>正在根据「${(state.modelMap && state.modelMap[p.model] && state.modelMap[p.model].name) || p.model}」生成 ${p.budget / unit} 注组合…</p></div>`;
  } else {
    resultEl.classList.add('is-refreshing');
  }
  const seq = ++planSeq;
  try {
    const plan = await api('/plan', {
      method: 'POST',
      body: JSON.stringify({ model: p.model, budget: p.budget, appended: p.appended, seed: p.seed }),
    });
    if (seq !== planSeq) return;
    p.plan = plan;
    p.loadedOnce = true;
    p.expanded = false;
    renderPlan(plan);
    if (opts.notify) toast(`已按「${plan.model.name}」重新生成 ${plan.tickets_count} 注方案（组号 #${plan.seed}）`);
  } catch (e) {
    if (seq === planSeq) {
      showPlanError(e.message);
      if (!p.plan) {
        $('#planResult').innerHTML = `<div class="card empty-state"><p>生成失败：${e.message}</p></div>`;
      }
    }
  } finally {
    if (seq === planSeq) {
      p.loading = false;
      btn.disabled = false;
      if (btn.dataset.old) btn.innerHTML = btn.dataset.old;
      resultEl.classList.remove('is-refreshing');
      if (p.pending) {
        const notify = !!p.pendingNotify;
        p.pending = false;
        p.pendingNotify = false;
        generatePlan({ notify });
      }
    }
  }
}

function renderPlan(plan) {
  const model = plan.model;
  const m = plan.metrics;
  const pf = plan.portfolio;
  const N = plan.tickets_count;
  const pick = model.pick;
  const topFronts = pick.fronts.slice().sort((a, b) => a - b);
  const topBacks = pick.backs.slice().sort((a, b) => a - b);
  const unit = plan.unit_cost || (plan.appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE);

  disposeChart('chartPlanProbs');

  const metricCards = [
    {
      hl: true, label: '投入 · 注数',
      value: `${fmtMoney(m.cost, 0)}<small style="font-size:14px;color:var(--muted);font-weight:600"> / ${N} 注 × ¥${unit}${plan.appended ? '（追加）' : ''}</small>`,
      sub: `前区覆盖 ${pf.front_coverage}/35 · 后区覆盖 ${pf.back_coverage}/12 · 后区对子 ${pf.back_pairs_covered}/66 · 互不相同 ${pf.unique_tickets} 注`,
    },
    {
      label: '至少中一个奖的概率',
      value: fmtPct(m.p_any, 2),
      sub: pf.all_back_pairs_covered
        ? `后区对子全覆盖保底：至少 ¥${m.guaranteed_min_prize}（${m.min_back_pair_count} 注 × 七等奖 ¥5；仍至少净亏 ¥${m.cost - m.guaranteed_min_prize}）`
        : (N === 1 ? '单注精确值；覆盖全部 66 个后区对子需 66 注 / ¥132（追加 ¥198）'
          : `蒙特卡洛 ${fmtInt(m.n_sim)} 次模拟估算；覆盖全部 66 个后区对子需 66 注 / ¥132（追加 ¥198）`),
    },
    {
      label: '最终盈利的概率',
      value: fmtPct(m.p_profit, 2),
      sub: `回本概率 ${fmtPct(m.p_breakeven, 2)} · 模拟中位数返还 ${fmtMoney(m.median_payout, 0)}`,
    },
    {
      label: '期望返还（近 300 期浮动奖均值 + 当前固定奖表）',
      value: fmtMoney(m.expected_return, 2),
      sub: `期望净收益 <span class="neg" style="font-weight:650">${fmtSignedMoney(m.expected_profit)}</span> · 返还率 ${fmtPct(m.return_rate, 1)}`,
    },
    {
      label: '一等奖概率',
      value: oneIn(m.p_first),
      sub: `二等奖 ${oneIn(m.p_second)} · 三等奖约 ${oneIn(m.p_third_approx)}`,
    },
  ];
  const insIcons = { coverage: '覆', guarantee: '保', chance: '奖', expected: '期', profit: '盈', honest: '醒' };
  const modelMap = state.modelMap || {};
  const weights = model.weights || {};
  const weightRows = Object.entries(weights).sort((a, b) => b[1] - a[1]);
  const maxW = weightRows.length ? weightRows[0][1] : 1;

  const backCounts = pf.back_counts || {};
  const groupChips = [];
  for (let b = 1; b <= DLT.BACK_N; b++) {
    const c = backCounts[String(b)] || 0;
    if (c > 0) groupChips.push(`<span class="group-chip">${ball(b, 'blue', 'xs')}<b>×${c}</b></span>`);
  }

  const previewCount = state.planner.expanded ? Math.min(N, 300) : Math.min(N, 12);
  const ticketsHtml = plan.tickets.slice(0, previewCount).map((t) => `
    <div class="ticket-row">
      <span class="ticket-no">${String(t.no).padStart(2, '0')}</span>
      <span class="ticket-balls">${t.fronts.map((r) => ball(r, 'red', 'xs')).join('')}<span class="divider"></span>${t.backs.map((b) => ball(b, 'blue', 'xs')).join('')}</span>
    </div>`).join('');

  const hasMore = N > 12;
  const truncated = state.planner.expanded && N > 300;

  $('#planResult').innerHTML = `
    <div class="plan-top">
      <div class="plan-top-left">
        <div>
          <div class="plan-top-label">第 ${plan.next_draw.code} 期方案 · ${plan.next_draw.date} 周${plan.next_draw.week}${plan.appended ? ' · 追加投注' : ' · 基本投注'}</div>
          <div class="plan-top-title">${model.name} · 预算 ${fmtMoney(plan.budget, 0)}（${N} 注）</div>
          <div class="plan-top-sub">${model.desc}</div>
          <div class="plan-top-sub" style="opacity:.85">当前算法：${model.name} · 本次生成组号 <code>#${plan.seed}</code></div>
        </div>
      </div>
      <div class="plan-top-right">
        <div style="text-align:right">
          <div class="plan-top-label" style="text-align:right">模型首选（1 注）</div>
          <div class="balls" style="margin-top:5px;justify-content:flex-end">${topFronts.map((r) => ball(r, 'red', 'sm')).join('')}<span class="sep"></span>${topBacks.map((b) => ball(b, 'blue', 'sm')).join('')}</div>
        </div>
      </div>
    </div>

    <div class="plan-metrics">
      ${metricCards.map((c) => `<div class="metric ${c.hl ? 'hl' : ''}">
        <div class="m-label">${c.label}</div>
        <div class="m-value">${c.value}</div>
        <div class="m-sub">${c.sub}</div>
      </div>`).join('')}
    </div>

    <div class="plan-grid">
      <article class="card chart-card">
        <div class="card-head">
          <div>
            <div class="eyebrow">MODEL OUTPUT</div>
            <h3>号码概率分布</h3>
            <p class="card-sub">${model.key === 'uniform' ? '均匀随机模型对所有号码给出相同概率（前区 14.29%，后区 16.67%）。' : '柱高为该模型估计的“下期出现概率”；深色为前区 Top 5 与后区 Top 2。概率已归一化（前区合计 5，后区合计 2）。'}</p>
          </div>
        </div>
        <div class="chart" id="chartPlanProbs" style="height:368px"></div>
        <div class="mini-note"><b>模型逻辑：</b>${model.logic} <span style="color:var(--muted-2)">· 来源：${model.source}</span></div>
      </article>

      <article class="card">
        <div class="card-head">
          <div>
            <div class="eyebrow">DIAGNOSIS</div>
            <h3>方案诊断</h3>
          </div>
        </div>
        <div class="insight-list">
          ${plan.insights.map((it) => `<div class="insight-item ${it.kind}">
            <span class="ii-icon">${insIcons[it.kind] || '·'}</span>
            <div><b>${it.title}</b><br>${it.text}</div>
          </div>`).join('')}
        </div>
        <div style="margin-top:16px;padding-top:14px;border-top:1px dashed var(--line)">
          <div class="eyebrow" style="margin-bottom:8px">组合覆盖（覆盖越均衡，小奖分布越稳定）</div>
          <div class="coverage-bars">
            ${covRow('前区覆盖', pf.front_coverage, 35, 'red')}
            ${covRow('后区覆盖', pf.back_coverage, 12, 'blue')}
            ${covRow('前区对子', pf.pairs_covered, pf.pairs_total, 'gold')}
            ${covRow('后区对子', pf.back_pairs_covered, pf.back_pairs_total, 'gold')}
            ${covRow('前区三组合', pf.triples_covered, pf.triples_total, 'gold')}
          </div>
        </div>
        ${model.key === 'ensemble' && weightRows.length ? `
        <div style="margin-top:16px;padding-top:14px;border-top:1px dashed var(--line)">
          <div class="eyebrow" style="margin-bottom:8px">自适应权重（按历史滚动表现动态调整）</div>
          <div class="weight-bars">
            ${weightRows.map(([k, w]) => {
              const mm = modelMap[k] || { name: k, color: COLORS.muted };
              return `<div class="weight-row">
                <span class="wname">${mm.short || mm.name || k}</span>
                <span class="weight-track"><i style="width:${Math.max(2, (w / maxW) * 100)}%;background:${mm.color || COLORS.red}"></i></span>
                <span class="wval">${(w * 100).toFixed(1)}%</span>
              </div>`;
            }).join('')}
          </div>
          <div class="mini-note">权重由每期开奖后的对数似然优势更新（η=0.6，单模型下限 1%）；权重高代表历史对数似然更好，并不代表能预测下一期。</div>
        </div>` : ''}
      </article>
    </div>

    <article class="card tickets-card">
      <div class="tickets-head">
        <div>
          <div class="eyebrow">TICKETS</div>
          <h3>投注单 <span class="tag tag-gold">${N} 注 · ¥${fmtInt(plan.budget)}</span> <span class="tag tag-auto">算法：${model.name}</span>${plan.appended ? ' <span class="tag tag-red">追加投注</span>' : ''}</h3>
          <p class="card-sub">当前所选模型：<b>${model.name}</b>（${model.family}）· 本次生成组号 <code>#${plan.seed}</code>。每次点击「生成投注方案」或「换一组号码」都会按该模型的概率分布重新抽取一组新号码；后区按模型排序轮转分配${pf.all_back_pairs_covered ? '，66 个后区对子全部覆盖' : ''}；前区在加权采样池中贪心提高号码 / 对子 / 三组合覆盖；每注金额 ¥${unit}。</p>
        </div>
        <div class="tickets-actions">
          <button class="btn btn-soft btn-sm" data-action="reroll" title="保持当前算法与预算不变，按该模型概率分布重新抽取一组新号码">换一组号码</button>
          <button class="btn btn-soft btn-sm" data-action="export">导出 CSV</button>
          <button class="btn btn-soft btn-sm" data-action="save">保存本期预测</button>
        </div>
      </div>
      <div class="group-chips">${groupChips.join('')}</div>
      <div class="tickets-grid ${state.planner.expanded && N > 12 ? 'scroll' : ''}">${ticketsHtml}</div>
      <div class="tickets-more">
        ${hasMore ? `<button class="btn btn-text" data-action="expand">${state.planner.expanded ? '收起，只看前 12 注' : `展开全部 ${N} 注`}</button>` : ''}
      </div>
      <div class="tickets-foot">
        ${truncated ? `为避免页面卡顿，仅展示前 300 注；完整 ${N} 注请点击「导出 CSV」。` : ''}
        ${N >= 66 ? `本方案已覆盖全部 66 个后区对子，每期保底中 ${Math.floor(N / 66)} 注七等奖（¥${5 * Math.floor(N / 66)}），但绝大多数情况下小奖无法覆盖成本；请结合上面的期望净收益理性决策。` : '每一注都是等概率的 1 / 21,425,712（头奖）；模型只决定“选哪些组合”，不能改变摇奖概率。'}
      </div>
    </article>`;

  if (state.tab === 'planner') initPlanChart(plan);
}

function covRow(label, val, total, kind) {
  const w = Math.min(100, (val / total) * 100);
  return `<div class="cov-row">
    <span>${label}</span>
    <span class="cov-track ${kind === 'red' ? '' : kind}"><i style="width:${w.toFixed(2)}%"></i></span>
    <span class="cov-val">${fmtInt(val)}/${fmtInt(total)}</span>
  </div>`;
}

function initPlanChart(plan) {
  const el = document.getElementById('chartPlanProbs');
  if (!el || state.tab !== 'planner') return;
  const chart = getChart('chartPlanProbs');
  if (!chart) return;
  const model = plan.model;
  const frontProbs = model.front_probs.map((p) => +(p * 100).toFixed(3));
  const backProbs = model.back_probs.map((p) => +(p * 100).toFixed(3));
  const topFront = new Set(model.top_fronts.slice(0, 5));
  const topBack = new Set(model.top_backs.slice(0, 2));
  const frontLabels = Array.from({ length: DLT.FRONT_N }, (_, i) => pad2(i + 1));
  const backLabels = Array.from({ length: DLT.BACK_N }, (_, i) => pad2(i + 1));
  chart.setOption({
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const p = params[0];
        const isFront = p.seriesIndex === 0;
        const n = Number(p.name);
        const probs = isFront ? model.front_probs : model.back_probs;
        const val = probs[n - 1];
        return `<b>${isFront ? '前区 ' : '后区 '}${p.name}</b><br/>模型概率：${fmtPct(val, 3)}<br/>约等于 1 / ${fmtInt(Math.round(1 / val))}<br/>排名：第 ${(isFront ? model.front_rank : model.back_rank).indexOf(n) + 1} 位`;
      },
    },
    title: [
      { text: '前区 · 出现概率（深红 = Top 5）', left: 4, top: 2, textStyle: { fontSize: 12, fontWeight: 600, color: COLORS.muted, fontFamily: FONT } },
      { text: '后区 · 出现概率（深蓝 = Top 2）', left: 4, top: 196, textStyle: { fontSize: 12, fontWeight: 600, color: COLORS.muted, fontFamily: FONT } },
    ],
    grid: [
      { left: 46, right: 10, top: 34, height: 140 },
      { left: 46, right: 10, top: 228, height: 96 },
    ],
    xAxis: [
      { type: 'category', data: frontLabels, gridIndex: 0, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 9, color: COLORS.muted, interval: 0 } },
      { type: 'category', data: backLabels, gridIndex: 1, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 10, color: COLORS.muted, interval: 0 } },
    ],
    yAxis: [
      { type: 'value', gridIndex: 0, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } }, splitNumber: 3 },
      { type: 'value', gridIndex: 1, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } }, splitNumber: 2 },
    ],
    series: [
      {
        name: '前区概率', type: 'bar', xAxisIndex: 0, yAxisIndex: 0, data: frontProbs, barMaxWidth: 13,
        itemStyle: { color: (p) => (topFront.has(p.dataIndex + 1) ? COLORS.red : COLORS.softRed), borderRadius: [3, 3, 0, 0] },
        label: { show: true, position: 'top', fontSize: 9, color: COLORS.red, formatter: (p) => (topFront.has(p.dataIndex + 1) ? p.value.toFixed(1) : '') },
      },
      {
        name: '后区概率', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: backProbs, barMaxWidth: 22,
        itemStyle: { color: (p) => (topBack.has(p.dataIndex + 1) ? COLORS.blue : COLORS.softBlue), borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: 'top', fontSize: 10, color: COLORS.blue, formatter: (p) => (topBack.has(p.dataIndex + 1) ? p.value.toFixed(1) + '%' : '') },
      },
    ],
  }, true);
}

/* ------------------------------------------------------------------ 方案交互（保存 / 导出 / 展开 / 换一组） */
function onPlanAction(action) {
  const p = state.planner;
  if (!p.plan) return;
  if (action === 'expand') {
    p.expanded = !p.expanded;
    renderPlan(p.plan);
    if (p.expanded) {
      const card = $('.tickets-card');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  } else if (action === 'reroll') {
    generatePlan({ notify: true });
  } else if (action === 'export') {
    exportPlanCsv(p.plan);
  } else if (action === 'save') {
    savePlan();
  }
}

function exportPlanCsv(plan) {
  const unit = plan.unit_cost || 3;
  const rows = [['序号', '前区1', '前区2', '前区3', '前区4', '前区5', '后区1', '后区2', '金额(元)']];
  plan.tickets.forEach((t) => rows.push([t.no, ...t.fronts.map(pad2), ...t.backs.map(pad2), unit]));
  const csv = '\ufeff' + rows.map((r) => r.join(',')).join('\r\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `大乐透方案_${plan.next_draw.code}_${plan.model.name}_${plan.budget}元_${plan.tickets_count}注${plan.appended ? '_追加' : ''}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast(`已导出 ${plan.tickets_count} 注 CSV`);
}

async function savePlan() {
  const p = state.planner;
  if (!p.plan || p.saving) return;
  p.saving = true;
  const btn = $('[data-action="save"]');
  if (btn) btn.disabled = true;
  try {
    const res = await api('/predictions', {
      method: 'POST',
      body: JSON.stringify({
        model: p.plan.model_key, budget: p.plan.budget, appended: p.plan.appended,
        seed: p.seed,
        tickets: p.plan.tickets.map((t) => ({ fronts: t.fronts, backs: t.backs })),
      }),
    });
    state.predictions = res.items || [];
    state.archive.data = null;
    renderPredictions();
    toast(`已保存（大乐透）：第 ${res.record.target_issue} 期 · ${p.plan.model.name} · ¥${p.plan.budget} · ${res.record.tickets_count} 注${p.plan.appended ? ' · 追加' : ''}，可在「预测留档」查看盈亏`);
  } catch (e) {
    toast(e.message, true);
  } finally {
    p.saving = false;
    if (btn) btn.disabled = false;
  }
}

async function loadPredictions() {
  try {
    const res = await api('/predictions');
    state.predictions = res.items || [];
    renderPredictions();
  } catch (e) { /* 静默 */ }
}

function renderPredictions() {
  const el = $('#predictionList');
  if (!el) return;
  const items = state.predictions || [];
  if (!items.length) {
    el.innerHTML = '<div class="prediction-empty">还没有大乐透留档。在「智能选号」选择算法并生成投注方案后，点击投注单上的「保存本期预测」，该方案的完整投注单会记录到这里；下一期开奖后自动逐注结算并统计盈亏。</div>';
    return;
  }
  const shown = items.slice(0, 8);
  const more = items.length > shown.length
    ? `<div class="prediction-more">共 ${fmtInt(items.length)} 条记录，仅显示最近 ${shown.length} 条 · <button class="btn btn-text" data-goto="archive">查看全部 / 盈亏分析 / 导出 CSV</button></div>`
    : `<div class="prediction-more">共 ${fmtInt(items.length)} 条记录 · <button class="btn btn-text" data-goto="archive">到预测留档页查看盈亏 / 导出 CSV</button></div>`;
  el.innerHTML = shown.map((it) => {
    let resultHtml;
    if (it.evaluated && it.result) {
      const r = it.result;
      const win = r.profit > 0;
      resultHtml = `<span class="pi-result ${win ? 'win' : 'lose'}">${r.best_tier_name} · 中奖 ${r.winning_tickets} 注 · 奖金 ${fmtMoney(r.total_payout, 0)} · 盈亏 ${fmtSignedMoney(r.profit, 0)}</span>`;
    } else {
      resultHtml = `<span class="pi-result" style="color:var(--muted)">待第 ${it.target_issue} 期开奖</span>`;
    }
    return `<div class="prediction-item" data-pid="${it.id}" role="button" tabindex="0" title="点击查看该记录全部 ${it.tickets_count} 注预测明细">
      <div class="pi-main">
        <b>第 ${it.target_issue} 期</b>
        <span class="tag ${it.source === 'auto' ? 'tag-auto' : 'tag-gold'}">${it.model_name}</span>
        <span class="pi-meta">${fmtMoney(it.budget, 0)} · ${it.tickets_count} 注${it.appended ? ' · 追加' : ''} · ${it.source === 'auto' ? '自动' : '手动'}</span>
        <span class="balls">${it.pick_fronts.map((r) => ball(r, 'red', 'xs')).join('')}${it.pick_backs.map((b) => ball(b, 'blue', 'xs')).join('')}</span>
      </div>
      ${resultHtml}
    </div>`;
  }).join('') + more;
}

/* ------------------------------------------------------------------ 全部投注（批量：9 个模型全部预测并保存留档） */
async function generateAllPlans() {
  const p = state.planner;
  const appended = $('#plannerAppended').checked;
  const check = validateBudget($('#budgetInput').value, appended);
  if (check.error) { showPlanError(check.error); return; }
  if (p.batchLoading) return;
  p.budget = check.value;
  p.appended = appended;
  const unit = appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE;
  const seed = freshSeed();
  const btn = $('#generateAllBtn');
  const genBtn = $('#generateBtn');
  const box = $('#batchResult');
  const modelCount = state.models.length || 9;
  p.batchLoading = true;
  showPlanError('');
  btn.disabled = true;
  genBtn.disabled = true;
  btn.dataset.old = btn.innerHTML;
  btn.innerHTML = '批量投注中 <span class="spinner" style="width:14px;height:14px;margin:0;border-width:2px;border-color:rgba(255,255,255,.4);border-top-color:#fff"></span>';
  box.hidden = false;
  box.innerHTML = `<div class="card empty-state"><div class="spinner"></div><p>正在用全部 ${modelCount} 个模型按预算 ${fmtMoney(p.budget, 0)}（每模型 ${p.budget / unit} 注）生成方案并逐条保存留档…</p></div>`;
  box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  try {
    const res = await api('/plan_all', {
      method: 'POST',
      body: JSON.stringify({ budget: p.budget, appended: p.appended, seed }),
    });
    if (!res || !Array.isArray(res.plans) || !res.plans.length) throw new Error('批量投注返回数据异常');
    p.batch = res;
    state.predictions = res.items || state.predictions;
    state.archive.data = null;
    renderPredictions();
    renderBatch(res);
    toast(`全部投注完成：${res.models_count} 个模型 × ${res.budget / unit} 注（组号 #${res.seed}）已保存留档`);
  } catch (e) {
    box.hidden = true;
    box.innerHTML = '';
    showPlanError(e.message);
    toast(e.message, true);
  } finally {
    p.batchLoading = false;
    btn.disabled = false;
    genBtn.disabled = false;
    if (btn.dataset.old) btn.innerHTML = btn.dataset.old;
  }
}

function renderBatch(res) {
  const box = $('#batchResult');
  if (!box) return;
  const plans = res.plans || [];
  const unit = res.appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE;
  const N = Math.round(res.budget / unit);
  const totalTickets = N * plans.length;
  const totalCost = res.budget * plans.length;
  const pending = Number(res.summary && res.summary.pending) || 0;
  const previewLimit = 20;

  const cards = plans.map((plan) => {
    const m = plan.metrics;
    const model = plan.model;
    const pick = model.pick || { fronts: [], backs: [] };
    const preview = plan.tickets.slice(0, previewLimit).map((t) => `
      <div class="ticket-row">
        <span class="ticket-no">${String(t.no).padStart(2, '0')}</span>
        <span class="ticket-balls">${t.fronts.map((r) => ball(r, 'red', 'xs')).join('')}<span class="divider"></span>${t.backs.map((b) => ball(b, 'blue', 'xs')).join('')}</span>
      </div>`).join('');
    return `<article class="batch-model" data-model-key="${model.key}">
      <div class="bm-head">
        <span class="model-dot" style="background:${model.color}"></span>
        <span class="bm-name">${model.name}</span>
        <span class="model-family">${model.family}</span>
        <span class="bm-saved">已留档</span>
      </div>
      <div class="bm-pick"><span class="bm-pick-label">模型首选</span><span class="balls">${pick.fronts.map((r) => ball(r, 'red', 'xs')).join('')}${pick.backs.map((b) => ball(b, 'blue', 'xs')).join('')}</span></div>
      <div class="bm-stats">
        <div><span>投入 / 注数</span><b>${fmtMoney(m.cost, 0)} · ${plan.tickets_count} 注</b></div>
        <div><span>至少中奖概率</span><b>${fmtPct(m.p_any, 2)}</b></div>
        <div><span>期望净收益</span><b class="neg">${fmtSignedMoney(m.expected_profit)}</b></div>
        <div><span>后区对子覆盖</span><b>${plan.portfolio.back_pairs_covered}/66</b></div>
      </div>
      <details class="bm-details">
        <summary>预览投注单（前 ${Math.min(previewLimit, plan.tickets_count)} / ${plan.tickets_count} 注）</summary>
        <div class="bm-tickets">${preview}</div>
        ${plan.tickets_count > previewLimit ? `<div class="mini-note">仅预览前 ${previewLimit} 注；点击「查看完整方案」可在下方查看并导出全部 ${plan.tickets_count} 注。</div>` : ''}
      </details>
      <div class="bm-actions">
        <button class="btn btn-soft btn-sm" data-batch-action="view" data-model-key="${model.key}">查看完整方案</button>
        <button class="btn btn-soft btn-sm" data-batch-action="export" data-model-key="${model.key}">导出 CSV</button>
      </div>
    </article>`;
  }).join('');

  box.hidden = false;
  box.innerHTML = `
    <div class="batch-head">
      <div class="batch-head-left">
        <div class="eyebrow">BATCH BET · 全部投注</div>
        <div class="batch-title">第 ${res.next_draw.code} 期 · ${plans.length} 个模型批量方案</div>
        <div class="batch-sub">预算 ${fmtMoney(res.budget, 0)} / 模型 · 每个模型 ${N} 注 · 合计 ${plans.length * N} 注 / ${fmtMoney(totalCost, 0)}${res.appended ? ' · 追加投注（¥3 / 注）' : ''} · 本次组号 <code>#${res.seed}</code></div>
        <div class="batch-sub">${plans.length} 个模型已各自生成一组互不相同的投注单并写入大乐透「预测留档」（每个模型一条记录；同一期 / 预算 / 追加设置下再次批量投注会覆盖该模型旧记录；当前待开奖留档 ${fmtInt(pending)} 条）。</div>
      </div>
      <div class="batch-head-right">
        <button class="btn btn-gold btn-sm" data-batch-action="export-all">导出全部方案 CSV</button>
      </div>
    </div>
    <div class="batch-grid" style="--batch-cols:${plans.length <= 4 ? plans.length : 3}">${cards}</div>`;
}

function onBatchAction(action, modelKey) {
  const res = state.planner.batch;
  if (!res) return;
  if (action === 'export-all') { exportBatchCsv(res); return; }
  const plan = (res.plans || []).find((pl) => pl.model_key === modelKey);
  if (!plan) return;
  if (action === 'export') { exportPlanCsv(plan); return; }
  if (action === 'view') {
    const p = state.planner;
    p.plan = plan;
    p.seed = plan.seed;
    p.expanded = false;
    p.loadedOnce = true;
    p.model = plan.model_key;
    syncPlannerControls();
    renderPlan(plan);
    const card = $('#planResult');
    if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    toast(`已在下方展示「${plan.model.name}」的完整方案（${plan.tickets_count} 注）`);
  }
}

function exportBatchCsv(res) {
  const plans = res.plans || [];
  const unit = res.appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE;
  const rows = [['模型', '序号', '前区1', '前区2', '前区3', '前区4', '前区5', '后区1', '后区2', '金额(元)']];
  plans.forEach((plan) => {
    plan.tickets.forEach((t) => rows.push([plan.model.name, t.no, ...t.fronts.map(pad2), ...t.backs.map(pad2), unit]));
  });
  const csv = '\ufeff' + rows.map((r) => r.join(',')).join('\r\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  const total = plans.reduce((s, pl) => s + pl.tickets_count, 0);
  a.download = `大乐透全部投注_${res.next_draw.code}_${plans.length}模型_${res.budget}元_${total}注${res.appended ? '_追加' : ''}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast(`已导出全部 ${plans.length} 个模型共 ${fmtInt(total)} 注 CSV`);
}