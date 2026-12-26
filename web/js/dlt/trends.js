/* 大乐透 · 走势分析页：频率、和值、奇偶/大小、三区比、遗漏地图 */
'use strict';
/* ================================================================== 走势分析 */
function ensureTrends() {
  if (!state.trends || state.trends.window !== state.trendWindow) loadTrends();
}

async function loadTrends() {
  try {
    const d = await api(`/trends?window=${state.trendWindow}`);
    state.trends = d;
    if (state.tab === 'trends') renderTrends(d);
  } catch (e) { toast(e.message, true); }
}

function renderTrends(d) {
  if (state.tab !== 'trends') return;
  $$('#trendWindowChips .chip').forEach((c) => c.classList.toggle('active', String(c.dataset.window) === String(d.window)));
  const sm = d.summary;
  const th = d.theory;
  const wl = d.window_size;
  const gapF = th.odd_mean - 0;
  $('#trendKpis').innerHTML = [
    kpiCard({ label: '统计窗口', value: `${fmtInt(wl)} 期`, sub: `${d.from_code} – ${d.to_code}` }),
    kpiCard({ tone: 'red', label: '前区和值均值', value: sm.avg_sum.toFixed(1), sub: `理论 90.0 · 偏差 ${sm.avg_sum >= 90 ? '+' : ''}${(sm.avg_sum - 90).toFixed(1)}` }),
    kpiCard({ tone: 'gold', label: '前区跨度均值', value: sm.avg_span.toFixed(1), sub: `理论 24.0（最大号 − 最小号）` }),
    kpiCard({ tone: 'blue', label: 'AC 值均值', value: sm.avg_ac.toFixed(2), sub: '5 个号码两两差值去重后减 4；最大 6' }),
    kpiCard({ tone: 'green', label: '连号出现率', value: fmtPct(sm.consec_rate, 1), sub: `理论 ${fmtPct(th.consec_rate, 1)}（至少一组相邻号码的期数占比）` }),
    kpiCard({ label: '奇数 / 大号 个均', value: `${sm.odd_mean.toFixed(2)} / ${sm.big_mean.toFixed(2)}`, sub: `理论各 ${th.odd_mean.toFixed(2)} 个（大号 = 18–35）` }),
  ].join('');

  renderTrendFrontChart('chartTrendRed', d.front_freq, d.expected_front, d.window_size, COLORS.red, COLORS.softRed, '前区', 35);
  renderTrendBackChart('chartTrendBlue', d.back_freq, d.expected_back, d.window_size, COLORS.blue, COLORS.softBlue);

  // 和值走势
  const st = d.sum_trend;
  const sumChart = getChart('chartTrendSum');
  if (sumChart) {
    sumChart.setOption({
      textStyle: { fontFamily: FONT },
      tooltip: {
        ...TOOLTIP, trigger: 'axis',
        formatter: (params) => {
          const i = params[0].dataIndex;
          const x = st[i];
          return `<b>${x.code} 期 · ${x.date}</b><br/>前区和值：${x.sum}（后区和值 ${x.back_sum}）<br/>奇数 ${x.odd} 个 · 大号 ${x.big} 个<br/>跨度 ${x.span} · 三区比 ${x.zones}${x.consec ? ' · 含连号' : ''}`;
        },
      },
      grid: { left: 44, right: 18, top: 20, bottom: 46 },
      xAxis: {
        type: 'category', data: st.map((x) => x.code), axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } },
        axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: Math.max(1, Math.floor(st.length / 12)), formatter: (v) => shortIssue(v) },
      },
      yAxis: { type: 'value', min: 40, max: 150, axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [
        {
          type: 'line', data: st.map((x) => x.sum), smooth: 0.25, symbol: 'circle', symbolSize: 4,
          lineStyle: { width: 2, color: COLORS.red }, itemStyle: { color: COLORS.red }, areaStyle: { color: 'rgba(200,16,46,.06)' },
          markLine: {
            silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: COLORS.gold, width: 1.3 },
            label: { formatter: '理论均值 90', position: 'insideEndTop', fontSize: 10, color: COLORS.gold },
            data: [{ yAxis: 90 }],
          },
        },
      ],
    }, true);
  }

  // 和值分布
  const histChart = getChart('chartTrendSumHist');
  if (histChart) {
    const maxCnt = Math.max(...d.sum_hist.map((x) => x.count), 1);
    histChart.setOption({
      textStyle: { fontFamily: FONT },
      tooltip: { ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: (p) => `<b>和值 ${p[0].name}</b><br/>出现 ${p[0].value} 期（${((p[0].value / wl) * 100).toFixed(1)}%）` },
      grid: { left: 44, right: 14, top: 22, bottom: 40 },
      xAxis: {
        type: 'category', data: d.sum_hist.map((x) => x.label), axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } },
        axisLabel: { fontSize: 9.5, color: COLORS.muted, rotate: 32, interval: 0 },
      },
      yAxis: { type: 'value', axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [{
        type: 'bar', data: d.sum_hist.map((x) => x.count), barMaxWidth: 26,
        itemStyle: { color: (p) => (p.dataIndex >= 4 && p.dataIndex <= 6 ? 'rgba(200,16,46,.85)' : 'rgba(200,16,46,.35)'), borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: 'top', fontSize: 9.5, color: COLORS.muted, formatter: (p) => (p.value >= maxCnt * 0.55 ? p.value : '') },
      }],
    }, true);
  }

  // 奇偶 / 大小
  const oeChart = getChart('chartTrendOddBig');
  if (oeChart) {
    const ks = d.odd_even.map((x) => String(x.k));
    oeChart.setOption({
      textStyle: { fontFamily: FONT },
      color: [COLORS.red, COLORS.blue],
      legend: { top: 0, right: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11, color: COLORS.muted } },
      tooltip: { ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: (p) => `<b>${p[0].name} 个</b><br/>${p[0].seriesName}：${p[0].value} 期（${((p[0].value / wl) * 100).toFixed(1)}%）<br/>${p[1].seriesName}：${p[1].value} 期（${((p[1].value / wl) * 100).toFixed(1)}%）` },
      grid: { left: 44, right: 10, top: 32, bottom: 26 },
      xAxis: { type: 'category', data: ks, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 11, color: COLORS.muted, formatter: '{value} 个' } },
      yAxis: { type: 'value', axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [
        { name: '奇数个数', type: 'bar', data: d.odd_even.map((x) => x.count), barMaxWidth: 26, barGap: '10%', itemStyle: { color: 'rgba(200,16,46,.72)', borderRadius: [4, 4, 0, 0] } },
        { name: '大号个数', type: 'bar', data: d.big_small.map((x) => x.count), barMaxWidth: 26, itemStyle: { color: 'rgba(31,95,209,.72)', borderRadius: [4, 4, 0, 0] } },
      ],
    }, true);
  }

  // 三区比
  const maxZ = Math.max(...d.zones_top.map((x) => x.count), 1);
  $('#zonesList').innerHTML = d.zones_top.map((z) => `
    <div class="zone-row">
      <span class="zone-label">${z.pattern.replace(/:/g, ' : ')}</span>
      <span class="zone-bar"><i style="width:${(z.count / maxZ) * 100}%"></i></span>
      <span class="zone-val">${z.count} 期 · ${((z.count / wl) * 100).toFixed(1)}%</span>
    </div>`).join('');
  const avgF = wl * (5 / 35);
  const hotF = d.front_freq.reduce((a, c, i) => (c > d.front_freq[a] ? i : a), 0);
  const coldF = d.front_freq.reduce((a, c, i) => (c < d.front_freq[a] ? i : a), 0);
  $('#trendShapeNote').innerHTML = `前区理论每个号码平均出现 ${avgF.toFixed(1)} 次（${wl} 期 × 5 ÷ 35）。本窗口最热前区号 <b>${pad2(hotF + 1)}</b>（${d.front_freq[hotF]} 次），最冷 <b>${pad2(coldF + 1)}</b>（${d.front_freq[coldF]} 次）；极差约 ${((d.front_freq[hotF] - d.front_freq[coldF]) / Math.sqrt(avgF * 0.857)).toFixed(1)} 个标准误，属于随机波动范围。`;

  // 遗漏地图
  $('#omissionMapSub').innerHTML = `统计区间 ${d.from_code} – ${d.to_code}（${wl} 期）；当前遗漏为该号在最后一期（${d.to_code}）之后未出现的期数，最大遗漏为窗口内最长未出期数。颜色越深 = 当前遗漏 ÷ 平均间隔越大。`;
  const mapHtml = (arr, type, expect, scaleMax) => arr.map((x) => {
    const ratio = x.om / x.expect_gap;
    const alpha = Math.min(0.82, 0.10 + (x.om / scaleMax) * 0.72);
    const bg = type === 'red' ? `rgba(200,16,46,${alpha.toFixed(2)})` : `rgba(31,95,209,${alpha.toFixed(2)})`;
    const dark = alpha > 0.45;
    return `<div class="om-cell" style="background:${bg};color:${dark ? '#fff' : 'var(--ink)'}" title="号码 ${pad2(x.n)}：当前遗漏 ${x.om} 期（平均间隔 ${expect} 期，${ratio.toFixed(1)}×），窗口内最大遗漏 ${x.max_om} 期">
      <b>${pad2(x.n)}</b><span>${x.om}/${x.max_om}</span>
    </div>`;
  }).join('');
  $('#omissionMapRed').innerHTML = mapHtml(d.omission_front, 'red', 7, Math.max(18, ...d.omission_front.map((x) => x.om)));
  $('#omissionMapBlue').innerHTML = mapHtml(d.omission_back, 'blue', 6, Math.max(18, ...d.omission_back.map((x) => x.om)));
}

function renderTrendFrontChart(id, counts, expected, wl, hotColor, softColor, name, total) {
  const chart = getChart(id);
  if (!chart) return;
  const rates = counts.map((c) => +((c / wl) * 100).toFixed(2));
  const labels = Array.from({ length: total }, (_, i) => pad2(i + 1));
  const line = (expected / wl) * 100;
  const sorted = counts.map((c, i) => [c, i]).sort((a, b) => b[0] - a[0]);
  const topSet = new Set(sorted.slice(0, 5).map((x) => x[1] + 1));
  chart.setOption({
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const i = params[0].dataIndex;
        return `<b>${name} ${labels[i]}</b><br/>出现 ${counts[i]} 次 · 出现率 ${rates[i].toFixed(2)}%<br/>理论 ${line.toFixed(2)}% · 偏差 ${rates[i] >= line ? '+' : ''}${(rates[i] - line).toFixed(2)} 个百分点`;
      },
    },
    grid: { left: 44, right: 10, top: 26, bottom: 24 },
    xAxis: { type: 'category', data: labels, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: 0 } },
    yAxis: { type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
    series: [{
      name: '出现率', type: 'bar', data: rates, barMaxWidth: 13,
      itemStyle: { color: (p) => (topSet.has(p.dataIndex + 1) ? hotColor : softColor), borderRadius: [3, 3, 0, 0] },
      markLine: {
        silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: COLORS.gold, width: 1.3 },
        label: { formatter: '理论 ' + line.toFixed(2) + '%', position: 'insideEndTop', fontSize: 10, color: COLORS.gold },
        data: [{ yAxis: +line.toFixed(2) }],
      },
    }],
  }, true);
}

function renderTrendBackChart(id, counts, expected, wl, hotColor, softColor) {
  const chart = getChart(id);
  if (!chart) return;
  const rates = counts.map((c) => +((c / wl) * 100).toFixed(2));
  const labels = Array.from({ length: counts.length }, (_, i) => pad2(i + 1));
  const line = (expected / wl) * 100;
  const sorted = counts.map((c, i) => [c, i]).sort((a, b) => b[0] - a[0]);
  const topSet = new Set(sorted.slice(0, 2).map((x) => x[1] + 1));
  chart.setOption({
    textStyle: { fontFamily: FONT },
    tooltip: {
      ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const i = params[0].dataIndex;
        return `<b>后区 ${labels[i]}</b><br/>出现 ${counts[i]} 次 · 出现率 ${rates[i].toFixed(2)}%<br/>理论 ${line.toFixed(2)}% · 偏差 ${rates[i] >= line ? '+' : ''}${(rates[i] - line).toFixed(2)} 个百分点`;
      },
    },
    grid: { left: 44, right: 10, top: 26, bottom: 24 },
    xAxis: { type: 'category', data: labels, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 10.5, color: COLORS.muted, interval: 0 } },
    yAxis: { type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
    series: [{
      name: '出现率', type: 'bar', data: rates, barMaxWidth: 24,
      itemStyle: { color: (p) => (topSet.has(p.dataIndex + 1) ? hotColor : softColor), borderRadius: [4, 4, 0, 0] },
      markLine: {
        silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: COLORS.gold, width: 1.3 },
        label: { formatter: '理论 ' + line.toFixed(2) + '%', position: 'insideEndTop', fontSize: 10, color: COLORS.gold },
        data: [{ yAxis: +line.toFixed(2) }],
      },
    }],
  }, true);
}