/* 大乐透 · 预测留档页：筛选、统计、表格、明细弹窗、按期盈亏、删除与导出 CSV */
'use strict';
/* ================================================================== 预测留档（大乐透） */
function ensureArchive() {
  const sel = $('#archiveModel');
  if (sel && sel.options.length <= 1 && state.models.length) {
    state.models.forEach((m) => {
      const o = document.createElement('option');
      o.value = m.key; o.textContent = m.name;
      sel.appendChild(o);
    });
  }
  loadArchive();
}

function archiveQuery() {
  const p = new URLSearchParams();
  const issue = $('#archiveIssue').value.trim();
  const model = $('#archiveModel').value;
  const ev = $('#archiveState').value;
  const src = $('#archiveSource').value;
  const app = $('#archiveAppended').value;
  if (issue) p.set('issue', issue);
  if (model) p.set('model', model);
  if (ev !== '') p.set('evaluated', ev);
  if (src) p.set('source', src);
  if (app !== '') p.set('appended', app);
  const s = p.toString();
  return s ? `?${s}` : '';
}

async function loadArchive() {
  const a = state.archive;
  if (a.loading) { a.pending = true; return; }
  a.loading = true;
  try {
    const data = await api(`/predictions${archiveQuery()}`);
    a.data = data;
    if (state.tab === 'archive') renderArchive(data);
  } catch (e) {
    toast(e.message, true);
  } finally {
    a.loading = false;
    if (a.pending) { a.pending = false; loadArchive(); }
  }
}

function renderArchive(data) {
  const items = data.items || [];
  const sm = data.summary || {};
  const profit = sm.profit || 0;
  $('#archiveKpis').innerHTML = [
    kpiCard({
      label: '留档记录数', value: `${fmtInt(sm.total || 0)}<small>条</small>`,
      sub: `已结算 ${fmtInt(sm.settled || 0)} 条 · 待开奖 ${fmtInt(sm.pending || 0)} 条 · 当前筛选条件下`,
    }),
    kpiCard({
      tone: 'gold', label: '累计投入（已结算记录）', value: fmtMoney(sm.cost || 0, 0),
      sub: `累计奖金 ${fmtMoney(sm.payout || 0, 0)} · 中奖 ${fmtInt(sm.winning_records || 0)} 条记录 / ${fmtInt(sm.winning_tickets || 0)} 注`,
    }),
    kpiCard({
      tone: profit >= 0 ? 'green' : 'red', label: '累计盈亏',
      value: `<span class="${profit >= 0 ? 'pos' : 'neg'}">${fmtSignedMoney(profit, 2)}</span>`,
      sub: profit < 0 ? `净亏损 ${fmtMoney(Math.abs(profit), 2)} · 亏损率 ${fmtPct(Math.abs(sm.roi || 0), 1)}` : `净盈利 ${fmtMoney(profit, 2)} · 回报率 ${fmtPct(sm.roi || 0, 1)}`,
    }),
    kpiCard({
      tone: (sm.roi || 0) >= 0 ? 'green' : 'red', label: '累计回报率（奖金 / 成本）',
      value: `${fmtPct(sm.roi || 0, 1)}`,
      sub: '奖金合计 ÷ 成本合计；成本极小样本下，单次中奖即可让回报率大幅波动',
    }),
  ].join('');

  const tierCounts = sm.tier_counts || {};
  const tierChips = Object.keys(tierCounts).sort((a, b) => a - b).map((k) => `<span class="tier-chip">${DLT.TIER_NAMES[k] || k} <b>×${fmtInt(tierCounts[k])}</b></span>`).join('');

  $('#archiveTableTitle').textContent = `留档记录（${fmtInt(items.length)} 条）`;
  $('#archiveTableSub').textContent = items.length
    ? `共 ${fmtInt(items.length)} 条记录：已结算 ${fmtInt(sm.settled || 0)} 条，待开奖 ${fmtInt(sm.pending || 0)} 条${tierChips ? '；已结算中奖记录奖级分布：' : ''}`
    : '当前没有符合条件的记录。到「智能选号」生成方案后点击「保存本期预测」，或点击「全部投注」批量保存全部模型。';
  const tierSub = $('#archiveTableSub');
  if (tierChips) {
    const chipsEl = document.createElement('span');
    chipsEl.className = 'tier-chips';
    chipsEl.innerHTML = tierChips;
    tierSub.appendChild(chipsEl);
  }

  const body = $('#archiveTableBody');
  const foot = $('#archiveTableFoot');
  if (!items.length) {
    body.innerHTML = `<tr><td colspan="15"><div class="prediction-empty">${sm.total === undefined ? '加载中…' : '当前筛选条件下没有留档记录。'}</div></td></tr>`;
    foot.innerHTML = '';
  } else {
    body.innerHTML = items.map((it) => {
      const r = it.result || {};
      const ev = it.evaluated && r && r.draw;
      const win = (r.profit || 0) > 0;
      const drawHtml = ev ? `<span class="balls">${(r.draw.fronts || []).map((x) => ball(x, 'red', 'xs')).join('')}${(r.draw.backs || []).map((x) => ball(x, 'blue', 'xs')).join('')}</span><div class="bt-delta">${r.draw.date || ''} · ${r.draw.code} 期</div>` : '<span style="color:var(--muted-2)">开奖后自动结算</span>';
      const resultHtml = ev
        ? `<span class="status-badge ${win ? 'done' : 'lose'}">${win ? '盈利' : ((r.profit || 0) === 0 ? '持平' : '亏损')}</span>`
        : '<span class="status-badge pending">待开奖</span>';
      const bestName = ev ? (r.best_tier_name || '未中奖') : '—';
      const bestCls = ev && r.best_tier && r.best_tier <= 3 ? 'tag tag-red' : (ev && r.best_tier ? 'tag tag-gold' : 'tag tag-auto');
      return `<tr data-pid="${it.id}">
        <td><b>第 ${it.target_issue} 期</b></td>
        <td><b>${it.model_name}</b></td>
        <td><span class="${it.source === 'auto' ? 'tag tag-auto' : 'tag tag-gold'}">${it.source === 'auto' ? '全模型自动' : '手动方案'}</span></td>
        <td class="num"><b>${fmtMoney(it.budget, 0)}</b><div class="bt-delta">${it.tickets_count} 注 · ${it.appended ? '追加 ¥3' : '基本 ¥2'}</div></td>
        <td><span class="balls">${it.pick_fronts.map((x) => ball(x, 'red', 'xs')).join('')}${it.pick_backs.map((x) => ball(x, 'blue', 'xs')).join('')}</span></td>
        <td style="color:var(--muted);font-size:12px;white-space:nowrap">${String(it.created_at || '').replace('T', ' ').slice(5, 16)}</td>
        <td>${resultHtml}</td>
        <td>${drawHtml}</td>
        <td class="num">${ev ? fmtInt(r.winning_tickets || 0) : '—'}</td>
        <td>${ev ? `<span class="${bestCls}">${bestName}</span>` : '—'}</td>
        <td class="num">${ev ? fmtMoney(r.total_payout || 0, 0) : '—'}</td>
        <td class="num">${ev ? `<b class="${win ? 'pos' : 'neg'}">${fmtSignedMoney(r.profit || 0, 0)}</b>` : '—'}</td>
        <td class="num">${ev ? fmtPct(r.roi || 0, 1) : '—'}</td>
        <td><button class="btn btn-soft btn-sm" data-arch-action="detail">明细</button></td>
        <td><button class="btn btn-text btn-sm danger-text" data-arch-action="delete">删除</button></td>
      </tr>`;
    }).join('');
    const totalCost = items.reduce((s, it) => s + (Number(it.budget) || 0), 0);
    const settled = items.filter((it) => it.evaluated && it.result);
    const totalWin = settled.reduce((s, it) => s + (Number(it.result.total_payout) || 0), 0);
    const totalProfit = settled.reduce((s, it) => s + (Number(it.result.profit) || 0), 0);
    foot.innerHTML = `<b>当前筛选合计：</b>${fmtInt(items.length)} 条记录 · 全部记录预算合计 ${fmtMoney(totalCost, 0)}（含待开奖）；已结算 ${fmtInt(settled.length)} 条：成本 ${fmtMoney(sm.cost || 0, 0)}，奖金 ${fmtMoney(totalWin, 0)}，盈亏 <b class="${totalProfit >= 0 ? 'pos' : 'neg'}">${fmtSignedMoney(totalProfit, 0)}</b>。`;
  }

  renderArchiveByIssue(sm.by_issue || []);
}

function renderArchiveByIssue(rows) {
  const card = $('#archiveByIssueCard');
  const body = $('#archiveByIssueBody');
  if (!card || !body) return;
  if (!rows.length) { card.hidden = true; return; }
  card.hidden = false;
  const maxAbs = Math.max(...rows.map((r) => Math.abs(r.profit)), 1);
  body.innerHTML = rows.map((r) => {
    const win = r.profit > 0;
    const w = Math.min(100, (Math.abs(r.profit) / maxAbs) * 100);
    return `<tr>
      <td><b>第 ${r.issue} 期</b></td>
      <td class="num">${fmtMoney(r.cost, 0)}</td>
      <td class="num">${fmtMoney(r.payout, 0)}</td>
      <td class="num"><b class="${win ? 'pos' : (r.profit === 0 ? '' : 'neg')}">${fmtSignedMoney(r.profit, 0)}</b></td>
      <td class="num">${fmtPct(r.roi, 1)}</td>
    </tr>
    <tr class="issue-bar-row"><td colspan="5"><span class="issue-bar ${win ? 'win' : 'lose'}" style="width:${w}%"></span></td></tr>`;
  }).join('');
}

/* ------------------------------------------------------------------ 明细弹窗 */
async function openArchiveDetail(pid) {
  const modal = $('#archiveModal');
  state.archive.detailPid = pid;
  $('#archiveModalBody').innerHTML = '<div class="empty-state" style="padding:40px 0"><div class="spinner"></div><p>加载预测明细…</p></div>';
  $('#archiveModalTitle').textContent = '预测明细';
  $('#archiveModalSub').textContent = '';
  $('#archiveModalExport').disabled = true;
  $('#archiveModalDelete').disabled = true;
  modal.hidden = false;
  document.body.style.overflow = 'hidden';
  try {
    const d = await api(`/predictions/detail?id=${pid}`);
    state.archive.detail = d;
    renderArchiveDetail(d);
  } catch (e) {
    $('#archiveModalBody').innerHTML = `<div class="empty-state"><p>加载失败：${e.message}</p></div>`;
    toast(e.message, true);
  }
}

function renderArchiveDetail(d) {
  const r = d.result;
  const ev = d.evaluated && r && r.draw;
  const model = (state.modelMap && state.modelMap[d.model]) || { name: d.model_name };
  $('#archiveModalTitle').textContent = `第 ${d.target_issue} 期 · ${d.model_name} · ${d.tickets_count} 注`;
  $('#archiveModalSub').textContent = `预算 ${fmtMoney(d.budget, 0)}（${d.tickets_count} 注 × ¥${d.unit_cost}${d.appended ? '，追加投注' : '，基本投注'}）· ${d.source === 'auto' ? '全模型自动' : '手动方案'} · 留档于 ${String(d.created_at || '').replace('T', ' ').slice(0, 19)}`;

  const stats = ev ? [
    ['开奖号码', `${(r.draw.fronts || []).map(pad2).join(' ')} + ${(r.draw.backs || []).map(pad2).join(' ')}`],
    ['开奖日期', `${r.draw.date} 期号 ${r.draw.code}${r.draw.rules_era ? ' · 规则 ' + r.draw.rules_era + ' 时代' : ''}`],
    ['投入 / 注数', `${fmtMoney(r.cost, 0)} / ${d.tickets_count} 注`],
    ['奖金合计', fmtMoney(r.total_payout, 2)],
    ['盈亏', fmtSignedMoney(r.profit, 2)],
    ['回报率', fmtPct(r.roi, 1)],
    ['中奖注数', `${fmtInt(r.winning_tickets)} 注`],
    ['最高奖级', r.best_tier_name || '未中奖'],
  ] : [
    ['状态', '待开奖'],
    ['投入 / 注数', `${fmtMoney(d.budget, 0)} / ${d.tickets_count} 注`],
    ['预测首选', `${d.pick_fronts.map(pad2).join(' ')} + ${d.pick_backs.map(pad2).join(' ')}`],
    ['说明', `第 ${d.target_issue} 期开奖并入库后，系统会自动逐注结算并在「预测留档」显示成本、奖金、盈亏与回报率。`],
  ];
  const statsHtml = stats.map(([k, v]) => `<div class="arch-detail-stat"><span>${k}</span><b>${v}</b></div>`).join('');

  const rowsHtml = d.tickets.map((t) => {
    let cls = '', tierHtml = '<span style="color:var(--muted)">待开奖</span>';
    if (!t.pending) {
      cls = t.won ? (t.tier <= 3 ? 'win-high' : 'win-low') : 'lose';
      const hits = t.won ? `<div class="bt-delta">前中 ${t.front_hits} · 后中 ${t.back_hits}</div>` : '';
      tierHtml = t.won ? `<span class="tag ${t.tier <= 3 ? 'tag-red' : 'tag-gold'}">${t.tier_name}</span>${hits}` : `<span class="lose-text">未中奖</span>${hits}`;
    }
    return `<tr class="${cls}">
      <td class="num">${String(t.no).padStart(2, '0')}</td>
      <td><span class="balls">${t.fronts.map((x) => ball(x, 'red', 'xs')).join('')}${t.backs.map((x) => ball(x, 'blue', 'xs')).join('')}</span></td>
      <td class="num">${fmtMoney(t.cost, 0)}</td>
      <td>${tierHtml}</td>
      <td class="num"><b class="${t.won ? 'pos' : ''}">${t.pending ? '—' : fmtMoney(t.prize, 2)}</b></td>
    </tr>`;
  }).join('');

  $('#archiveModalBody').innerHTML = `
    <div class="arch-detail-stats">${statsHtml}</div>
    <div class="arch-detail-tickets">
      <div class="table-wrap">
        <table class="table table-compact">
          <thead><tr><th class="num">投注序号</th><th>投注号码<small>前区 5（红） + 后区 2（蓝）</small></th><th class="num">金额</th><th>奖级</th><th class="num">奖金</th></tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>`;
  $('#archiveModalExport').disabled = false;
  $('#archiveModalDelete').disabled = false;
}

function closeArchiveDetail() {
  $('#archiveModal').hidden = true;
  $('#archiveModalExport').disabled = true;
  $('#archiveModalDelete').disabled = true;
  document.body.style.overflow = '';
  if (!$('#archiveDeleteModal').hidden) closeDeleteConfirm();
}

/* ------------------------------------------------------------------ 删除确认 */
function openDeleteConfirm(it) {
  state.archive.pendingDelete = it;
  $('#archiveDeleteTitle').textContent = `删除第 ${it.target_issue} 期「${it.model_name}」留档记录？`;
  $('#archiveDeleteMsg').innerHTML = `将删除该条记录及其全部 <b>${it.tickets_count} 注</b>预测数据（预算 ${fmtMoney(it.budget, 0)}${it.appended ? '，追加' : ''}）${it.evaluated ? '，已结算的盈亏统计也会一并从累计中移除' : ''}。删除后无法恢复。`;
  $('#archiveDeleteModal').hidden = false;
}
function closeDeleteConfirm() {
  $('#archiveDeleteModal').hidden = true;
  state.archive.pendingDelete = null;
}
async function confirmDelete() {
  const it = state.archive.pendingDelete;
  if (!it) return;
  const btn = $('#archiveDeleteConfirm');
  btn.disabled = true;
  try {
    await api(`/predictions?id=${it.id}`, { method: 'DELETE' });
    closeDeleteConfirm();
    if (!$('#archiveModal').hidden) closeArchiveDetail();
    toast(`已删除第 ${it.target_issue} 期「${it.model_name}」留档记录`);
    await loadArchive();
    loadPredictions();
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
  }
}