/* 回测页：walk-forward 回测（每期 1 注 / 每期 N 注均衡组合）。
   两种数据形状：
   - 单注：/api/backtest（红球/蓝球命中、z 值、对数损失、权重演化）
   - 多注：/api/backtest_portfolio?budget=100（按预算生成组合，统计每期中奖率、每期返还、回报率） */
'use strict';
/* ================================================================== 回测 */
const BT_TIER_NAMES = { 1: '一等奖', 2: '二等奖', 3: '三等奖', 4: '四等奖', 5: '五等奖', 6: '六等奖', 7: '福运奖' };
const BT_SINGLE_HEAD = `<tr>
  <th>模型</th>
  <th class="num">红球 Top6 均中<small>随机 1.091</small></th>
  <th class="num">红球 z</th>
  <th class="num">蓝球命中率<small>随机 6.25%</small></th>
  <th class="num">蓝球 z</th>
  <th class="num">单注中奖率</th>
  <th class="num">回测回报率</th>
  <th class="num">红球对数损失<small>随机 10.228</small></th>
  <th>统计判定</th>
</tr>`;

function btSetText(id, text) {
  const el = $(id);
  if (el) el.textContent = text;
}

function applySingleChrome() {
  btSetText('#btSectionDesc', '严格滚动回测：每期只用该期之前的数据打分，先给出 Top6 红球 + Top1 蓝球，再揭示当期开奖并更新模型，杜绝“偷看未来”。');
  btSetText('#btTableTitle', '9 个模型的滚动成绩单');
  btSetText('#btTableSub', '样本量约 1,800 期：红球 Top6 平均命中数的标准误约 0.02，蓝球命中率的标准误约 0.57 个百分点；单期波动远大于模型差异。');
  $('#btTableHead').innerHTML = BT_SINGLE_HEAD;
  btSetText('#btChart1Title', '累计回报率：每期买 1 注（2 元）');
  btSetText('#btChart1Sub', '纵轴为累计（奖金 − 成本）/ 成本；长期都向 -100% 靠拢，差异主要来自个别四等奖。');
  btSetText('#btChart2Eyebrow', 'ADAPTIVE WEIGHTS');
  btSetText('#btChart2Title', '自适应集成权重演化');
  btSetText('#btChart2Sub', '每期开奖后按对数似然优势重新加权：逻辑回归逐步吸收绝大多数权重，其余模型降到 1% 下限。');
}

function applyPortfolioChrome(pf) {
  const th = pf.theory;
  const n = pf.tickets_per_draw;
  btSetText('#btSectionDesc', `每期用当期模型概率生成 ${n} 注互不相同的均衡覆盖票（与「智能选号」同一套组合算法，蓝球覆盖全部 16 个），再按当期开奖逐注结算。`);
  btSetText('#btTableTitle', `每期 ${n} 注（¥${pf.budget}）· 9 个模型滚动成绩单`);
  btSetText('#btTableSub', `共 ${fmtInt(pf.eval_count)} 期 × ${n} 注 = ${fmtInt(pf.eval_count * n)} 注；单注中奖率理论 6.71%，每期中奖注数理论 ${th.expected_winning_tickets_per_draw.toFixed(2)} 注，期望返还 ¥${th.expected_payout_per_draw.toFixed(2)}/期（ROI ${(th.expected_roi * 100).toFixed(1)}%）。`);
  $('#btTableHead').innerHTML = `<tr>
    <th>模型</th>
    <th class="num">每期中奖率</th>
    <th class="num">每期平均中奖注<small>理论 ${th.expected_winning_tickets_per_draw.toFixed(2)}</small></th>
    <th class="num">单注中奖率<small>理论 6.71%</small></th>
    <th class="num">平均每期返还<small>理论 ¥${th.expected_payout_per_draw.toFixed(2)}</small></th>
    <th class="num">返还中位数</th>
    <th class="num">回测回报率</th>
    <th class="num">盈利期占比</th>
    <th class="num">高等奖命中</th>
  </tr>`;
  btSetText('#btChart1Title', `累计回报率：每期 ${n} 注（¥${pf.budget}）`);
  btSetText('#btChart1Sub', '纵轴为累计（奖金 − 成本）/ 成本；除偶然中的高额奖级外，所有模型都向 −100% 靠拢。');
  btSetText('#btChart2Eyebrow', 'PAYOUT PER DRAW');
  btSetText('#btChart2Title', '每期返还：中位数 / P10 / P90（元）');
  const medMin = Math.min(...pf.models.map((m) => m.payout_median));
  const medMax = Math.max(...pf.models.map((m) => m.payout_median));
  const p90Min = Math.min(...pf.models.map((m) => m.payout_p90));
  const p90Max = Math.max(...pf.models.map((m) => m.payout_p90));
  btSetText('#btChart2Sub', `无论哪个模型，一半期数只拿回 ¥${btRange(medMin, medMax, (v) => v.toFixed(0))}（理论保底 ¥${th.guaranteed_min_payout || 0}），P90 也只有 ¥${btRange(p90Min, p90Max, (v) => v.toFixed(0))}，远低于 ¥${pf.budget} 成本线（红色虚线）；最大值由极少数大奖决定。`);
}

function btRange(a, b, fmt) {
  return Math.abs(a - b) < 1e-9 ? fmt(a) : `${fmt(a)} ~ ${fmt(b)}`;
}

async function ensureBacktest() {
  const mode = state.bt.mode;
  if (mode !== '1') {
    const cached = state.bt.data[mode];
    if (cached) {
      if (state.tab === 'backtest') renderPortfolioBacktest(cached);
    } else if (!state.bt.loading) {
      loadPortfolioBacktest(mode);
    }
    return;
  }
  if (!state.backtest) {
    try { await loadBacktest(); } catch (e) { toast(e.message, true); }
  } else if (state.tab === 'backtest') {
    renderBacktestCharts(state.backtest);
  }
}

async function loadBacktest() {
  const bt = await api('/api/backtest');
  state.backtest = bt;
  if (state.bt.mode === '1') renderBacktest(bt);
}

function setBtMode(tickets) {
  const mode = String(tickets);
  if (state.bt.mode === mode && !state.bt.loading) {
    const cached = state.bt.data[mode];
    if (mode === '1' && state.backtest) { renderBacktest(state.backtest); return; }
    if (cached) { renderPortfolioBacktest(cached); return; }
  }
  state.bt.mode = mode;
  $$('#btModeChips .chip').forEach((c) => c.classList.toggle('active', c.dataset.btTickets === mode));
  if (mode === '1') {
    if (state.backtest) renderBacktest(state.backtest);
    else loadBacktest().catch((e) => toast(e.message, true));
  } else if (state.bt.data[mode]) {
    renderPortfolioBacktest(state.bt.data[mode]);
  } else {
    loadPortfolioBacktest(mode);
  }
}

function showBtLoading(tickets, budget) {
  disposeChart('chartBtCum');
  disposeChart('chartBtWeights');
  $('#btSummary').innerHTML = `
    <div class="bt-hero">
      <div>
        <div class="eyebrow light">RUNNING · 每期 ${tickets} 注</div>
        <h3>正在跑「每期 ${tickets} 注 · ¥${budget}」滚动回测…</h3>
        <p>9 个模型 × 1,804 期 × 每期一组 ${tickets} 注组合在后台并行计算，首次约需 40 秒；完成后写入缓存，之后切换即时显示。</p>
      </div>
      <div class="bt-hero-stats">
        <div class="bt-hero-stat"><span>每期成本</span><b>¥${budget}</b></div>
        <div class="bt-hero-stat"><span>状态</span><b>计算中…</b></div>
      </div>
    </div>`;
  $('#btTableHead').innerHTML = BT_SINGLE_HEAD;
  $('#btTableBody').innerHTML = `<tr><td colspan="9" style="text-align:center;color:var(--muted);padding:22px 0">正在计算，请稍候…</td></tr>`;
  $('#btTableFoot').textContent = '';
}

async function loadPortfolioBacktest(tickets) {
  const budget = Number(tickets) * 2;
  state.bt.loading = true;
  showBtLoading(tickets, budget);
  try {
    const pf = await api(`/api/backtest_portfolio?budget=${budget}`);
    state.bt.data[tickets] = pf;
    if (state.bt.mode === String(tickets) && state.tab === 'backtest') renderPortfolioBacktest(pf);
  } catch (e) {
    toast(e.message, true);
    if (state.bt.mode === String(tickets)) {
      state.bt.mode = '1';
      $$('#btModeChips .chip').forEach((c) => c.classList.toggle('active', c.dataset.btTickets === '1'));
      if (state.backtest) renderBacktest(state.backtest);
    }
  } finally {
    state.bt.loading = false;
  }
}

function renderBacktest(bt) {
  applySingleChrome();
  const map = state.modelMap || {};
  const sigCount = bt.models.reduce((acc, m) => acc + (Math.abs(m.red_z) > 1.96 ? 1 : 0) + (Math.abs(m.blue_z) > 1.96 ? 1 : 0), 0);
  const strictCount = bt.models.reduce((acc, m) => acc + (Math.abs(m.red_z) > 2.77 ? 1 : 0) + (Math.abs(m.blue_z) > 2.77 ? 1 : 0), 0);
  const ens = bt.models.find((m) => m.key === 'ensemble');
  const logiW = bt.final_weights.logistic || 0;

  $('#btSummary').innerHTML = `
    <div class="bt-hero">
      <div>
        <div class="eyebrow light">VERDICT</div>
        <h3>结论：没有模型能稳定跑赢随机摇奖</h3>
        <p>在 <b>${bt.eval_start} ~ ${bt.eval_end}</b> 共 <b>${fmtInt(bt.eval_count)}</b> 期的滚动评估中，9 个模型的红球 Top6 平均命中在 <b>${Math.min(...bt.models.map((m) => m.red_avg_hits)).toFixed(3)} ~ ${Math.max(...bt.models.map((m) => m.red_avg_hits)).toFixed(3)}</b>（随机基线 1.091），蓝球命中率在 <b>${(Math.min(...bt.models.map((m) => m.blue_hit_rate)) * 100).toFixed(2)}% ~ ${(Math.max(...bt.models.map((m) => m.blue_hit_rate)) * 100).toFixed(2)}%</b>（随机 6.25%）。18 项 z 检验中 <b>${sigCount}</b> 项达到 5% 名义显著（纯随机下期望约 0.9 项），通过 Bonferroni 校正（|z|&gt;2.77）的有 <b>${strictCount}</b> 项。自适应集成最终把 <b>${(logiW * 100).toFixed(1)}%</b> 权重给了逻辑回归，但其红球 z=${ens.red_z.toFixed(2)}、蓝球 z=${ens.blue_z.toFixed(2)}，同样不显著。</p>
      </div>
      <div class="bt-hero-stats">
        <div class="bt-hero-stat"><span>滚动评估期数</span><b>${fmtInt(bt.eval_count)} 期</b></div>
        <div class="bt-hero-stat"><span>预热期数</span><b>${bt.warmup_draws} 期</b></div>
        <div class="bt-hero-stat"><span>名义显著 |z|&gt;1.96</span><b>${sigCount} / 18 项</b></div>
        <div class="bt-hero-stat"><span>校正后显著 |z|&gt;2.77</span><b>${strictCount} 项</b></div>
      </div>
    </div>`;

  $('#btTableBody').innerHTML = bt.models.map((m) => {
    const mm = map[m.key] || { color: COLORS.muted };
    const maxZ = Math.max(Math.abs(m.red_z), Math.abs(m.blue_z));
    let badge;
    if (maxZ > 2.77) badge = '<span class="z-badge sig">超过校正阈值</span>';
    else if (maxZ > 1.96) badge = '<span class="z-badge mid">名义 5% · 校正后不显著</span>';
    else badge = '<span class="z-badge ns">不显著</span>';
    const zColor = (z) => (Math.abs(z) > 1.96 ? 'color:var(--gold);font-weight:700' : 'color:var(--muted)');
    return `<tr class="${m.key === 'ensemble' ? 'row-ensemble' : ''}">
      <td><span class="model-cell"><span class="model-dot" style="background:${mm.color || COLORS.muted}"></span>${m.name}</span></td>
      <td class="num"><b>${m.red_avg_hits.toFixed(3)}</b></td>
      <td class="num" style="${zColor(m.red_z)}">${m.red_z >= 0 ? '+' : ''}${m.red_z.toFixed(2)}</td>
      <td class="num">${(m.blue_hit_rate * 100).toFixed(2)}%</td>
      <td class="num" style="${zColor(m.blue_z)}">${m.blue_z >= 0 ? '+' : ''}${m.blue_z.toFixed(2)}</td>
      <td class="num">${(m.any_prize_rate * 100).toFixed(2)}%</td>
      <td class="num" style="color:var(--red)">${(m.roi * 100).toFixed(1)}%</td>
      <td class="num">${m.ll_red.toFixed(3)}</td>
      <td>${badge}</td>
    </tr>`;
  }).join('');
  $('#btTableFoot').innerHTML = `回测区间：${bt.eval_start} ~ ${bt.eval_end}（共 ${fmtInt(bt.eval_count)} 期，预热 ${bt.warmup_draws} 期）。单注中奖率理论值 6.71%；表格按“每期 1 注（Top6 红 + Top1 蓝）”统计。回测回报率全部为大幅负值，因为头奖/二等奖在 1,800 期内几乎不可能命中，差异主要来自个别四等奖（¥200）与三等奖（¥3,000），不具统计意义。“名义显著”的 2 项均在蓝球，且经多重比较校正后消失。`;

  renderBacktestCharts(bt);
}

function tierFixedSum(m) {
  const t = (x) => Number(m.tier_counts[String(x)] || 0);
  return t(3) * 3000 + t(4) * 200 + t(5) * 10 + t(6) * 5 + t(7) * 5;
}

function renderPortfolioBacktest(pf) {
  applyPortfolioChrome(pf);
  const th = pf.theory;
  const ms = pf.models;
  const nTickets = pf.tickets_per_draw;
  const budget = pf.budget;
  const map = state.modelMap || {};
  const minOf = (fn) => Math.min(...ms.map(fn));
  const maxOf = (fn) => Math.max(...ms.map(fn));
  const hitMin = minOf((m) => m.draw_hit_rate);
  const twMin = minOf((m) => m.ticket_win_rate);
  const twMax = maxOf((m) => m.ticket_win_rate);
  const avgWMin = minOf((m) => m.avg_winning_tickets);
  const avgWMax = maxOf((m) => m.avg_winning_tickets);
  const pMin = minOf((m) => m.profit_draw_rate);
  const pMax = maxOf((m) => m.profit_draw_rate);
  const lucky = ms.filter((m) => ['1', '2', '3'].some((t) => Number(m.tier_counts[t] || 0) > 0));
  const floatingOf = (m) => (Number(m.tier_counts['1'] || 0) + Number(m.tier_counts['2'] || 0) > 0
    ? Math.max(0, m.payout_total - tierFixedSum(m)) : 0);
  const luckyNames = lucky.map((m) => {
    const parts = ['1', '2', '3'].filter((t) => Number(m.tier_counts[t] || 0) > 0)
      .map((t) => `${BT_TIER_NAMES[t]} ×${m.tier_counts[t]}`);
    const floating = floatingOf(m);
    const floatingText = floating > 0 ? `（浮动奖金 ¥${fmtInt(Math.round(floating))}）` : '';
    return `${m.name} ${parts.join('、')}${floatingText}`;
  });
  const perModelTickets = pf.eval_count * nTickets;
  const pSecond = 1 - Math.pow(1 - 15 / 17721088, perModelTickets);
  const roisEx = ms.map((m) => (m.payout_total - floatingOf(m) - m.cost_total) / m.cost_total);
  const exMin = Math.min(...roisEx);
  const exMax = Math.max(...roisEx);
  const hasFloating = ms.some((m) => floatingOf(m) > 0);
  const luckyText = lucky.length
    ? `命中三等奖及以上的模型：${luckyNames.join('；')}。${hasFloating
      ? `其中一、二等奖是极小概率的运气——每期 ${nTickets} 注连续 ${fmtInt(pf.eval_count)} 期共 ${fmtInt(perModelTickets)} 注，命中 1 注二等奖的概率也只有约 ${(pSecond * 100).toFixed(1)}%，不代表模型更准；剔除浮动奖后，9 个模型的回报率全部回落到 <b>${(exMin * 100).toFixed(1)}% ~ ${(exMax * 100).toFixed(1)}%</b>。`
      : '三等奖为单注 ¥3,000 的固定奖。'}`
    : `没有任何模型命中三等奖及以上，回报率全部为负（${(exMin * 100).toFixed(1)}% ~ ${(exMax * 100).toFixed(1)}%）。`;

  $('#btSummary').innerHTML = `
    <div class="bt-hero">
      <div>
        <div class="eyebrow light">VERDICT · 每期 ${nTickets} 注（¥${budget}）</div>
        <h3>中奖率 100% ≠ 赚钱：每期都中奖，但 ${(100 - pMin * 100).toFixed(1)}% 以上的期数在亏钱</h3>
        <p>在 <b>${pf.eval_start} ~ ${pf.eval_end}</b> 共 <b>${fmtInt(pf.eval_count)}</b> 期、每期 <b>${nTickets} 注（¥${budget}，合计 ${fmtInt(pf.eval_count * nTickets)} 注 / 成本 ¥${fmtInt(pf.eval_count * budget)}）</b>的滚动评估中：${nTickets} 注覆盖全部 16 个蓝球，<b>每期中奖率 ${(hitMin * 100).toFixed(0)}%</b>（每期至少 ${Math.floor(nTickets / 16)} 注六等奖，保底 ¥${th.guaranteed_min_payout}）；单注中奖率 <b>${(twMin * 100).toFixed(2)}% ~ ${(twMax * 100).toFixed(2)}%</b>、每期平均中奖 <b>${avgWMin.toFixed(2)} ~ ${avgWMax.toFixed(2)} 注</b>，与理论值（6.71% / ${th.expected_winning_tickets_per_draw.toFixed(2)} 注）吻合。但每期返还中位数只有 <b>¥${btRange(minOf((m) => m.payout_median), maxOf((m) => m.payout_median), (v) => v.toFixed(0))}</b>，盈利期占比仅 <b>${(pMin * 100).toFixed(2)}% ~ ${(pMax * 100).toFixed(2)}%</b>，也就是 <b>${(100 - pMin * 100).toFixed(1)}% 以上的期数都在亏钱</b>；理论期望返还 ¥${th.expected_payout_per_draw.toFixed(2)}/期，对应 ROI ${(th.expected_roi * 100).toFixed(1)}%。${luckyText}</p>
      </div>
      <div class="bt-hero-stats">
        <div class="bt-hero-stat"><span>每期中奖率（保底）</span><b>${(hitMin * 100).toFixed(0)}%</b></div>
        <div class="bt-hero-stat"><span>每期平均中奖注数</span><b>${avgWMin.toFixed(2)} ~ ${avgWMax.toFixed(2)} 注</b></div>
        <div class="bt-hero-stat"><span>每期返还中位数</span><b>¥${btRange(minOf((m) => m.payout_median), maxOf((m) => m.payout_median), (v) => v.toFixed(0))} / 成本 ¥${budget}</b></div>
        <div class="bt-hero-stat"><span>理论期望返还</span><b>¥${th.expected_payout_per_draw.toFixed(2)} · ROI ${(th.expected_roi * 100).toFixed(1)}%</b></div>
      </div>
    </div>`;

  $('#btTableBody').innerHTML = ms.map((m) => {
    const mm = map[m.key] || { color: COLORS.muted };
    const highs = ['1', '2', '3'].filter((t) => Number(m.tier_counts[t] || 0) > 0).map((t) => {
      const c = Number(m.tier_counts[t]);
      const money = t === '3' ? ` · ¥${fmtInt(c * 3000)}` : '';
      return `${BT_TIER_NAMES[t]} ×${c}${money}`;
    });
    const floatTotal = Math.max(0, m.payout_total - tierFixedSum(m));
    const highHtml = highs.length
      ? `<span style="color:var(--gold);font-weight:650">${highs.join('、')}</span>${Number(m.tier_counts['1'] || 0) + Number(m.tier_counts['2'] || 0) > 0 ? `<small style="color:var(--muted)"> 浮动 ¥${fmtInt(Math.round(floatTotal))}</small>` : ''}`
      : '<span style="color:var(--muted)">—</span>';
    const roiPos = m.roi > 0;
    return `<tr class="${m.key === 'ensemble' ? 'row-ensemble' : ''}">
      <td><span class="model-cell"><span class="model-dot" style="background:${mm.color || COLORS.muted}"></span>${m.name}</span></td>
      <td class="num"><b>${(m.draw_hit_rate * 100).toFixed(1)}%</b></td>
      <td class="num">${m.avg_winning_tickets.toFixed(2)}</td>
      <td class="num">${(m.ticket_win_rate * 100).toFixed(2)}%</td>
      <td class="num">¥${m.avg_payout_per_draw.toFixed(2)}</td>
      <td class="num">¥${m.payout_median.toFixed(0)}</td>
      <td class="num" style="${roiPos ? 'color:var(--gold);font-weight:700' : 'color:var(--red)'}">${m.roi >= 0 ? '+' : ''}${(m.roi * 100).toFixed(1)}%</td>
      <td class="num">${(m.profit_draw_rate * 100).toFixed(2)}%<small style="color:var(--muted)"> (${m.profit_draws}/${m.n_draws})</small></td>
      <td>${highHtml}</td>
    </tr>`;
  }).join('');
  $('#btTableFoot').innerHTML = `回测区间：${pf.eval_start} ~ ${pf.eval_end}（共 ${fmtInt(pf.eval_count)} 期，预热 ${pf.warmup_draws} 期）。每期用该期模型概率生成 ${nTickets} 注互不相同、蓝球覆盖全部 16 个的单式票（与「智能选号」同一个组合算法），按当期官方开奖逐注结算；一等奖、二等奖按当期官方单注奖金，其余为固定奖。理论上每期 ${nTickets} 注应中 ${th.expected_winning_tickets_per_draw.toFixed(2)} 注、期望返还 ¥${th.expected_payout_per_draw.toFixed(2)}（ROI ${(th.expected_roi * 100).toFixed(1)}%）；实测中奖注数与之吻合，但 ${(100 - pMin * 100).toFixed(1)}% 以上的期数亏损${hasFloating ? '，“回报率为正”的模型只是撞上了二等奖的偶然命中' : ''}。`;

  renderPortfolioCharts(pf);
}

function drawBtCumChart(bt) {
  const chartCum = getChart('chartBtCum');
  if (!chartCum) return;
  const first = bt.models[0];
  const x = first.cum_roi_series.map((p) => p.issue);
  const series = bt.models.map((m) => ({
    name: m.name, type: 'line', data: m.cum_roi_series.map((p) => +(p.v * 100).toFixed(2)),
    smooth: 0.15, symbol: 'none', lineStyle: { width: m.key === 'ensemble' ? 3 : 1.5, color: m.color, opacity: m.key === 'ensemble' ? 1 : 0.8 }, z: m.key === 'ensemble' ? 5 : 2,
  }));
  chartCum.setOption({
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...TOOLTIP, trigger: 'axis',
      formatter: (ps) => {
        const rows = ps.slice().sort((a, b) => b.value - a.value).map((p) => `${p.marker}${p.seriesName}：<b>${p.value.toFixed(1)}%</b>`).join('<br/>');
        return `<b>${ps[0].axisValue} 期之后</b><br/>${rows}`;
      },
    },
    legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 10, itemHeight: 8, textStyle: { fontSize: 10.5, color: COLORS.muted }, pageIconColor: '#8a8172', pageIconInactiveColor: '#d5ccbd', pageIconSize: 9, pageTextStyle: { color: 'transparent' } },
    grid: { left: 48, right: 14, top: 48, bottom: 26 },
    xAxis: { type: 'category', data: x, boundaryGap: false, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: Math.max(0, Math.floor(x.length / 7) - 1), formatter: (v) => shortIssue(v) } },
    yAxis: { type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
    series,
  }, true);
}

function renderBacktestCharts(bt) {
  if (state.tab !== 'backtest') return;
  const map = state.modelMap || {};
  drawBtCumChart(bt);

  // 权重演化（仅单注模式）
  const chartW = getChart('chartBtWeights');
  if (chartW) {
    const hist = bt.weight_history || [];
    const keys = Object.keys(bt.final_weights || {});
    const x = hist.map((h) => h.issue);
    const series = keys.map((k) => {
      const mm = map[k] || { name: k, color: COLORS.muted };
      return {
        name: mm.name || k, type: 'line', stack: 'total', symbol: 'none', smooth: 0.1,
        data: hist.map((h) => +((h.weights[k] || 0) * 100).toFixed(2)),
        lineStyle: { width: 0.8, color: mm.color }, itemStyle: { color: mm.color }, areaStyle: { opacity: 0.72, color: mm.color },
        emphasis: { focus: 'series' },
      };
    });
    chartW.setOption({
      textStyle: { fontFamily: FONT },
      tooltip: {
        ...TOOLTIP, trigger: 'axis',
        formatter: (ps) => {
          const rows = ps.slice().filter((p) => p.value > 0.05).sort((a, b) => b.value - a.value).map((p) => `${p.marker}${p.seriesName}：<b>${p.value.toFixed(1)}%</b>`).join('<br/>');
          return `<b>${ps[0].axisValue} 期</b><br/>${rows}`;
        },
      },
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 10, itemHeight: 8, textStyle: { fontSize: 10.5, color: COLORS.muted }, pageIconColor: '#8a8172', pageIconInactiveColor: '#d5ccbd', pageIconSize: 9, pageTextStyle: { color: 'transparent' } },
      grid: { left: 44, right: 14, top: 48, bottom: 26 },
      xAxis: { type: 'category', data: x, boundaryGap: false, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: Math.max(0, Math.floor(x.length / 6) - 1), formatter: (v) => shortIssue(v) } },
      yAxis: { type: 'value', min: 0, max: 100, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series,
    }, true);
  }
}

function renderPortfolioCharts(pf) {
  if (state.tab !== 'backtest') return;
  const map = state.modelMap || {};
  drawBtCumChart(pf);

  const chartPay = getChart('chartBtWeights');
  if (!chartPay) return;
  const ms = pf.models;
  const names = ms.map((m) => (map[m.key] && (map[m.key].short || map[m.key].name)) || m.name);
  const mkBar = (label, fn, color, extra = {}) => ({
    name: label, type: 'bar', barMaxWidth: 9, itemStyle: { color, borderRadius: [2, 2, 0, 0] }, data: ms.map(fn), ...extra,
  });
  const medianSeries = mkBar('中位返还', (m) => +m.payout_median.toFixed(0), COLORS.gold);
  medianSeries.markLine = {
    silent: true, symbol: 'none',
    lineStyle: { color: COLORS.red, type: 'dashed', width: 1.4 },
    label: { formatter: `每期成本 ¥${pf.budget}`, position: 'insideEndTop', fontSize: 10, color: COLORS.red },
    data: [{ yAxis: pf.budget }],
  };
  const series = [
    medianSeries,
    mkBar('P10', (m) => +m.payout_p10.toFixed(0), COLORS.softRed),
    mkBar('P90', (m) => +m.payout_p90.toFixed(0), COLORS.blue),
  ];
  chartPay.setOption({
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: (ps) => {
        const rows = ps.map((p) => `${p.marker}${p.seriesName}：<b>¥${p.value}</b>`).join('<br/>');
        return `<b>${ps[0].axisValue}</b><br/>${rows}<br/><span style="opacity:.7">每期成本 ¥${pf.budget}</span>`;
      },
    },
    legend: { top: 0, left: 0, itemWidth: 10, itemHeight: 8, textStyle: { fontSize: 10.5, color: COLORS.muted } },
    grid: { left: 44, right: 12, top: 46, bottom: 52 },
    xAxis: { type: 'category', data: names, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: 0, rotate: 28 } },
    yAxis: { type: 'value', max: Math.ceil(pf.budget * 1.15), axisLabel: { formatter: '¥{value}', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
    series,
  }, true);
}
