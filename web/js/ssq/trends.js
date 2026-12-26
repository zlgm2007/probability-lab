/* 走势分析页：窗口切换、频率/遗漏/和值/形态图表 */
'use strict';
/* ================================================================== 走势分析 */
function ensureTrends() {
  if (!state.trends || state.trends.window !== state.trendWindow) {
    loadTrends(state.trendWindow);
  } else if (state.tab === 'trends') {
    renderTrendsCharts(state.trends);
  }
}

async function loadTrends(w) {
  state.trendWindow = w;
  $$('#trendWindowChips .chip').forEach((c) => c.classList.toggle('active', String(c.dataset.window) === String(w)));
  try {
    const tr = await api(`/api/trends?window=${encodeURIComponent(w)}`);
    state.trends = tr;
    if (state.tab === 'trends') renderTrends(tr);
  } catch (e) { toast(e.message, true); }
}

function renderTrends(tr) {
  const s = tr.summary;
  $('#trendKpis').innerHTML = [
    kpiCard({ tone: 'red', label: '统计窗口', value: `${tr.window_size}<small>期</small>`, sub: `${tr.from_code} ~ ${tr.to_code}` }),
    kpiCard({ tone: 'gold', label: '平均和值', value: s.avg_sum.toFixed(1), sub: '理论均值 102.0' }),
    kpiCard({ tone: 'blue', label: '平均跨度', value: s.avg_span.toFixed(1), sub: '最大红球 − 最小红球' }),
    kpiCard({ tone: 'green', label: '含连号的期数占比', value: (s.consec_rate * 100).toFixed(1) + '%', sub: '随机理论约 66%' }),
    kpiCard({ label: '平均奇数个数', value: s.odd_mean.toFixed(2), sub: '理论均值 3.00' }),
    kpiCard({ label: '平均大号个数（≥17）', value: s.big_mean.toFixed(2), sub: '理论均值 3.00' }),
  ].join('');
  $('#omissionMapSub').textContent = `窗口：${tr.window === 'all' ? '全历史' : '近 ' + tr.window_size + ' 期'}（${tr.from_code} ~ ${tr.to_code}）。当前遗漏按全历史计算；窗口内最大遗漏只统计该窗口。颜色越深 = 当前遗漏相对平均间隔越大。`;
  renderTrendsCharts(tr);
}

function renderTrendsCharts(tr) {
  if (state.tab !== 'trends') return;
  const n = tr.window_size;
  const s = tr.summary;
  const redLabels = Array.from({ length: 33 }, (_, i) => pad2(i + 1));
  const blueLabels = Array.from({ length: 16 }, (_, i) => pad2(i + 1));
  const redRates = tr.red_freq.map((c) => +((c / n) * 100).toFixed(2));
  const blueRates = tr.blue_freq.map((c) => +((c / n) * 100).toFixed(2));

  const freqBar = (id, labels, rates, expected, color, softColor, counts) => {
    const chart = getChart(id);
    if (!chart) return;
    const sorted = rates.map((v, i) => [v, i]).sort((a, b) => b[0] - a[0]);
    const topSet = new Set(sorted.slice(0, labels.length > 20 ? 6 : 4).map((x) => x[1] + 1));
    chart.setOption({
      textStyle: { fontFamily: FONT },
      tooltip: {
        ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: (ps) => {
          const i = ps[0].dataIndex;
          return `<b>${labels[i]}</b><br/>窗口内出现：${counts[i]} 期（${rates[i].toFixed(2)}%）<br/>理论期望：${(n * (labels.length > 20 ? 6 / 33 : 1 / 16)).toFixed(1)} 期（${expected.toFixed(2)}%）`;
        },
      },
      grid: { left: 42, right: 10, top: 22, bottom: 26 },
      xAxis: {
        type: 'category', data: labels, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } },
        axisLabel: { fontSize: labels.length > 20 ? 9 : 10.5, color: COLORS.muted, interval: 0 },
      },
      yAxis: { type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [{
        type: 'bar', data: rates, barMaxWidth: 13,
        itemStyle: { color: (p) => (topSet.has(p.dataIndex + 1) ? color : softColor), borderRadius: [3, 3, 0, 0] },
        markLine: {
          silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: COLORS.gold, width: 1.3 },
          label: { formatter: `理论 ${expected.toFixed(2)}%`, fontSize: 10, color: COLORS.gold, position: 'insideEndTop' },
          data: [{ yAxis: expected }],
        },
      }],
    }, true);
  };
  freqBar('chartTrendRed', redLabels, redRates, (6 / 33) * 100, COLORS.red, COLORS.softRed, tr.red_freq);
  freqBar('chartTrendBlue', blueLabels, blueRates, (1 / 16) * 100, COLORS.blue, COLORS.softBlue, tr.blue_freq);

  // 和值走势
  const chartSum = getChart('chartTrendSum');
  if (chartSum) {
    const series = tr.sum_trend;
    chartSum.setOption({
      textStyle: { fontFamily: FONT },
      tooltip: {
        ...TOOLTIP, trigger: 'axis',
        formatter: (ps) => {
          const d = series[ps[0].dataIndex];
          return `<b>第 ${d.code} 期 · ${d.date}</b><br/>红球和值：${d.sum}<br/>奇偶比：${d.odd}:${6 - d.odd} · 大小比：${d.big}:${6 - d.big}<br/>跨度：${d.span} · 连号：${d.consec || '无'} 组 · 三区比：${d.zones}<br/>AC 值：${d.ac}`;
        },
      },
      grid: { left: 42, right: 14, top: 20, bottom: 26 },
      xAxis: {
        type: 'category', data: series.map((d) => d.code), boundaryGap: false, axisTick: { show: false },
        axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: Math.max(0, Math.floor(series.length / 8) - 1), formatter: (v) => shortIssue(v) },
      },
      yAxis: { type: 'value', scale: true, axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [{
        type: 'line', data: series.map((d) => d.sum), smooth: 0.25, symbol: 'circle', symbolSize: 5, showSymbol: false,
        lineStyle: { width: 2.2, color: COLORS.gold }, itemStyle: { color: COLORS.gold },
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(196,138,44,.28)' }, { offset: 1, color: 'rgba(196,138,44,0)' }] } },
        markLine: {
          silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: COLORS.red, width: 1.1 },
          label: { formatter: `理论均值 102`, fontSize: 10, color: COLORS.red, position: 'insideEndTop' },
          data: [{ yAxis: 102 }],
        },
      }],
    }, true);
  }

  // 和值分布
  const chartHist = getChart('chartTrendSumHist');
  if (chartHist) {
    const hist = tr.sum_hist;
    chartHist.setOption({
      textStyle: { fontFamily: FONT },
      tooltip: {
        ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: (ps) => {
          const d = hist[ps[0].dataIndex];
          return `<b>和值 ${d.label}</b><br/>出现 ${d.count} 期（${fmtPct(d.count / n, 1)}）`;
        },
      },
      grid: { left: 42, right: 12, top: 22, bottom: 34 },
      xAxis: {
        type: 'category', data: hist.map((d) => d.label), axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } },
        axisLabel: { fontSize: 9.5, color: COLORS.muted, interval: 0, rotate: 32 },
      },
      yAxis: { type: 'value', name: '期数', nameTextStyle: { fontSize: 10, color: COLORS.muted }, minInterval: 1, axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [{
        type: 'bar', data: hist.map((d) => d.count), barMaxWidth: 26,
        itemStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: '#d9a24e' }, { offset: 1, color: '#e8c88f' }] }, borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: 'top', fontSize: 10, color: COLORS.muted, formatter: (p) => (p.value ? p.value : '') },
      }],
    }, true);
  }

  // 奇数 / 大号分布
  const chartOdd = getChart('chartTrendOddBig');
  if (chartOdd) {
    const ks = tr.odd_even.map((d) => d.k + ' 个');
    chartOdd.setOption({
      textStyle: { fontFamily: FONT },
      color: [COLORS.red, COLORS.blue],
      legend: { top: 0, right: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11, color: COLORS.muted } },
      tooltip: {
        ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: (ps) => {
          const i = ps[0].dataIndex;
          return `<b>含 ${i} 个</b><br/>奇数个数：${tr.odd_even[i].count} 期（${fmtPct(tr.odd_even[i].count / n, 1)}）<br/>大号（≥17）个数：${tr.big_small[i].count} 期（${fmtPct(tr.big_small[i].count / n, 1)}）`;
        },
      },
      grid: { left: 42, right: 12, top: 34, bottom: 26 },
      xAxis: { type: 'category', data: ks, axisTick: { show: false }, axisLine: { lineStyle: { color: '#d8cfc0' } }, axisLabel: { fontSize: 10.5, color: COLORS.muted } },
      yAxis: { type: 'value', minInterval: 1, axisLabel: { fontSize: 10, color: COLORS.muted }, splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } } },
      series: [
        { name: '奇数个数', type: 'bar', data: tr.odd_even.map((d) => d.count), barMaxWidth: 16, itemStyle: { color: COLORS.red, borderRadius: [3, 3, 0, 0] } },
        { name: '大号(≥17)个数', type: 'bar', data: tr.big_small.map((d) => d.count), barMaxWidth: 16, itemStyle: { color: COLORS.blue, borderRadius: [3, 3, 0, 0] } },
      ],
    }, true);
  }

  // 三区比
  const maxZone = Math.max(1, ...tr.zones_top.map((z) => z.count));
  $('#zonesList').innerHTML = tr.zones_top.map((z) => `
    <div class="zone-item">
      <span class="zone-pattern">${z.pattern}</span>
      <span class="zone-bar"><i style="width:${Math.max(4, (z.count / maxZone) * 100)}%"></i></span>
      <span class="zone-val">${z.count} 期 · ${((z.count / n) * 100).toFixed(1)}%</span>
    </div>`).join('');
  $('#trendShapeNote').textContent = `窗口内平均和值 ${s.avg_sum}（理论 102.0）、平均跨度 ${s.avg_span}、平均 AC 值 ${s.avg_ac}、连号出现率 ${(s.consec_rate * 100).toFixed(1)}%（随机理论约 66.0%）。这些偏差是随机波动，不是可稳定利用的规律。`;

  // 遗漏地图
  const cell = (d, type, maxRef) => {
    const ratio = Math.min(1, d.om / (maxRef * 0.75 || 1));
    const base = type === 'red' ? '200,16,46' : '31,95,209';
    const bg = `rgba(${base},${(0.04 + ratio * 0.24).toFixed(3)})`;
    const barW = Math.min(100, (d.om / (maxRef || 1)) * 100);
    return `<div class="om-cell ${type}" style="background:${bg}" title="${type === 'red' ? '红球' : '蓝球'} ${pad2(d.n)}：当前遗漏 ${d.om} 期（全历史），窗口内最大遗漏 ${d.max_om} 期，理论平均间隔 ${d.expect_gap} 期">
      <span class="om-n">${pad2(d.n)}</span>
      <span class="om-v">${d.om}<small>max ${d.max_om}</small></span>
      <span class="om-bar-mini"><i style="width:${barW}%"></i></span>
    </div>`;
  };
  const maxRed = Math.max(1, ...tr.omission_red.map((d) => d.om));
  const maxBlue = Math.max(1, ...tr.omission_blue.map((d) => d.om));
  $('#omissionMapRed').innerHTML = tr.omission_red.map((d) => cell(d, 'red', Math.max(maxRed, 8))).join('');
  $('#omissionMapBlue').innerHTML = tr.omission_blue.map((d) => cell(d, 'blue', Math.max(maxBlue, 16))).join('');
}

