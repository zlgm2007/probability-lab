/* 总览页渲染：最新开奖、号码频率、遗漏排行 */
'use strict';
/* ================================================================== 总览 */
async function ensureOverview() {
  if (!state.overview) {
    try { await loadOverview(); } catch (e) { toast(e.message, true); }
    return;
  }
  if (state.tab === 'overview') {
    renderOverviewFreq();
  }
}

async function loadOverview() {
  const ov = await api('/api/overview');
  state.overview = ov;
  renderOverview(ov);
}

function renderOverview(ov) {
  const latest = ov.latest;
  const n = ov.stats.draws_count;
  const st = ov.storage || {};
  const rf = ov.refresh || {};
  const rfMeta = rf.meta || {};
  const storeName = st.backend === 'mysql' ? 'MySQL' : 'SQLite';
  const lastCheck = rfMeta.last_check_at ? String(rfMeta.last_check_at).slice(11, 16) : '';
  const checkText = lastCheck ? `已检查 ${lastCheck}` : '尚未检查';
  $('#dataStatus').textContent = `数据截至 ${latest.date} · ${fmtInt(n)} 期 · ${storeName}`;
  $('#dataStatus').title = `存储：${st.dsn || storeName} · ${checkText}${rfMeta.last_check_result ? '：' + rfMeta.last_check_result : ''}；点击右侧「检查更新」可立即抓取官网新开奖`;
  $('#heroNext').textContent = `下一期 · 第 ${ov.next_draw.code} 期 · ${ov.next_draw.date} 周${ov.next_draw.week}`;
  $('#heroLatestMeta').textContent = `${latest.code} 期 · ${latest.date} 周${latest.week}`;
  $('#heroLatestBalls').innerHTML =
    latest.reds.map((x) => ball(x, 'red', 'lg')).join('') +
    `<span style="width:5px"></span>` + ball(latest.blue, 'blue', 'lg');

  const first = latest.prizes.find((p) => p.tier === 1) || {};
  const heroStats = [
    ['上期销售额', latest.sales ? `¥${(latest.sales / 1e8).toFixed(2)} 亿` : '—'],
    ['奖池资金', `¥${(latest.poolmoney / 1e8).toFixed(2)} 亿`],
    ['红球和值', `${latest.sum}`],
    ['一等奖', first.num ? `${first.num} 注` : '0 注'],
    ['单注一等奖', first.money ? `¥${fmtInt(first.money)}` : '—'],
    ['开奖日期', `${latest.date}`],
  ];
  $('#heroLatestStats').innerHTML = heroStats
    .map(([k, v]) => `<div class="hero-stat"><span>${k}</span><b>${v}</b></div>`).join('');
  const intervalMin = rf.enabled && rf.interval_seconds > 0 ? Math.round(rf.interval_seconds / 60) : 0;
  const autoText = !rf.enabled ? '自动检查：已关闭'
    : intervalMin >= 60 ? `自动检查：每 ${(intervalMin / 60).toFixed(intervalMin % 60 ? 1 : 0)} 小时`
    : intervalMin > 0 ? `自动检查：每 ${intervalMin} 分钟` : '自动检查：仅启动时';
  $('#heroChips').innerHTML = [
    `全历史 ${fmtInt(n)} 期`,
    `${ov.stats.first_code} – ${ov.stats.last_code}`,
    `存储：${storeName}`,
    autoText,
    `${checkText}${rfMeta.last_check_result ? ' · ' + rfMeta.last_check_result : ''}`,
    '数据源：中国福彩网官方接口',
  ].map((t) => `<span class="hero-chip">${t}</span>`).join('');

  const p = ov.probability;
  const ev = ov.ev;
  const poolYi = latest.poolmoney / 1e8;
  const gapYi = (ov.special_threshold - latest.poolmoney) / 1e8;
  $('#overviewKpis').innerHTML = [
    kpiCard({
      tone: 'red', label: '单注任意奖概率（标准）',
      value: `${(p.any_std * 100).toFixed(2)}<small>%</small>`,
      sub: `约 1 / ${(1 / p.any_std).toFixed(1)} · 特别规定含福运奖时 ${(p.any_special * 100).toFixed(2)}%`,
    }),
    kpiCard({
      tone: 'gold', label: '单注期望返还（历史浮动奖均值估算）',
      value: `¥${ev.per_ticket_std.toFixed(3)}`,
      sub: `返还率 ${(ev.return_rate_std * 100).toFixed(1)}% · 每注 2 元期望亏 ¥${(2 - ev.per_ticket_std).toFixed(3)}`,
    }),
    kpiCard({
      tone: 'blue', label: '全蓝覆盖保底',
      value: `¥32<small>/ 16 注</small>`,
      sub: '覆盖全部 16 个蓝球 → 必中至少 ¥5，保底净亏 ¥27',
    }),
    kpiCard({
      tone: 'green', label: '当前奖池',
      value: `¥${poolYi.toFixed(2)}<small>亿</small>`,
      sub: ov.special_active
        ? '奖池 ≥ 15 亿，特别规定已触发（福运奖生效）'
        : `距 15 亿特别规定线还差 ¥${gapYi.toFixed(2)} 亿，当前按标准规则`,
    }),
  ].join('');
  $('#calloutReturn').textContent = (ev.return_rate_std * 100).toFixed(1);

  renderOverviewFreq();

  // 遗漏 TOP
  const nums = ov.numbers;
  const maxRedOm = Math.max(...nums.overdue_red.map((x) => x.omission), 1);
  const maxBlueOm = Math.max(...nums.overdue_blue.map((x) => x.omission), 1);
  const omRow = (x, type, max) => `
    <div class="om-item">
      ${ball(x.n, type, 'sm')}
      <div class="om-bar ${type}"><i style="width:${Math.max(6, (x.omission / max) * 100)}%"></i></div>
      <div class="om-meta"><b>${x.omission}</b> 期 · ${x.ratio.toFixed(1)}×</div>
    </div>`;
  $('#omissionList').innerHTML = `
    <div>
      <div class="om-group-title"><span class="dot dot-red"></span>红球 · 平均间隔 5.5 期</div>
      ${nums.overdue_red.map((x) => omRow(x, 'red', maxRedOm)).join('')}
    </div>
    <div>
      <div class="om-group-title"><span class="dot dot-blue"></span>蓝球 · 平均间隔 16 期</div>
      ${nums.overdue_blue.map((x) => omRow(x, 'blue', maxBlueOm)).join('')}
    </div>
    <div class="mini-note">“倍数”= 当前遗漏 ÷ 平均间隔。遗漏 20 期的号码下一期出现概率仍是 6/33，并不会因为“憋久了”更高。</div>`;

  // 上期奖级明细
  const tierCond = {};
  ov.tier_table_std.forEach((t) => { tierCond[t.tier] = t.condition; });
  $('#latestPrizeSub').textContent = `第 ${latest.code} 期 · ${latest.date} 周${latest.week} · 销售额 ¥${fmtInt(latest.sales || 0)} · 奖池 ¥${fmtInt(latest.poolmoney || 0)}`;
  $('#latestPrizeTable tbody').innerHTML = latest.prizes.map((pr) => {
    const color = pr.tier === 1 ? COLORS.red : pr.tier === 2 ? COLORS.gold : COLORS.muted;
    return `<tr>
      <td><span class="tier-dot" style="background:${color}"></span><b>${pr.name}</b></td>
      <td style="color:var(--muted);font-size:12px">${tierCond[pr.tier] || ''}</td>
      <td class="num">${pr.num === null || pr.num === undefined ? '—' : fmtInt(pr.num)}</td>
      <td class="num"><b>${pr.money ? fmtMoney(pr.money, 0) : '—'}</b>${pr.money_raw && pr.money_raw.includes('含') ? `<div style="font-size:10.5px;color:var(--muted)">${pr.money_raw.replace(/[0-9]+/g, (m) => fmtInt(m))}</div>` : ''}</td>
    </tr>`;
  }).join('');

  // 近期开奖
  $('#recentList').innerHTML = ov.recent.map((d) => `
    <div class="recent-item">
      <div class="recent-meta"><b>第 ${d.code} 期</b><span>${d.date} 周${d.week}</span></div>
      <div class="balls">${d.reds.map((r) => ball(r, 'red', 'sm')).join('')}${ball(d.blue, 'blue', 'sm')}</div>
      <div class="recent-sum">和值 ${d.sum}</div>
    </div>`).join('');
}

function kpiCard({ tone = '', label, value, sub = '' }) {
  return `<div class="kpi ${tone ? 'tone-' + tone : ''}">
    <div class="kpi-label">${label}</div>
    <div class="kpi-value">${value}</div>
    <div class="kpi-sub">${sub}</div>
  </div>`;
}

function renderOverviewFreq() {
  const ov = state.overview;
  if (!ov || state.tab !== 'overview') return;
  const kind = state.freqKind;
  const nums = ov.numbers;
  const n = ov.stats.draws_count;
  let labels, allRates, recentRates, expected, color, recentColor;
  if (kind === 'red') {
    labels = Array.from({ length: 33 }, (_, i) => pad2(i + 1));
    allRates = nums.red_freq_all.map((c) => +((c / n) * 100).toFixed(2));
    recentRates = nums.red_freq_100.map((c) => +c.toFixed(2));
    expected = (6 / 33) * 100;
    color = COLORS.red; recentColor = '#e2a54a';
  } else {
    labels = Array.from({ length: 16 }, (_, i) => pad2(i + 1));
    allRates = nums.blue_freq_all.map((c) => +((c / n) * 100).toFixed(2));
    recentRates = nums.blue_freq_100.map((c) => +c.toFixed(2));
    expected = (1 / 16) * 100;
    color = COLORS.blue; recentColor = '#e2a54a';
  }
  const chart = getChart('chartFreqOverview');
  if (!chart) return;
  chart.setOption({
    textStyle: { fontFamily: FONT },
    color: [color, recentColor],
    legend: { top: 0, right: 0, itemWidth: 10, itemHeight: 10, itemGap: 14, textStyle: { fontSize: 11, color: COLORS.muted } },
    tooltip: {
      ...TOOLTIP, trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const i = params[0].dataIndex;
        return `<b>${kind === 'red' ? '红球 ' : '蓝球 '}${labels[i]}</b><br/>` +
          `全历史出现率：${allRates[i].toFixed(2)}%<br/>近 100 期出现率：${recentRates[i].toFixed(2)}%<br/>理论值：${expected.toFixed(2)}%`;
      },
    },
    grid: { left: 44, right: 10, top: 34, bottom: 26 },
    xAxis: {
      type: 'category', data: labels, axisTick: { show: false },
      axisLine: { lineStyle: { color: '#d8cfc0' } },
      axisLabel: { fontSize: kind === 'red' ? 9.5 : 10.5, color: COLORS.muted, interval: 0 },
    },
    yAxis: {
      type: 'value', axisLabel: { formatter: '{value}%', fontSize: 10, color: COLORS.muted },
      splitLine: { lineStyle: { type: 'dashed', color: COLORS.grid } },
    },
    series: [
      {
        name: '全历史', type: 'bar', data: allRates, barMaxWidth: 12, barGap: '12%',
        itemStyle: { color, borderRadius: [3, 3, 0, 0] },
        markLine: {
          silent: true, symbol: 'none',
          lineStyle: { type: 'dashed', color: COLORS.gold, width: 1.3 },
          label: { formatter: `理论 ${expected.toFixed(2)}%`, fontSize: 10, color: COLORS.gold, position: 'insideEndTop' },
          data: [{ yAxis: expected }],
        },
      },
      {
        name: '近 100 期', type: 'bar', data: recentRates, barMaxWidth: 12,
        itemStyle: { color: recentColor, borderRadius: [3, 3, 0, 0] },
      },
    ],
  }, true);
}


/* ================================================================== 数据更新 */
async function refreshDataNow() {
  const btn = $('#refreshBtn');
  if (!btn || btn.disabled) return;
  const label = $('#refreshBtnText') || btn;
  const oldText = label.textContent;
  btn.disabled = true;
  btn.classList.add('busy');
  label.textContent = '检查中…';
  try {
    const res = await api('/api/refresh', { method: 'POST', body: JSON.stringify({ reason: 'manual' }) });
    if (res.skipped) {
      toast(res.message || '已有更新检查正在进行');
      return;
    }
    if (res.ok && res.new_codes && res.new_codes.length) {
      toast(`新增 ${res.new_codes.length} 期开奖（${res.new_codes.join('、')}），9 个模型已重算`);
      resetDataCaches();
      await reloadAfterUpdate();
    } else if (res.ok) {
      toast(res.message || '已是最新');
      await loadOverview().catch(() => {});
    } else {
      toast(res.message || '检查失败', true);
      await loadOverview().catch(() => {});
    }
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.classList.remove('busy');
    label.textContent = oldText;
  }
}

function resetDataCaches() {
  Object.keys(state.charts).forEach((id) => disposeChart(id));
  state.overview = null;
  state.models = [];
  state.backtest = null;
  state.rules = null;
  state.trends = null;
  state.predictions = [];
  state.archive = { data: null, loading: false };
  state.bt = { mode: state.bt.mode, data: {}, loading: false };
  state.curve = { model: state.curve.model, special: state.curve.special, data: null, cache: {}, loading: false };
  state.planner.plan = null;
  state.planner.loadedOnce = false;
  state.planner.expanded = false;
  state.planner.loading = false;
}

async function reloadAfterUpdate() {
  await Promise.all([
    loadOverview().catch((e) => toast(e.message, true)),
    loadModels().catch((e) => toast(e.message, true)),
  ]);
  loadPredictions();
  switchTab(state.tab, { keepScroll: true });
}
