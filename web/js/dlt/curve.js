/* 大乐透 · 加注模拟页：不同投入档位的中奖面与期望亏损曲线 */
'use strict';
/* ================================================================== 加注模拟 */
function ensureCurve() {
  if (!state.models.length) {
    loadModels().then(() => ensureCurve()).catch((e) => toast(e.message, true));
    return;
  }
  const sel = $('#curveModelSelect');
  if (!sel.dataset.ready) {
    sel.innerHTML = state.models.map((m) => `<option value="${m.key}">${m.name}（${m.family}）</option>`).join('');
    sel.dataset.ready = '1';
    state.curve.model = state.planner.model || 'ensemble';
    sel.value = state.curve.model;
    $('#curveAppended').checked = !!state.planner.appended;
    state.curve.appended = !!state.planner.appended;
  }
  loadCurve();
}

async function loadCurve() {
  const cur = state.curve;
  if (cur.loading) { cur.pending = true; return; }
  cur.loading = true;
  const key = `${cur.model}|${cur.appended ? 1 : 0}`;
  try {
    let data = cur.cache[key];
    if (!data) {
      showCurveLoading();
      data = await api(`/curve?model=${encodeURIComponent(cur.model)}&appended=${cur.appended ? 1 : 0}`);
      cur.cache[key] = data;
    }
    cur.data = data;
    if (state.tab === 'curve') renderCurve(data);
  } catch (e) {
    toast(e.message, true);
  } finally {
    cur.loading = false;
    if (cur.pending) { cur.pending = false; loadCurve(); }
  }
}

function showCurveLoading() {
  if (state.tab !== 'curve') return;
  const sel = $('#curveModelSelect');
  const mm = (state.modelMap && state.modelMap[sel.value]) || { name: sel.value };
  $('#curveKpis').innerHTML = `<div class="kpi" style="grid-column:1 / -1;display:flex;align-items:center;justify-content:center;gap:12px;padding:26px 18px;color:var(--muted)">
    <div class="spinner" style="margin:0"></div><div>正在为「${mm.name}」构建 14 档预算的覆盖组合并逐档模拟 8,000 次…（首次计算约 3~4 秒，之后会缓存）</div></div>`;
  ['chartCurveProb', 'chartCurveMoney'].forEach((id) => { if (state.charts[id]) state.charts[id].clear(); });
}

function renderCurve(data) {
  if (state.tab !== 'curve') return;
  const pts = data.points;
  const appended = !!data.appended;
  const unit = data.unit_cost || (appended ? DLT.APPEND_PRICE : DLT.TICKET_PRICE);
  const model = (state.modelMap && state.modelMap[data.model_key]) || { name: data.model_key, color: COLORS.red };
  const byBudget = {};
  pts.forEach((p) => { byBudget[p.budget] = p; });
  const point = (b) => byBudget[b] || pts.reduce((a, p) => (Math.abs(p.budget - b) < Math.abs(a.budget - b) ? p : a), pts[0]);
  const best = pts.reduce((a, b) => (b.p_profit > a.p_profit ? b : a), pts[0]);
  const gBudget = data.guarantee_budget || (appended ? 198 : 132);
  const bG = point(gBudget), b100 = point(100), b200 = point(200), b500 = point(500), b1000 = point(1000);
  const bUnit = point(unit), b2u = point(2 * unit), b3u = point(3 * unit);

  $('#curveKpis').innerHTML = [
    kpiCard({
      tone: 'gold', label: `单注期望返还 · ${model.name}`,
      value: `¥${data.ev_per_ticket.toFixed(3)}`,
      sub: `返还率 ${(data.return_rate * 100).toFixed(1)}% · 每注 ${unit} 元期望亏 ¥${(unit - data.ev_per_ticket).toFixed(3)}（与模型无关${appended ? '；追加投注一、二等奖 ×1.8' : ''}）`,
    }),
    kpiCard({
      tone: 'blue', label: `保底起点：后区对子全覆盖（${appended ? '追加' : '基本'}）`,
      value: `¥${bG.budget}<small>/ ${bG.tickets} 注</small>`,
      sub: `至少中一奖 ${fmtPct(bG.p_any, 1)} · 必中 ¥${bG.guaranteed_min || 5 * Math.floor(bG.tickets / 66)}（七等奖 ×${Math.floor(bG.tickets / 66)}），但保底净亏 ¥${bG.budget - (bG.guaranteed_min || 0)}`,
    }),
    kpiCard({
      tone: 'red', label: '盈利概率最高档（演示区间内）',
      value: `${fmtPct(best.p_profit, 2)}`,
      sub: `出现在 ${fmtMoney(best.budget, 0)}（${best.tickets} 注）· ${
        best.budget <= unit * 2 ? '小预算时七等奖 ¥5 即可覆盖成本，概率高但绝对金额极小' : '加注并不会单调提高盈利概率'
      }`,
    }),
    kpiCard({
      tone: 'green', label: '¥100 附近的头奖概率',
      value: oneIn(b100.p_first),
      sub: `${b100.tickets} 注互不相同 · 每多买 1 注（+¥${unit}）增加 1 / 21,425,712`,
    }),
  ].join('');

  // 图表：概率
  const labels = pts.map((p) => String(p.budget));
  const showLabel = new Set(pts.filter((p, i) => i === 0 || p.guaranteed || [2, 10, 30, 100, 500, 1000, 2000, 1998, 1500].includes(p.budget)).map((p) => String(p.budget)));
  const chartProb = getChart('chartCurveProb');
  if (chartProb) {
    chartProb.setOption({
      textStyle: { fontFamily: FONT },
      color: [COLORS.red, COLORS.gold],
      legend: { top: 0, right: 0, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 11, color: COLORS.muted } },
      tooltip: {
        ...TOOLTIP, trigger: 'axis',
        formatter: (params) => {
          const i = params[0].dataIndex;
          const p = pts[i];
          return `<b>预算 ${fmtMoney(p.budget, 0)}（${p.tickets} 注）</b><br/>` +
            `至少中一奖：${fmtPct(p.p_any, 2)}<br/>最终盈利：${fmtPct(p.p_profit, 2)}<br/>回本：${fmtPct(p.p_breakeven, 2)}<br/>期望净收益：${fmtSignedMoney(-p.expected_loss, 2)}`;
        },
      },
      grid: { left: 50, right: 56, top: 40, bottom: 30 },
      xAxis: {
        type: 'category', data: labels, boundaryGap: false, axisTick: { show: false },
        axisLine: { lineStyle: { color: '#d8cfc0' } },
        axisLabel: { fontSize: 10, color: COLORS.muted, interval: 0, formatter: (v) => (showLabel.has(v) ? '¥' + v : '') },
      },
      yAxis: [
        { type: 'value', name: '至少中一奖', nameTextStyle: { fontSize: 10, color: COLORS.muted }, min: 0, max: 100, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
        { type: 'value', name: '盈利概率', nameTextStyle: { fontSize: 10, color: COLORS.muted }, min: 0, axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { show: false } },
      ],
      series: [
        {
          name: '至少中一奖', type: 'line', yAxisIndex: 0, data: pts.map((p) => +(p.p_any * 100).toFixed(2)),
          smooth: 0.3, symbol: 'circle', symbolSize: 5, lineStyle: { width: 2.6, color: COLORS.red },
          itemStyle: { color: COLORS.red }, areaStyle: { color: 'rgba(200,16,46,.08)' },
          markLine: {
            silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: COLORS.gold, width: 1.2 },
            label: { formatter: `¥${gBudget} 后区对子全覆盖`, fontSize: 10, color: COLORS.gold, position: 'insideEndTop' },
            data: [{ xAxis: String(gBudget) }],
          },
        },
        {
          name: '盈利概率', type: 'line', yAxisIndex: 1, data: pts.map((p) => +(p.p_profit * 100).toFixed(2)),
          smooth: 0.2, symbol: 'circle', symbolSize: 5, lineStyle: { width: 2.4, color: COLORS.gold }, itemStyle: { color: COLORS.gold },
        },
      ],
    }, true);
  }

  // 图表：金额
  const chartMoney = getChart('chartCurveMoney');
  if (chartMoney) {
    chartMoney.setOption({
      textStyle: { fontFamily: FONT },
      color: [COLORS.gold, COLORS.red],
      legend: { top: 0, right: 0, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 11, color: COLORS.muted } },
      tooltip: {
        ...TOOLTIP, trigger: 'axis',
        formatter: (params) => {
          const i = params[0].dataIndex;
          const p = pts[i];
          return `<b>预算 ${fmtMoney(p.budget, 0)}（${p.tickets} 注）</b><br/>` +
            `期望返还：${fmtMoney(p.expected_return, 2)}<br/>期望亏损：${fmtMoney(p.expected_loss, 2)}<br/>期望净收益：${fmtSignedMoney(-p.expected_loss, 2)}<br/>返还率：${fmtPct(p.return_rate, 1)}`;
        },
      },
      grid: { left: 56, right: 16, top: 40, bottom: 30 },
      xAxis: {
        type: 'category', data: labels, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } },
        axisLabel: { fontSize: 10, color: COLORS.muted, interval: 0, formatter: (v) => (showLabel.has(v) ? '¥' + v : '') },
      },
      yAxis: { type: 'value', axisLabel: { formatter: (v) => '¥' + v, fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [
        {
          name: '期望亏损', type: 'line', data: pts.map((p) => +p.expected_loss.toFixed(2)), smooth: 0.2, symbol: 'none',
          lineStyle: { width: 2.6, color: COLORS.red }, areaStyle: { color: 'rgba(200,16,46,.10)' },
        },
        {
          name: '期望返还', type: 'line', data: pts.map((p) => +p.expected_return.toFixed(2)), smooth: 0.2, symbol: 'none',
          lineStyle: { width: 2.6, color: COLORS.gold }, areaStyle: { color: 'rgba(196,138,44,.10)' },
        },
      ],
    }, true);
  }

  // 表格
  const keyBudgets = appended
    ? [3, 15, 30, 60, 99, 150, 198, 300, 750, 1500]
    : [2, 10, 20, 66, 100, 132, 200, 500, 1000, 2000];
  $('#curveTable tbody').innerHTML = keyBudgets.map((b) => {
    const p = point(b);
    return `<tr>
      <td><b>${fmtMoney(p.budget, 0)}</b></td>
      <td class="num">${p.tickets}</td>
      <td class="num">${fmtPct(p.p_any, 2)}</td>
      <td class="num">${fmtPct(p.p_profit, 2)}</td>
      <td class="num">${fmtMoney(p.expected_return, 2)}</td>
      <td class="num" style="color:var(--red);font-weight:650">${fmtSignedMoney(-p.expected_loss, 2)}</td>
      <td>${p.guaranteed ? `<span class="tag tag-gold" style="margin:0">对子保底 ¥${p.guaranteed_min || 5 * Math.floor(p.tickets / 66)}</span>` : '<span style="color:var(--muted-2)">—</span>'}</td>
      <td class="num"><button class="btn btn-soft btn-sm" data-curve-budget="${p.budget}">按此预算选号 →</button></td>
    </tr>`;
  }).join('');

  // 洞察
  const pctOr = (x) => fmtPct(x, 2);
  $('#curveInsights').innerHTML = `
    <div class="insight-card accent">
      <div class="ic-title"><span class="dot dot-red"></span>${gBudget} 元 = 66 注覆盖全部 66 个后区对子（${appended ? '追加投注' : '基本投注'}）</div>
      <div class="ic-text">无论开奖后区是哪两个号码，必有 1 注后区 2 码全中 → 至少中七等奖 ¥5，<b>“中奖概率”达到 100%</b>；但投入 ¥${gBudget}，保底净亏 ¥${gBudget - 5}。该档位期望返还 ${fmtMoney(bG.expected_return, 2)}，期望净亏 ${fmtMoney(bG.expected_loss, 2)}。追加投注并不增加七等奖奖金。${appended ? '' : '若改为追加投注，同样覆盖 66 个对子需要 66 × 3 = 198 元。'}</div>
    </div>
    <div class="insight-card">
      <div class="ic-title"><span class="dot" style="background:${COLORS.gold}"></span>盈利概率不是单调上升</div>
      <div class="ic-text">${fmtMoney(bUnit.budget, 0)}（1 注）盈利概率约 ${pctOr(bUnit.p_profit)}（命中任意奖级、奖金 ≥ ¥5 &gt; 成本 ¥${unit} 即盈利）；${fmtMoney(b2u.budget, 0)}（2 注）约 ${pctOr(b2u.p_profit)}，${fmtMoney(b3u.budget, 0)}（3 注）约 ${pctOr(b3u.p_profit)}——本档模拟区间内盈利概率最高为 <b>${pctOr(best.p_profit)}</b>（${fmtMoney(best.budget, 0)} / ${best.tickets} 注）。${fmtMoney(bG.budget, 0)} 全覆盖中奖率 100%，盈利概率却只有 ${pctOr(bG.p_profit)}；¥100 约 ${pctOr(b100.p_profit)}；¥200 约 ${pctOr(b200.p_profit)}；¥500 约 ${pctOr(b500.p_profit)}；¥1000 约 ${pctOr(b1000.p_profit)}。小奖（¥5、¥15）很难覆盖大预算成本，高预算想盈利更依赖五等奖（¥150）以上。</div>
    </div>
    <div class="insight-card">
      <div class="ic-title"><span class="dot" style="background:${COLORS.gold}"></span>加注能提高的只有“覆盖”，且线性递增</div>
      <div class="ic-text">每多买 1 注互不相同的票（+¥${unit}）：头奖概率 +1/21,425,712，二等奖概率 +20/21,425,712，任意奖的覆盖也同步扩大。${b200.tickets} 注（¥${b200.budget}）时头奖概率约 ${oneIn(b200.p_first)}，是 1 注的 ${b200.tickets} 倍——但成本也是 ${b200.tickets} 倍。</div>
    </div>
    <div class="insight-card">
      <div class="ic-title"><span class="dot dot-red"></span>期望亏损是一条直线</div>
      <div class="ic-text">按近 300 期一、二等奖实际单注均值与当前固定奖表估算，返还率约 ${fmtPct(data.return_rate, 1)}：投入 ¥100 期望亏 ${fmtMoney(point(100).expected_loss, 2)}，投入 ¥500 期望亏 ${fmtMoney(point(500).expected_loss, 2)}，投入 ¥1000 期望亏 ${fmtMoney(point(1000).expected_loss, 2)}。任何选号模型、任何加注方式都不改变这条直线，除非你能降低“与他人分奖”的概率（仅影响极低概率的头奖分成）。</div>
    </div>`;
}