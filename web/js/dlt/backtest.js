/* 大乐透 · 算法回测页：单注回测 + 每期 N 注组合回测 */
'use strict';
/* ================================================================== 算法回测 */
function ensureBacktest() {
  loadBacktest();
}

function currentBtMode() {
  return state.bt.mode || '1';
}

async function loadBacktest() {
  const mode = currentBtMode();
  const bt = state.bt;
  $$('#btModeChips .chip').forEach((c) => c.classList.toggle('active', c.dataset.btTickets === mode));
  if (bt.data[mode]) {
    renderBacktest(mode, bt.data[mode]);
    return;
  }
  if (bt.loading) return;
  bt.loading = true;
  const busy = $('#btSummary');
  if (busy) {
    busy.innerHTML = `<div class="card empty-state"><div class="spinner"></div><p>${mode === '1'
      ? '正在读取 9 个模型的滚动回测结果（每期 1 注 · ¥2）…'
      : `正在计算「每期 ${mode} 注 · ¥${mode * 2}」组合回测：${mode <= 50 ? '约 1 分钟' : '约 2 分钟'}（每期用当期模型概率重新生成 ${mode} 注均衡覆盖票并逐注结算，首次计算后会缓存）…`}</p></div>`;
  }
  try {
    const data = mode === '1'
      ? await api('/backtest')
      : await api(`/backtest_portfolio?budget=${mode * 2}`);
    bt.data[mode] = data;
    if (state.tab === 'backtest' && currentBtMode() === mode) renderBacktest(mode, data);
  } catch (e) {
    toast(e.message, true);
    if (busy) busy.innerHTML = `<div class="card empty-state"><p>回测加载失败：${e.message}</p></div>`;
  } finally {
    bt.loading = false;
  }
}

function renderBacktest(mode, data) {
  if (state.tab !== 'backtest') return;
  if (mode === '1') renderSingleBacktest(data);
  else renderPortfolioBacktest(mode, data);
}

/* ------------------------------------------------------------------ 单注回测 */
function renderSingleBacktest(b) {
  const base = b.baselines || {};
  const n = b.eval_count;
  const models = b.models;
  const uni = models.find((m) => m.key === 'uniform') || models[0];
  $('#btSectionDesc').innerHTML = `严格滚动回测：每期只用该期之前的数据打分，先给出前区 Top5 + 后区 Top2，再揭示当期开奖并更新模型，杜绝“偷看未来”。评估区间为 B、C 规则时代（9 奖级 → 现行 7 奖级），旧 A 时代（6 奖级）只用于预热。`;
  $('#btModeChips').dataset.mode = '1';

  // 顶部结论
  const sig = models.filter((m) => m.key !== 'uniform' && m.key !== 'ensemble' && (Math.abs(m.front_z) >= 2.77 || Math.abs(m.back_z) >= 2.77));
  const anySig = sig.length > 0;
  const best = models.reduce((a, m) => (m.front_avg_hits > a.front_avg_hits ? m : a), models[0]);
  const bestRoi = models.reduce((a, m) => (m.roi > a.roi ? m : a), models[0]);
  const ens = models.find((m) => m.key === 'ensemble');
  $('#btSummary').innerHTML = `
    <div class="bt-hero">
      <div class="bt-hero-main ${anySig ? 'warn' : 'ok'}">
        <div class="eyebrow light">${anySig ? 'SIGNAL DETECTED · 需复核' : 'NO SIGNIFICANT EDGE · 结论'}</div>
        <h3>${anySig
          ? `有 ${sig.length} 个模型的前区/后区命中 z 值超过 Bonferroni 阈值 2.77，需要先排查数据或实现是否引入偏差；在确认之前不应视为“模型有效”。`
          : '9 个模型都没有显著跑赢随机：前区 Top5 与后区 Top2 的命中数都在随机波动范围内。'}</h3>
        <p>评估 ${fmtInt(n)} 期（${b.eval_start} – ${b.eval_end}，预热 ${fmtInt(b.warmup_draws)} 期）· 单注 2 元。
        前区随机基线 <b>${base.front_mean.toFixed(3)}</b> 个 / 后区随机基线 <b>${base.back_mean.toFixed(3)}</b> 个。
        表现最好的前区是「${best.name}」（均中 ${best.front_avg_hits.toFixed(3)} 个，z = ${best.front_z >= 0 ? '+' : ''}${best.front_z.toFixed(2)}）；
        回报率最高的是「${bestRoi.name}」（${fmtPct(bestRoi.roi, 1)}），仍远低于 0。
        自适应集成：前区均中 ${ens.front_avg_hits.toFixed(3)}（z = ${ens.front_z >= 0 ? '+' : ''}${ens.front_z.toFixed(2)}），回报率 ${fmtPct(ens.roi, 1)}。</p>
      </div>
      <div class="bt-hero-stats">
        <div class="bt-hero-stat"><span>评估期数</span><b>${fmtInt(n)}</b><em>${b.eval_start} – ${b.eval_end}</em></div>
        <div class="bt-hero-stat"><span>前区随机基线</span><b>${base.front_mean.toFixed(3)}</b><em>5 × 5 / 35</em></div>
        <div class="bt-hero-stat"><span>后区随机基线</span><b>${base.back_mean.toFixed(3)}</b><em>2 × 2 / 12</em></div>
        <div class="bt-hero-stat"><span>log-loss 均匀随机</span><b>${base.ll_front_uniform.toFixed(3)} / ${base.ll_back_uniform.toFixed(3)}</b><em>前区 / 后区，越小越好</em></div>
        <div class="bt-hero-stat"><span>回报率区间</span><b>${fmtPct(Math.min(...models.map((m) => m.roi)), 0)} ~ ${fmtPct(Math.max(...models.map((m) => m.roi)), 0)}</b><em>9 个模型，全为负</em></div>
        <div class="bt-hero-stat"><span>模型首选一等奖</span><b>0 注</b><em>${fmtInt(n)} 期 × ${models.length} 模型 × 1 注 ≈ ${fmtInt(n * models.length)} 注</em></div>
      </div>
    </div>`;

  // 表格
  $('#btTableTitle').textContent = '9 个模型的滚动成绩单（每期 1 注 · ¥2）';
  $('#btTableSub').textContent = `评估 ${fmtInt(n)} 期：${b.eval_start} – ${b.eval_end}（现行 7 奖级统计口径；B 时代按 9 奖级映射后折算）· 每模型每期 1 注，共 ${fmtInt(n)} 注；累计成本 ${fmtMoney(n * 2, 0)}。`;
  $('#btTableHead').innerHTML = `<tr>
    <th>模型</th>
    <th class="num">前区 Top5 均中<small>基线 ${base.front_mean.toFixed(3)}</small></th>
    <th class="num">前区 z <small>p</small></th>
    <th class="num">后区 Top2 均中<small>基线 ${base.back_mean.toFixed(3)}</small></th>
    <th class="num">后区 z <small>p</small></th>
    <th class="num">任意奖命中率<small>理论 ${fmtPct(base.any_prize_rate, 2)}</small></th>
    <th class="num">回报率<small>奖金 / 成本</small></th>
    <th class="num">log-loss 前区<small>均匀 ${base.ll_front_uniform.toFixed(3)}</small></th>
    <th class="num">log-loss 后区<small>均匀 ${base.ll_back_uniform.toFixed(3)}</small></th>
  </tr>`;
  const zCls = (v) => (Math.abs(v) >= 2.77 ? 'z-strong' : Math.abs(v) >= 1.96 ? 'z-weak' : 'z-none');
  $('#btTableBody').innerHTML = models.map((m) => {
    const isEns = m.key === 'ensemble';
    return `<tr class="${isEns ? 'row-ensemble' : ''}">
      <td>
        <div class="bt-model"><span class="model-dot" style="background:${m.color}"></span><b>${m.name}</b>${isEns ? '<span class="tag tag-gold" style="margin-left:4px">默认</span>' : ''}</div>
        <div class="bt-family">${m.family}</div>
      </td>
      <td class="num"><b>${m.front_avg_hits.toFixed(3)}</b><div class="bt-delta">${m.front_avg_hits >= base.front_mean ? '+' : ''}${(m.front_avg_hits - base.front_mean).toFixed(3)}</div></td>
      <td class="num"><span class="z-badge ${zCls(m.front_z)}">${m.front_z >= 0 ? '+' : ''}${m.front_z.toFixed(2)}</span><div class="bt-delta">p=${m.front_p < 0.001 ? m.front_p.toExponential(1) : m.front_p.toFixed(3)}</div></td>
      <td class="num"><b>${m.back_avg_hits.toFixed(3)}</b><div class="bt-delta">${m.back_avg_hits >= base.back_mean ? '+' : ''}${(m.back_avg_hits - base.back_mean).toFixed(3)}</div></td>
      <td class="num"><span class="z-badge ${zCls(m.back_z)}">${m.back_z >= 0 ? '+' : ''}${m.back_z.toFixed(2)}</span><div class="bt-delta">p=${m.back_p < 0.001 ? m.back_p.toExponential(1) : m.back_p.toFixed(3)}</div></td>
      <td class="num">${fmtPct(m.any_prize_rate, 2)}</td>
      <td class="num"><b class="neg">${fmtPct(m.roi, 1)}</b><div class="bt-delta">${fmtMoney(m.return_per_ticket, 2)} / 注</div></td>
      <td class="num">${m.ll_front.toFixed(3)}<div class="bt-delta">${m.ll_front - base.ll_front_uniform >= 0 ? '+' : ''}${(m.ll_front - base.ll_front_uniform).toFixed(3)}</div></td>
      <td class="num">${m.ll_back.toFixed(3)}<div class="bt-delta">${m.ll_back - base.ll_back_uniform >= 0 ? '+' : ''}${(m.ll_back - base.ll_back_uniform).toFixed(3)}</div></td>
    </tr>`;
  }).join('');
  $('#btTableFoot').innerHTML = `<b>怎么读这张表：</b>前区 Top5 均中随机基线 = 5 × 5 / 35 = 0.714；后区 Top2 均中基线 = 2 × 2 / 12 = 0.333。“任意奖命中率”是每注至少中一个奖级的比例（每期 1 注：七等奖 ¥5 即可超过 ¥2 成本）。回报率 = 累计奖金 ÷ 累计成本；${fmtInt(n)} 期里 9 个模型都没中过一等奖，回报几乎全部来自固定奖与少量四~六等奖。log-loss 是严格评分规则，比“猜中几个”更能反映概率质量：均匀随机前区 5·ln(35/5) ≈ 9.730、后区 2·ln(12/2) ≈ 3.584，比它小才说明概率有信息量。z 值 = (观测 − 基线) / 标准误，|z| &lt; 1.96 不显著；同时检验 18 项时 Bonferroni 阈值约 2.77。`;

  // 图1：累计回报率
  const cumChart = getChart('chartBtCum');
  if (cumChart) {
    const series = models.map((m) => ({
      name: m.name, type: 'line', showSymbol: false, smooth: 0.15,
      lineStyle: { width: m.key === 'ensemble' ? 3.2 : 1.7, color: m.color, opacity: m.key === 'ensemble' ? 1 : 0.75 },
      itemStyle: { color: m.color },
      emphasis: { focus: 'series' },
      data: (m.cum_roi_series || []).map((p) => [p.k, +(p.v * 100).toFixed(2)]),
    }));
    const kMax = Math.max(...models.map((m) => (m.cum_roi_series || []).length ? m.cum_roi_series[m.cum_roi_series.length - 1].k : 0), n);
    cumChart.setOption({
      textStyle: { fontFamily: FONT },
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 10.5, color: COLORS.muted }, pageTextStyle: { fontSize: 10 } },
      tooltip: {
        ...TOOLTIP, trigger: 'axis',
        valueFormatter: (v) => (v === null || v === undefined ? '—' : `第 ${v[0]} 期：${v[1] >= 0 ? '+' : ''}${v[1].toFixed(1)}%`),
      },
      grid: { left: 56, right: 18, top: 56, bottom: 34 },
      xAxis: { type: 'value', name: '评估期序号', nameLocation: 'middle', nameGap: 22, nameTextStyle: { fontSize: 10, color: COLORS.muted }, min: 0, max: kMax, axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { show: false } },
      yAxis: { type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series,
    }, true);
  }

  // 图2：自适应权重演化
  const wChart = getChart('chartBtWeights');
  if (wChart) {
    const wh = b.weight_history || [];
    const fw = b.final_weights || {};
    const keys = Object.keys(fw);
    const mm = state.modelMap || {};
    const series = keys.map((k) => ({
      name: (mm[k] && mm[k].short) || ((mm[k] && mm[k].name) || k),
      type: 'line', stack: 'w', showSymbol: false, smooth: 0.2, areaStyle: { opacity: 0.55 },
      lineStyle: { width: 0.8 }, itemStyle: { color: (mm[k] && mm[k].color) || COLORS.muted },
      emphasis: { focus: 'series' },
      data: wh.map((row) => +(row.weights[k] * 100).toFixed(2)),
    }));
    wChart.setOption({
      textStyle: { fontFamily: FONT },
      color: keys.map((k) => (mm[k] && mm[k].color) || COLORS.muted),
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 10.5, color: COLORS.muted } },
      tooltip: {
        ...TOOLTIP, trigger: 'axis',
        formatter: (params) => `<b>${params[0].name} 期</b><br/>` + params.map((p) => `${p.marker}${p.seriesName}：${p.value}%`).join('<br/>'),
      },
      grid: { left: 46, right: 14, top: 52, bottom: 30 },
      xAxis: { type: 'category', data: wh.map((r) => r.issue), axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: Math.max(1, Math.floor(wh.length / 8)), formatter: (v) => shortIssue(v) }, axisLine: { lineStyle: { color: '#d8cfc0' } } },
      yAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series,
    }, true);
  }
  $('#btChart1Title').textContent = '累计回报率：每期买 1 注（2 元）';
  $('#btChart1Sub').textContent = '纵轴为累计（奖金 − 成本）/ 成本；横轴为评估期序号（每 25 期一个点）。粗线为默认的自适应集成。';
  $('#btChart2Eyebrow').textContent = 'ADAPTIVE WEIGHTS';
  $('#btChart2Title').textContent = '自适应集成权重演化';
  $('#btChart2Sub').textContent = '每期开奖后按对数似然优势重新加权（η=0.6，单模型下限 1%）；均匀随机作为对照不参与加权。最终权重：' +
    Object.entries(b.final_weights || {}).sort((a, b2) => b2[1] - a[1]).map(([k, v]) => `${(mmName(k))} ${(v * 100).toFixed(1)}%`).join(' · ');
}

function mmName(k) {
  const m = (state.modelMap || {})[k];
  return (m && m.short) || (m && m.name) || k;
}

/* ------------------------------------------------------------------ 每期 N 注组合回测 */
function renderPortfolioBacktest(mode, b) {
  const nT = Number(b.tickets_per_draw) || Number(mode);
  const budget = b.budget || nT * 2;
  const n = b.eval_count;
  const th = b.theory || {};
  const models = b.models;
  const ens = models.find((m) => m.key === 'ensemble') || models[0];
  const bestHit = models.reduce((a, m) => (m.draw_hit_rate > a.draw_hit_rate ? m : a), models[0]);
  const bestRoi = models.reduce((a, m) => (m.roi > a.roi ? m : a), models[0]);
  const allProfitable = models.every((m) => m.roi < 0);
  $('#btSectionDesc').innerHTML = `严格滚动回测：每期只用该期之前的数据，用当期模型概率生成 <b>${nT} 注互不相同的均衡覆盖票</b>（与「智能选号」同一组合算法），按当期开奖逐注结算并更新模型。`;
  $('#btModeChips').dataset.mode = mode;

  $('#btSummary').innerHTML = `
    <div class="bt-hero">
      <div class="bt-hero-main ${allProfitable ? 'ok' : 'warn'}">
        <div class="eyebrow light">${allProfitable ? 'PORTFOLIO RESULT · 结论' : 'PORTFOLIO RESULT · 需复核'}</div>
        <h3>每期 ¥${budget}（${nT} 注）买 ${fmtInt(n)} 期：${allProfitable ? '9 个模型全部亏损，平均每期返还约 ¥' + (ens.payout_total / n).toFixed(1) + '（投入 ¥' + budget + '）' : '存在正回报模型，需先排查是否数据/结算有误'}。</h3>
        <p>平均每期中奖 <b>${ens.avg_winning_tickets.toFixed(2)} 注</b> · 每期至少中 1 注的比例 <b>${fmtPct(ens.draw_hit_rate, 1)}</b>${((th.any_prize_per_draw_independent || 0) > 0) ? `（独立近似 ${fmtPct(th.any_prize_per_draw_independent, 1)}）` : ''} · 单注中奖率 ${fmtPct(ens.ticket_win_rate, 2)}（理论 ${fmtPct(th.any_prize_per_ticket || 0, 2)}）。
        ${nT >= 66 ? `每期 ${nT} 注已覆盖全部 66 个后区对子，理论保底中奖 ¥${(th.guaranteed_min_payout || 5 * Math.floor(nT / 66)).toFixed(0)}。` : (th.guaranteed_note || '')}
        每期“奖金 &gt; 成本”的期数占比仅 <b>${fmtPct(ens.profit_draw_rate, 1)}</b>（${fmtInt(ens.profit_draws)} / ${fmtInt(n)} 期），最大单期奖金 ${fmtMoney(ens.payout_max, 0)}，中位单期奖金 ${fmtMoney(ens.payout_median, 0)}。
        累计成本 ${fmtMoney(ens.cost_total, 0)}，累计奖金 ${fmtMoney(ens.payout_total, 0)}，回报率 <b class="neg">${fmtPct(ens.roi, 1)}</b>。理论期望回报率 ${fmtPct(th.expected_roi || 0, 1)}（每期期望返还 ${fmtMoney(th.expected_payout_per_draw || 0, 1)}）。
        表现最好：中奖率「${bestHit.name}」${fmtPct(bestHit.draw_hit_rate, 1)}，回报率「${bestRoi.name}」${fmtPct(bestRoi.roi, 1)}。</p>
      </div>
      <div class="bt-hero-stats">
        <div class="bt-hero-stat"><span>每期投入</span><b>¥${budget}</b><em>${nT} 注 × ¥2</em></div>
        <div class="bt-hero-stat"><span>评估期数</span><b>${fmtInt(n)}</b><em>${b.eval_start} – ${b.eval_end}</em></div>
        <div class="bt-hero-stat"><span>理论每期期望返还</span><b>${fmtMoney(th.expected_payout_per_draw || 0, 1)}</b><em>EV/注 ¥${(th.ev_per_ticket || 0).toFixed(3)} · 返还率 ${fmtPct(1 + (th.expected_roi || 0), 1)}</em></div>
        <div class="bt-hero-stat"><span>理论每期期望中奖注</span><b>${(th.expected_winning_tickets_per_draw || 0).toFixed(2)} 注</b><em>任意奖概率 ${fmtPct(th.any_prize_per_ticket || 0, 2)} / 注</em></div>
        <div class="bt-hero-stat"><span>实际每期中奖注</span><b>${ens.avg_winning_tickets.toFixed(2)} 注</b><em>理论 ${(th.expected_winning_tickets_per_draw || 0).toFixed(2)} 注</em></div>
        <div class="bt-hero-stat"><span>实际回报率区间</span><b>${fmtPct(Math.min(...models.map((m) => m.roi)), 0)} ~ ${fmtPct(Math.max(...models.map((m) => m.roi)), 0)}</b><em>9 个模型</em></div>
      </div>
    </div>`;

  // 表格
  $('#btTableTitle').textContent = `9 个模型：每期 ${nT} 注（¥${budget}）组合回测成绩单`;
  $('#btTableSub').textContent = `评估 ${fmtInt(n)} 期（${b.eval_start} – ${b.eval_end}），每模型每期 ${nT} 注；累计 ${fmtInt(n * nT)} 注 / 成本 ${fmtMoney(n * budget, 0)}。每期用模型当期概率生成互不相同的覆盖票（与智能选号相同的贪心覆盖算法，固定随机种子 ${b.seed}）。`;
  $('#btTableHead').innerHTML = `<tr>
    <th>模型</th>
    <th class="num">每期中奖注数<small>理论 ${(th.expected_winning_tickets_per_draw || 0).toFixed(2)}</small></th>
    <th class="num">每期至少中 1 注比例<small>独立近似 ${fmtPct(th.any_prize_per_draw_independent || 0, 1)}</small></th>
    <th class="num">单注中奖率<small>理论 ${fmtPct(th.any_prize_per_ticket || 0, 2)}</small></th>
    <th class="num">盈利期占比<small>奖金 &gt; 成本</small></th>
    <th class="num">每期平均奖金<small>成本 ¥${budget}</small></th>
    <th class="num">累计成本 / 奖金</th>
    <th class="num">回报率<small>理论 ${fmtPct(th.expected_roi || 0, 1)}</small></th>
    <th class="num">单期最大奖金<small>中位 ${'—'}</small></th>
  </tr>`;
  $('#btTableBody').innerHTML = models.map((m) => {
    const isEns = m.key === 'ensemble';
    const tc = m.tier_counts || {};
    const tierTip = [1, 2, 3, 4, 5, 6, 7].map((t) => `${DLT.TIER_NAMES[t]} ${fmtInt(tc[String(t)] || 0)}`).join(' · ');
    return `<tr class="${isEns ? 'row-ensemble' : ''}">
      <td>
        <div class="bt-model"><span class="model-dot" style="background:${m.color}"></span><b>${m.name}</b>${isEns ? '<span class="tag tag-gold" style="margin-left:4px">默认</span>' : ''}</div>
        <div class="bt-family">${m.family}</div>
      </td>
      <td class="num" title="奖级分布：${tierTip}"><b>${m.avg_winning_tickets.toFixed(2)}</b><div class="bt-delta">${m.avg_winning_tickets >= (th.expected_winning_tickets_per_draw || 0) ? '+' : ''}${(m.avg_winning_tickets - (th.expected_winning_tickets_per_draw || 0)).toFixed(2)}</div></td>
      <td class="num">${fmtPct(m.draw_hit_rate, 1)}</td>
      <td class="num">${fmtPct(m.ticket_win_rate, 2)}</td>
      <td class="num">${fmtPct(m.profit_draw_rate, 1)}<div class="bt-delta">${fmtInt(m.profit_draws)} 期</div></td>
      <td class="num">${fmtMoney(m.avg_payout_per_draw, 1)}</td>
      <td class="num">${fmtMoney(m.cost_total, 0)}<div class="bt-delta">${fmtMoney(m.payout_total, 0)}</div></td>
      <td class="num"><b class="neg">${fmtPct(m.roi, 1)}</b></td>
      <td class="num">${fmtMoney(m.payout_max, 0)}<div class="bt-delta">中位 ${fmtMoney(m.payout_median, 0)}</div></td>
    </tr>`;
  }).join('');
  $('#btTableFoot').innerHTML = `<b>怎么读这张表：</b>每期买 ${nT} 注（¥${budget}），目标是“每期中奖注数 / 至少中 1 注比例”尽量接近独立近似值——这反映覆盖是否均衡；而<b>回报率</b>由彩票本身的负期望决定。理论每期期望返还 ${fmtMoney(th.expected_payout_per_draw || 0, 1)}，期望净亏 ${fmtMoney(budget - (th.expected_payout_per_draw || 0), 1)}（返还率 ${fmtPct(1 + (th.expected_roi || 0), 1)}）。${nT >= 66 ? `每期 ${nT} 注覆盖全部 66 个后区对子，每期必中 ≥ ${Math.floor(nT / 66)} 注七等奖（¥${5 * Math.floor(nT / 66)}），但 100% 中奖 ≠ 不亏钱。` : `注意：每期 ${nT} 注只覆盖 ${nT}/66 个后区对子，不保证每期都中奖；覆盖全部对子需要 66 注 / ¥132。`} 最大单期奖金若达到数万元，说明该期命中了三等奖（5+0 / 4+2，¥5,000~¥10,000）或更高奖级，属于极少数幸运期，不代表可持续。`;

  // 图1：组合累计回报率
  const cumChart = getChart('chartBtCum');
  if (cumChart) {
    const series = models.map((m) => ({
      name: m.name, type: 'line', showSymbol: false, smooth: 0.15,
      lineStyle: { width: m.key === 'ensemble' ? 3.2 : 1.7, color: m.color, opacity: m.key === 'ensemble' ? 1 : 0.75 },
      itemStyle: { color: m.color }, emphasis: { focus: 'series' },
      data: (m.cum_roi_series || []).map((p) => [p.k, +(p.v * 100).toFixed(2)]),
    }));
    const kMax = Math.max(...models.map((m) => (m.cum_roi_series || []).length ? m.cum_roi_series[m.cum_roi_series.length - 1].k : 0), n);
    cumChart.setOption({
      textStyle: { fontFamily: FONT },
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 10.5, color: COLORS.muted } },
      tooltip: { ...TOOLTIP, trigger: 'axis', valueFormatter: (v) => (v === null || v === undefined ? '—' : `第 ${v[0]} 期：${v[1] >= 0 ? '+' : ''}${v[1].toFixed(1)}%`) },
      grid: { left: 56, right: 18, top: 56, bottom: 34 },
      xAxis: { type: 'value', name: '评估期序号', nameLocation: 'middle', nameGap: 22, nameTextStyle: { fontSize: 10, color: COLORS.muted }, min: 0, max: kMax, axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { show: false } },
      yAxis: { type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series,
    }, true);
  }
  $('#btChart1Title').textContent = `累计回报率：每期 ${nT} 注（¥${budget}）`;
  $('#btChart1Sub').textContent = `纵轴为累计（奖金 − 成本）/ 成本；横轴为评估期序号（每 25 期一个点）。所有曲线向下倾斜，斜率 ≈ 期望净亏率。`;

  // 图2：奖级构成（每模型每期平均中奖注数按奖级堆叠）
  const tierChart = getChart('chartBtWeights');
  if (tierChart) {
    const tierKeys = [7, 6, 5, 4, 3, 2, 1];
    const tierColors = { 7: '#e8d3a8', 6: '#e2c48a', 5: '#d9b36b', 4: '#c99a45', 3: '#b07a22', 2: '#8a5a14', 1: '#c8102e' };
    const series = tierKeys.map((t) => ({
      name: `${DLT.TIER_NAMES[t]}（¥${({ 1: '浮动', 2: '浮动', 3: '5,000+', 4: '300+', 5: '150+', 6: '15+', 7: '5+' })[t]}）`,
      type: 'bar', stack: 'tier', barMaxWidth: 30, itemStyle: { color: tierColors[t] },
      data: models.map((m) => +(((m.tier_counts || {})[String(t)] || 0) / n).toFixed(4)),
    }));
    tierChart.setOption({
      textStyle: { fontFamily: FONT },
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 10.5, color: COLORS.muted } },
      tooltip: {
        ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: (params) => {
          const m = models[params[0].dataIndex];
          const tc = m.tier_counts || {};
          return `<b>${m.name}</b><br/>每期中奖 ${m.avg_winning_tickets.toFixed(2)} 注<br/>` +
            tierKeys.filter((t) => tc[String(t)]).map((t) => `${DLT.TIER_NAMES[t]}：${fmtInt(tc[String(t)])} 注`).join('<br/>');
        },
      },
      grid: { left: 46, right: 14, top: 56, bottom: 46 },
      xAxis: { type: 'category', data: models.map((m) => m.name), axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: 0, rotate: 26 }, axisLine: { lineStyle: { color: '#d8cfc0' } } },
      yAxis: { type: 'value', name: '注 / 期', nameTextStyle: { fontSize: 10, color: COLORS.muted }, axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series,
    }, true);
  }
  $('#btChart2Eyebrow').textContent = 'TIER COMPOSITION';
  $('#btChart2Title').textContent = '每期中奖注数按奖级构成';
  $('#btChart2Sub').textContent = '每期平均中奖注数按现行 7 奖级拆分（奖级按当期规则时代映射后折算）。几乎全部是七等奖（¥5）与六等奖（¥15 / ¥18）；高奖级多年才偶现一次。';
}