/* 加注模拟页：不同投入档位的中奖面与期望亏损曲线 */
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
    $('#curveSpecial').checked = !!state.planner.special;
    state.curve.special = !!state.planner.special;
  }
  loadCurve();
}

async function loadCurve() {
  const cur = state.curve;
  if (cur.loading) { cur.pending = true; return; }
  cur.loading = true;
  const key = `${cur.model}|${cur.special ? 1 : 0}`;
  try {
    let data = cur.cache[key];
    if (!data) {
      showCurveLoading();
      data = await api(`/api/curve?model=${encodeURIComponent(cur.model)}&special=${cur.special ? 1 : 0}`);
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
    <div class="spinner" style="margin:0"></div><div>正在为「${mm.name}」构建 14 档预算的覆盖组合并逐档模拟 8,000 次…（首次计算约 3 秒，之后会缓存）</div></div>`;
  ['chartCurveProb', 'chartCurveMoney'].forEach((id) => { if (state.charts[id]) state.charts[id].clear(); });
}

function renderCurve(data) {
  if (state.tab !== 'curve') return;
  const pts = data.points;
  const model = (state.modelMap && state.modelMap[data.model_key]) || { name: data.model_key, color: COLORS.red };
  const byBudget = {};
  pts.forEach((p) => { byBudget[p.budget] = p; });
  const point = (b) => byBudget[b] || pts[0];
  const best = pts.reduce((a, b) => (b.p_profit > a.p_profit ? b : a), pts[0]);
  const kid = (b) => (pts.find((x) => x.budget === b) || pts[pts.length - 1]).budget;
  const b32 = point(kid(32)), b100 = point(kid(100)), b200 = point(kid(200)), b500 = point(kid(500)), b1000 = point(kid(1000));

  $('#curveKpis').innerHTML = [
    kpiCard({
      tone: 'gold', label: `单注期望返还 · ${model.name}`,
      value: `¥${data.ev_per_ticket.toFixed(3)}`,
      sub: `返还率 ${(data.return_rate * 100).toFixed(1)}% · 每注 2 元期望亏 ¥${(2 - data.ev_per_ticket).toFixed(3)}（与模型无关）`,
    }),
    kpiCard({
      tone: 'blue', label: '保底起点：全蓝覆盖',
      value: `¥${b32.budget}<small>/ ${b32.tickets} 注</small>`,
      sub: `至少中一奖 ${fmtPct(b32.p_any, 1)} · 必中 ¥5，但保底净亏 ¥${b32.budget - 5}`,
    }),
    kpiCard({
      tone: 'red', label: '盈利概率最高档（演示区间内）',
      value: `${fmtPct(best.p_profit, 2)}`,
      sub: `出现在 ${fmtMoney(best.budget, 0)}（${best.tickets} 注）· ${
        best.budget <= 4 ? '小预算时 ¥5 小奖即可覆盖成本，概率高但绝对金额极小' : '加注并不会单调提高盈利概率'
      }`,
    }),
    kpiCard({
      tone: 'green', label: '¥100 预算的头奖概率',
      value: oneIn(b100.p_first),
      sub: `${b100.tickets} 注互不相同 · 每多买 1 注（+¥2）增加 1 / 17,721,088`,
    }),
  ].join('');

  // 图表：概率
  const labels = pts.map((p) => String(p.budget));
  const showLabel = new Set(['2', '10', '32', '100', '500', '1000', '2000']);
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
            label: { formatter: '¥32 全蓝覆盖', fontSize: 10, color: COLORS.gold, position: 'insideEndTop' },
            data: [{ xAxis: '32' }],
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
  const keyBudgets = [2, 10, 20, 32, 50, 100, 200, 500, 1000, 2000];
  $('#curveTable tbody').innerHTML = keyBudgets.map((b) => {
    const p = point(kid(b));
    return `<tr>
      <td><b>${fmtMoney(p.budget, 0)}</b></td>
      <td class="num">${p.tickets}</td>
      <td class="num">${fmtPct(p.p_any, 2)}</td>
      <td class="num">${fmtPct(p.p_profit, 2)}</td>
      <td class="num">${fmtMoney(p.expected_return, 2)}</td>
      <td class="num" style="color:var(--red);font-weight:650">${fmtSignedMoney(-p.expected_loss, 2)}</td>
      <td>${p.guaranteed ? '<span class="tag tag-gold" style="margin:0">全蓝保底</span>' : '<span style="color:var(--muted-2)">—</span>'}</td>
      <td class="num"><button class="btn btn-soft btn-sm" data-curve-budget="${p.budget}">按此预算选号 →</button></td>
    </tr>`;
  }).join('');

  // 洞察
  $('#curveInsights').innerHTML = `
    <div class="insight-card accent">
      <div class="ic-title"><span class="dot dot-red"></span>32 元 = 16 注覆盖全部 16 个蓝球</div>
      <div class="ic-text">无论开奖号码是什么，必有 1 注命中蓝球 → 至少中六等奖 ¥5，<b>“中奖概率”达到 100%</b>；但投入 ¥32，保底净亏 ¥27。该档位期望返还 ${fmtMoney(b32.expected_return, 2)}，期望净亏 ${fmtMoney(b32.expected_loss, 2)}。</div>
    </div>
    <div class="insight-card">
      <div class="ic-title"><span class="dot" style="background:${COLORS.gold}"></span>盈利概率不是单调上升</div>
      <div class="ic-text">¥2 单注盈利概率约 ${fmtPct(point(kid(2)).p_profit, 2)}（蓝球命中得 ¥5 &gt; 成本 ¥2）；¥4（2 注）只要任一命中蓝球即盈利，约 ${fmtPct(point(kid(4)).p_profit, 2)}，为演示区间最高；到 ¥8（4 注）单注 ¥5 已不能覆盖成本，盈利概率骤降至约 ${fmtPct(point(kid(8)).p_profit, 2)}。¥32 全蓝覆盖中奖率 100%，盈利概率却只有 ${fmtPct(b32.p_profit, 2)}；¥100 约 ${fmtPct(b100.p_profit, 2)}；¥200 约 ${fmtPct(b200.p_profit, 2)}；¥500 约 ${fmtPct(b500.p_profit, 2)}；¥1000 约 ${fmtPct(b1000.p_profit, 2)}。小奖（¥5、¥10）很难覆盖大预算成本，高预算想盈利更依赖四等奖（¥200）以上。</div>
    </div>
    <div class="insight-card">
      <div class="ic-title"><span class="dot" style="background:${COLORS.gold}"></span>加注能提高的只有“覆盖”，且线性递增</div>
      <div class="ic-text">每多买 1 注互不相同的票（+¥2）：头奖概率 +1/17,721,088，二等奖概率 +15/17,721,088，任意奖的覆盖也同步扩大。100 注（¥200）时头奖概率约 ${oneIn(b200.p_first)}，是 1 注的 100 倍——但成本也是 100 倍。</div>
    </div>
    <div class="insight-card">
      <div class="ic-title"><span class="dot dot-red"></span>期望亏损是一条直线</div>
      <div class="ic-text">按历史浮动奖均值估算，返还率约 ${fmtPct(data.return_rate, 1)}：投入 ¥100 期望亏 ${fmtMoney(point(kid(100)).expected_loss, 2)}，投入 ¥500 期望亏 ${fmtMoney(point(kid(500)).expected_loss, 2)}，投入 ¥1000 期望亏 ${fmtMoney(point(kid(1000)).expected_loss, 2)}。任何选号模型、任何加注方式都不改变这条直线，除非你能降低“与他人分奖”的概率（仅影响极低概率的头奖分成）。</div>
    </div>`;
}

