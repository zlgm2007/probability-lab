/* 模型与智能选号页：模型列表、预算校验、方案生成与渲染、展开/导出/保存、留档结算 */
'use strict';
/* ================================================================== 模型与智能选号 */
async function loadModels() {
  const data = await api('/api/models');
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
    const pick = m.pick || { reds: m.top_reds ? m.top_reds.slice(0, 6).sort((a, b) => a - b) : [], blue: m.top_blues ? m.top_blues[0] : null };
    const pickHtml = pick.reds.map((r) => ball(r, 'red', 'xs')).join('') +
      (pick.blue ? `<span class="sep"></span>${ball(pick.blue, 'blue', 'xs')}` : '');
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
  $('#plannerSpecial').checked = !!p.special;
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
  const hint = $('#budgetHint');
  if (!raw || !Number.isFinite(b) || b < 2 || b > 2000 || b % 2 !== 0) {
    hint.innerHTML = '<span style="color:var(--red)">预算需为 2–2000 之间的偶数（单注 2 元，须为 2 的倍数）。</span>';
  } else {
    hint.textContent = `${b} 元 = ${b / 2} 注 × ¥2；` + (b >= 32
      ? `已足够覆盖全部 16 个蓝球（${b / 2 >= 16 ? '将自动全蓝覆盖，必中至少 ¥5' : ''}）。`
      : '单注 2 元；单注 < ¥32 时无法覆盖全部 16 个蓝球。');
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

function validateBudget(raw) {
  const s = String(raw).trim();
  if (!/^\d+$/.test(s)) return { error: '预算必须是整数金额（元）' };
  const b = Number(s);
  if (b < 2) return { error: '预算至少 2 元（1 注）' };
  if (b % 2 !== 0) return { error: '单注 2 元，预算必须为 2 的倍数（如 10、100、200）' };
  if (b > 2000) return { error: '演示上限为 2000 元（1000 注）；更大金额可按相同规则分批生成' };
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
  if (s === 20261221) s += 1;
  return s;
}

async function generatePlan(opts = {}) {
  const p = state.planner;
  const check = validateBudget($('#budgetInput').value);
  if (check.error) { showPlanError(check.error); return; }
  p.budget = check.value;
  p.special = $('#plannerSpecial').checked;
  // 每次生成都取新的随机种子：同一模型/预算下也会得到一组新的投注单（组号可追溯）
  p.seed = freshSeed();
  if (p.loading) { p.pending = true; if (opts.notify) p.pendingNotify = true; return; }
  p.loading = true;
  showPlanError('');
  const btn = $('#generateBtn');
  const resultEl = $('#planResult');
  btn.disabled = true;
  btn.dataset.old = btn.innerHTML;
  btn.innerHTML = '计算中 <span class="spinner" style="width:14px;height:14px;margin:0;border-width:2px;border-top-color:#fff;border-color:rgba(255,255,255,.4);border-top-color:#fff"></span>';
  if (!p.plan) {
    resultEl.innerHTML = `<div class="card empty-state"><div class="spinner"></div><p>正在根据「${(state.modelMap && state.modelMap[p.model] && state.modelMap[p.model].name) || p.model}」生成 ${p.budget / 2} 注组合…</p></div>`;
  } else {
    resultEl.classList.add('is-refreshing');
  }
  const seq = ++planSeq;
  try {
    const plan = await api('/api/plan', {
      method: 'POST',
      body: JSON.stringify({ model: p.model, budget: p.budget, special: p.special, seed: p.seed }),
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
  const topReds = pick.reds.slice().sort((a, b) => a - b);

  // 清除旧图表
  disposeChart('chartPlanProbs');

  const metricCards = [
    {
      hl: true, label: '投入 · 注数',
      value: `${fmtMoney(m.cost, 0)}<small style="font-size:14px;color:var(--muted);font-weight:600"> / ${N} 注</small>`,
      sub: `红球覆盖 ${pf.red_coverage}/33 · 蓝球覆盖 ${pf.blue_coverage}/16 · 互不相同 ${pf.unique_tickets} 注`,
    },
    {
      label: '至少中一个奖的概率',
      value: fmtPct(m.p_any, 2),
      sub: pf.all_blues_covered
        ? `全蓝覆盖保底：至少 ¥${m.guaranteed_min_prize}（仍至少净亏 ¥${m.cost - m.guaranteed_min_prize}）`
        : (N === 1 ? '单注精确值；覆盖全部 16 个蓝球需 16 注 / ¥32'
          : `蒙特卡洛 ${fmtInt(m.n_sim)} 次模拟估算；覆盖全部 16 个蓝球需 16 注 / ¥32`),
    },
    {
      label: '最终盈利的概率',
      value: fmtPct(m.p_profit, 2),
      sub: `回本概率 ${fmtPct(m.p_breakeven, 2)} · 模拟中位数返还 ${fmtMoney(m.median_payout, 0)}`,
    },
    {
      label: '期望返还（按历史浮动奖均值）',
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

  const blueCounts = pf.blue_counts || {};
  const groupChips = [];
  for (let b = 1; b <= 16; b++) {
    const c = blueCounts[String(b)] || 0;
    if (c > 0) groupChips.push(`<span class="group-chip">${ball(b, 'blue', 'xs')}<b>×${c}</b></span>`);
  }

  const previewCount = state.planner.expanded ? Math.min(N, 300) : Math.min(N, 12);
  const ticketsHtml = plan.tickets.slice(0, previewCount).map((t) => `
    <div class="ticket-row">
      <span class="ticket-no">${String(t.no).padStart(2, '0')}</span>
      <span class="ticket-balls">${t.reds.map((r) => ball(r, 'red', 'xs')).join('')}<span class="divider"></span>${ball(t.blue, 'blue', 'xs')}</span>
    </div>`).join('');

  const hasMore = N > 12;
  const truncated = state.planner.expanded && N > 300;

  $('#planResult').innerHTML = `
    <div class="plan-top">
      <div class="plan-top-left">
        <div>
          <div class="plan-top-label">第 ${plan.next_draw.code} 期方案 · ${plan.next_draw.date} 周${plan.next_draw.week}${plan.special ? ' · 特别规定' : ''}</div>
          <div class="plan-top-title">${model.name} · 预算 ${fmtMoney(plan.budget, 0)}（${N} 注）</div>
          <div class="plan-top-sub">${model.desc}</div>
          <div class="plan-top-sub" style="opacity:.85">当前算法：${model.name} · 本次生成组号 <code>#${plan.seed}</code></div>
        </div>
      </div>
      <div class="plan-top-right">
        <div style="text-align:right">
          <div class="plan-top-label" style="text-align:right">模型首选（1 注）</div>
          <div class="balls" style="margin-top:5px;justify-content:flex-end">${topReds.map((r) => ball(r, 'red', 'sm')).join('')}${ball(pick.blue, 'blue', 'sm')}</div>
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
            <p class="card-sub">${model.key === 'uniform' ? '均匀随机模型对所有号码给出相同概率（红球 18.18%，蓝球 6.25%）。' : '柱高为该模型估计的“下期出现概率”；深色为红球 Top 6 与蓝球 Top 1。概率已归一化（红球合计 6，蓝球合计 1）。'}</p>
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
            ${covRow('红球覆盖', pf.red_coverage, 33, 'red')}
            ${covRow('蓝球覆盖', pf.blue_coverage, 16, 'blue')}
            ${covRow('红球对子', pf.pairs_covered, pf.pairs_total, 'gold')}
            ${covRow('红球三组合', pf.triples_covered, pf.triples_total, 'gold')}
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
          <div class="mini-note">权重由每期开奖后的对数似然优势更新（η=0.6，单模型下限 1%）。逻辑回归权重最高，但从回测看并不代表它能预测下一期。</div>
        </div>` : ''}
      </article>
    </div>

    <article class="card tickets-card">
      <div class="tickets-head">
        <div>
          <div class="eyebrow">TICKETS</div>
          <h3>投注单 <span class="tag tag-gold">${N} 注 · ¥${fmtInt(plan.budget)}</span> <span class="tag tag-auto">算法：${model.name}</span></h3>
          <p class="card-sub">当前所选模型：<b>${model.name}</b>（${model.family}）· 本次生成组号 <code>#${plan.seed}</code>。每次点击「生成投注方案」或「换一组号码」都会按该模型的概率分布重新抽取一组新号码（同一模型同一预算下也会变化）；蓝球按模型排序轮转分配${pf.all_blues_covered ? '，16 个蓝球全部覆盖' : ''}；红球在加权采样池中贪心提高号码/对子/三组合覆盖；每注金额 2 元。</p>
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
        ${N > 16 ? `本方案共投入 ¥${fmtInt(plan.budget)}，覆盖全部 16 个蓝球保证至少一注六等奖，但绝大多数情况下小奖无法覆盖成本；请结合上面的期望净收益理性决策。` : '每一注都是等概率的 1 / 17,721,088（头奖）；模型只决定“选哪些组合”，不能改变摇奖概率。'}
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
  const redProbs = model.red_probs.map((p) => +(p * 100).toFixed(3));
  const blueProbs = model.blue_probs.map((p) => +(p * 100).toFixed(3));
  const topRed = new Set(model.top_reds.slice(0, 6));
  const topBlue = new Set(model.top_blues.slice(0, 1));
  const redLabels = Array.from({ length: 33 }, (_, i) => pad2(i + 1));
  const blueLabels = Array.from({ length: 16 }, (_, i) => pad2(i + 1));
  chart.setOption({
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const p = params[0];
        const isRed = p.seriesIndex === 0;
        const n = isRed ? Number(p.name) : Number(p.name);
        const probs = isRed ? model.red_probs : model.blue_probs;
        const val = probs[n - 1];
        return `<b>${isRed ? '红球 ' : '蓝球 '}${p.name}</b><br/>模型概率：${fmtPct(val, 3)}<br/>约等于 1 / ${fmtInt(Math.round(1 / val))}<br/>排名：第 ${(isRed ? model.red_rank : model.blue_rank).indexOf(n) + 1} 位`;
      },
    },
    title: [
      { text: '红球 · 出现概率（深红 = Top 6）', left: 4, top: 2, textStyle: { fontSize: 12, fontWeight: 600, color: COLORS.muted, fontFamily: FONT } },
      { text: '蓝球 · 出现概率（深蓝 = Top 1）', left: 4, top: 196, textStyle: { fontSize: 12, fontWeight: 600, color: COLORS.muted, fontFamily: FONT } },
    ],
    grid: [
      { left: 46, right: 10, top: 34, height: 140 },
      { left: 46, right: 10, top: 228, height: 96 },
    ],
    xAxis: [
      { type: 'category', data: redLabels, gridIndex: 0, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 9, color: COLORS.muted, interval: 0 } },
      { type: 'category', data: blueLabels, gridIndex: 1, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 10, color: COLORS.muted, interval: 0 } },
    ],
    yAxis: [
      { type: 'value', gridIndex: 0, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } }, splitNumber: 3 },
      { type: 'value', gridIndex: 1, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } }, splitNumber: 2 },
    ],
    series: [
      {
        name: '红球概率', type: 'bar', xAxisIndex: 0, yAxisIndex: 0, data: redProbs, barMaxWidth: 13,
        itemStyle: { color: (p) => (topRed.has(p.dataIndex + 1) ? COLORS.red : COLORS.softRed), borderRadius: [3, 3, 0, 0] },
        label: { show: true, position: 'top', fontSize: 9, color: COLORS.red, formatter: (p) => (topRed.has(p.dataIndex + 1) ? p.value.toFixed(1) : '') },
      },
      {
        name: '蓝球概率', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: blueProbs, barMaxWidth: 22,
        itemStyle: { color: (p) => (topBlue.has(p.dataIndex + 1) ? COLORS.blue : COLORS.softBlue), borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: 'top', fontSize: 10, color: COLORS.blue, formatter: (p) => (topBlue.has(p.dataIndex + 1) ? p.value.toFixed(1) + '%' : '') },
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
  const rows = [['序号', '红球1', '红球2', '红球3', '红球4', '红球5', '红球6', '蓝球', '金额(元)']];
  plan.tickets.forEach((t) => rows.push([t.no, ...t.reds.map(pad2), pad2(t.blue), 2]));
  const csv = '\ufeff' + rows.map((r) => r.join(',')).join('\r\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `双色球方案_${plan.next_draw.code}_${plan.model.name}_${plan.budget}元_${plan.tickets_count}注.csv`;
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
    const res = await api('/api/predictions', {
      method: 'POST',
      body: JSON.stringify({
        model: p.plan.model_key, budget: p.plan.budget, special: p.plan.special,
        seed: p.seed,
        tickets: p.plan.tickets.map((t) => ({ reds: t.reds, blue: t.blue })),
      }),
    });
    state.predictions = res.items || [];
    state.archive.data = null;
    renderPredictions();
    toast(`已保存：第 ${res.record.target_issue} 期 · ${p.plan.model.name} · ¥${p.plan.budget} · ${res.record.tickets_count} 注，可在「预测留档」查看明细`);
  } catch (e) {
    toast(e.message, true);
  } finally {
    p.saving = false;
    if (btn) btn.disabled = false;
  }
}

async function loadPredictions() {
  try {
    const res = await api('/api/predictions');
    state.predictions = res.items || [];
    renderPredictions();
  } catch (e) { /* 静默 */ }
}

function renderPredictions() {
  const el = $('#predictionList');
  if (!el) return;
  const items = state.predictions || [];
  if (!items.length) {
    el.innerHTML = '<div class="prediction-empty">还没有留档。在「智能选号」选择算法并生成投注方案后，点击投注单上的「保存本期预测」，该方案的完整投注单（10 / 50 / 100 注……）会记录到这里；下一期开奖后自动逐注结算。</div>';
    return;
  }
  const shown = items.slice(0, 8);
  const more = items.length > shown.length
    ? `<div class="prediction-more">共 ${fmtInt(items.length)} 条记录，仅显示最近 ${shown.length} 条 · <button class="btn btn-text" data-goto="archive">查看全部 / 导出 CSV</button></div>`
    : `<div class="prediction-more">共 ${fmtInt(items.length)} 条记录 · <button class="btn btn-text" data-goto="archive">到预测留档页查看明细 / 导出 CSV</button></div>`;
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
        <span class="pi-meta">${fmtMoney(it.budget, 0)} · ${it.tickets_count} 注${it.special ? ' · 特别规定' : ''} · ${it.source === 'auto' ? '自动' : '手动'}</span>
        <span class="balls">${it.pick_reds.map((r) => ball(r, 'red', 'xs')).join('')}${ball(it.pick_blue, 'blue', 'xs')}</span>
      </div>
      ${resultHtml}
    </div>`;
  }).join('') + more;
}

/* ------------------------------------------------------------------ 全部投注（批量：9 个模型全部预测并保存留档） */
async function generateAllPlans() {
  const p = state.planner;
  const check = validateBudget($('#budgetInput').value);
  if (check.error) { showPlanError(check.error); return; }
  if (p.batchLoading) return;
  p.budget = check.value;
  p.special = $('#plannerSpecial').checked;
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
  box.innerHTML = `<div class="card empty-state"><div class="spinner"></div><p>正在用全部 ${modelCount} 个模型按预算 ${fmtMoney(p.budget, 0)}（每模型 ${p.budget / 2} 注）生成方案并逐条保存留档…</p></div>`;
  box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  try {
    const res = await api('/api/plan_all', {
      method: 'POST',
      body: JSON.stringify({ budget: p.budget, special: p.special, seed }),
    });
    if (!res || !Array.isArray(res.plans) || !res.plans.length) throw new Error('批量投注返回数据异常');
    p.batch = res;
    state.predictions = res.items || state.predictions;
    state.archive.data = null;
    renderPredictions();
    renderBatch(res);
    toast(`全部投注完成：${res.models_count} 个模型 × ${res.budget / 2} 注（组号 #${res.seed}）已保存留档`);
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
  const N = res.budget / 2;
  const totalTickets = N * plans.length;
  const totalCost = res.budget * plans.length;
  const pending = Number(res.summary && res.summary.pending) || 0;
  const previewLimit = 20;

  const cards = plans.map((plan) => {
    const m = plan.metrics;
    const model = plan.model;
    const pick = model.pick || { reds: [], blue: null };
    const preview = plan.tickets.slice(0, previewLimit).map((t) => `
      <div class="ticket-row">
        <span class="ticket-no">${String(t.no).padStart(2, '0')}</span>
        <span class="ticket-balls">${t.reds.map((r) => ball(r, 'red', 'xs')).join('')}<span class="divider"></span>${ball(t.blue, 'blue', 'xs')}</span>
      </div>`).join('');
    return `<article class="batch-model" data-model-key="${model.key}">
      <div class="bm-head">
        <span class="model-dot" style="background:${model.color}"></span>
        <span class="bm-name">${model.name}</span>
        <span class="model-family">${model.family}</span>
        <span class="bm-saved">已留档</span>
      </div>
      <div class="bm-pick"><span class="bm-pick-label">模型首选</span><span class="balls">${pick.reds.map((r) => ball(r, 'red', 'xs')).join('')}${pick.blue ? ball(pick.blue, 'blue', 'xs') : ''}</span></div>
      <div class="bm-stats">
        <div><span>投入 / 注数</span><b>${fmtMoney(m.cost, 0)} · ${plan.tickets_count} 注</b></div>
        <div><span>至少中奖概率</span><b>${fmtPct(m.p_any, 2)}</b></div>
        <div><span>期望净收益</span><b class="neg">${fmtSignedMoney(m.expected_profit)}</b></div>
        <div><span>蓝球覆盖</span><b>${plan.portfolio.blue_coverage}/16</b></div>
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
        <div class="batch-sub">预算 ${fmtMoney(res.budget, 0)} / 模型 · 每个模型 ${N} 注 · 合计 ${plans.length * N} 注 / ${fmtMoney(totalCost, 0)}${res.special ? ' · 按特别规定演算' : ''} · 本次组号 <code>#${res.seed}</code></div>
        <div class="batch-sub">${plans.length} 个模型已各自生成一组互不相同的投注单并写入「预测留档」（每个模型一条记录；同一期 / 预算 / 特别规定下再次批量投注会覆盖该模型旧记录；当前待开奖留档 ${fmtInt(pending)} 条）。</div>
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
  const rows = [['模型', '序号', '红球1', '红球2', '红球3', '红球4', '红球5', '红球6', '蓝球', '金额(元)']];
  plans.forEach((plan) => {
    plan.tickets.forEach((t) => rows.push([plan.model.name, t.no, ...t.reds.map(pad2), pad2(t.blue), 2]));
  });
  const csv = '\ufeff' + rows.map((r) => r.join(',')).join('\r\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  const total = plans.reduce((s, pl) => s + pl.tickets_count, 0);
  a.download = `双色球全部投注_${res.next_draw.code}_${plans.length}模型_${res.budget}元_${total}注.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast(`已导出全部 ${plans.length} 个模型共 ${fmtInt(total)} 注 CSV`);
}
