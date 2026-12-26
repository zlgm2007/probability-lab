/* 预测留档页：筛选、汇总 KPI、全量表格、点击行查看明细弹窗与 CSV 导出 */
'use strict';

function archiveFilters() {
  const val = (sel) => { const el = $(sel); return el ? el.value : ''; };
  return {
    issue: val('#archiveIssue').trim(),
    model: val('#archiveModel'),
    evaluated: val('#archiveState'),
    source: val('#archiveSource'),
  };
}

function archiveQueryString(filters) {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => { if (v !== '') params.set(k, v); });
  const q = params.toString();
  return q ? `?${q}` : '';
}

function populateArchiveModels() {
  const sel = $('#archiveModel');
  if (!sel || sel.dataset.ready === '1' || !state.models.length) return;
  const current = sel.value;
  sel.innerHTML = '<option value="">全部模型</option>' + state.models
    .map((m) => `<option value="${m.key}">${m.name}（${m.family}）</option>`).join('');
  sel.value = current;
  sel.dataset.ready = '1';
}

async function ensureArchive() {
  try {
    if (!state.models.length) await loadModels();
  } catch (e) { toast(e.message, true); }
  populateArchiveModels();
  if (!state.archive.data) await loadArchive();
  else renderArchive();
}

async function loadArchive() {
  if (state.archive.loading) return;
  state.archive.loading = true;
  try {
    const res = await api('/api/predictions' + archiveQueryString(archiveFilters()));
    state.archive.data = res;
    renderArchive();
  } catch (e) {
    toast(e.message, true);
  } finally {
    state.archive.loading = false;
  }
}

function archiveHasFilter() {
  const f = archiveFilters();
  return !!(f.issue || f.model || f.evaluated || f.source);
}

function fmtArchiveTime(iso) {
  if (!iso) return '—';
  const s = String(iso);
  return s.length >= 16 ? `${s.slice(5, 10)} ${s.slice(11, 16)}` : s;
}

function renderArchiveKpis(sum) {
  const total = Number(sum.total || 0);
  const settled = Number(sum.settled || 0);
  const pending = Number(sum.pending || 0);
  const profit = Number(sum.profit || 0);
  const roi = Number(sum.roi || 0);
  const html = [
    kpiCard({
      tone: 'red', label: '留档记录',
      value: `${fmtInt(total)}<small> 条</small>`,
      sub: `已结算 ${fmtInt(settled)} · 待开奖 ${fmtInt(pending)}`,
    }),
    kpiCard({
      tone: 'gold', label: '已结算投入（成本）',
      value: fmtMoney(Number(sum.cost || 0), 2),
      sub: `${fmtInt(Number(sum.winning_records || 0))} 条记录中奖 · 合计 ${fmtInt(Number(sum.winning_tickets || 0))} 注`,
    }),
    kpiCard({
      tone: 'blue', label: '已结算奖金合计',
      value: fmtMoney(Number(sum.payout || 0), 2),
      sub: `已结算 ${fmtInt(settled)} 条记录 · 按当期真实开奖结算`,
    }),
    kpiCard({
      tone: profit >= 0 ? 'green' : 'red', label: '已结算累计盈亏',
      value: fmtSignedMoney(profit, 2),
      sub: `回报率 ${(roi * 100).toFixed(1)}%（奖金 − 成本）/ 成本`,
    }),
  ];
  $('#archiveKpis').innerHTML = html.join('');
}

function archiveRow(it) {
  const r = it.result;
  const pick = `<span class="balls balls-tight">${it.pick_reds.map((n) => ball(n, 'red', 'xs')).join('')}${ball(it.pick_blue, 'blue', 'xs')}</span>`;
  let stateHtml;
  if (it.evaluated && r) {
    stateHtml = r.winning_tickets > 0
      ? '<span class="tag tag-win">已中奖</span>'
      : '<span class="tag tag-mute">未中奖</span>';
  } else {
    stateHtml = '<span class="tag tag-gold">待开奖</span>';
  }
  const drawHtml = r
    ? `<span class="balls balls-tight">${r.draw.reds.map((n) => ball(n, 'red', 'xs')).join('')}${ball(r.draw.blue, 'blue', 'xs')}</span><div class="arch-sub">${r.draw.code} 期 · ${r.draw.date}</div>`
    : '<span class="arch-muted">—</span>';
  const profitCls = r ? (r.profit >= 0 ? 'arch-profit' : 'arch-loss') : 'arch-muted';
  return `<tr class="arch-row" data-pid="${it.id}" tabindex="0" role="button" aria-label="查看第 ${it.target_issue} 期 ${it.model_name} ${it.tickets_count} 注预测明细" title="点击查看该记录全部 ${it.tickets_count} 注预测数据">
    <td><b>${it.target_issue}</b></td>
    <td>${it.model_name}<div class="arch-sub">${it.model}</div></td>
    <td><span class="tag ${it.source === 'auto' ? 'tag-auto' : 'tag-manual'}">${it.source === 'auto' ? '全模型自动' : '手动方案'}</span></td>
    <td class="num">${fmtMoney(it.budget, 0)}<div class="arch-sub">${it.tickets_count} 注${it.special ? ' · 特别规定' : ''}</div></td>
    <td>${pick}</td>
    <td class="arch-time">${fmtArchiveTime(it.created_at)}</td>
    <td>${stateHtml}</td>
    <td>${drawHtml}</td>
    <td class="num">${r ? fmtInt(r.winning_tickets) : '—'}</td>
    <td>${r ? r.best_tier_name : '—'}</td>
    <td class="num">${r ? fmtMoney(r.total_payout, 0) : '—'}</td>
    <td class="num ${profitCls}">${r ? fmtSignedMoney(r.profit, 0) : '—'}</td>
    <td class="num ${profitCls}">${r ? `${(r.roi * 100).toFixed(1)}%` : '—'}</td>
    <td><span class="arch-open">查看 ${it.tickets_count} 注 →</span></td>
    <td class="arch-op"><button type="button" class="btn btn-text arch-del-btn" data-delete-pid="${it.id}" aria-label="删除第 ${it.target_issue} 期 ${it.model_name} 留档记录" title="删除这条留档记录（含 ${it.tickets_count} 注预测数据）">删除</button></td>
  </tr>`;
}

function renderArchive() {
  const data = state.archive.data || { items: [], summary: {} };
  const items = data.items || [];
  const sum = data.summary || {};
  renderArchiveKpis(sum);
  const body = $('#archiveTableBody');
  if (!items.length) {
    const hint = archiveHasFilter()
      ? '可清空筛选条件查看全部记录。'
      : '在「智能选号」页生成方案后点击「保存本期预测」，即会把该方案的完整投注单（10 / 50 / 100 注等）记录到这里。';
    body.innerHTML = `<tr><td colspan="15" class="archive-empty">当前没有留档记录。${hint}</td></tr>`;
  } else {
    body.innerHTML = items.map(archiveRow).join('');
  }
  $('#archiveTableTitle').textContent = `留档记录（${fmtInt(sum.total || 0)} 条）`;
  const filterParts = [];
  const f = archiveFilters();
  if (f.issue) filterParts.push(`目标期号 ${f.issue}`);
  if (f.model) filterParts.push(`模型 ${f.model}`);
  if (f.evaluated !== '') filterParts.push(f.evaluated === '1' ? '已结算' : '待开奖');
  if (f.source) filterParts.push(f.source === 'auto' ? '全模型自动' : '手动方案');
  $('#archiveTableSub').textContent = filterParts.length
    ? `当前筛选：${filterParts.join(' · ')}。点击任意一行可查看该记录的全部预测明细；导出 CSV 使用相同筛选。`
    : '一行 = 一条保存的预测记录（可含 10 / 50 / 100 注）；点击任意一行查看具体预测数据，点击「删除」可移除该条留档，点击「导出 CSV」导出当前筛选记录。';
  $('#archiveTableFoot').innerHTML =
    `共 <b>${fmtInt(sum.total || 0)}</b> 条 · 已结算 <b>${fmtInt(sum.settled || 0)}</b> · 待开奖 <b>${fmtInt(sum.pending || 0)}</b>` +
    ` · 数据表：MySQL <code>prediction_log</code> · 导出 CSV 包含投注明细、开奖号码与结算结果（UTF-8 BOM，可直接用 Excel 打开）。`;
}

function exportArchiveCsv() {
  const url = `${API_BASE}/api/predictions/export${archiveQueryString(archiveFilters())}`;
  const a = document.createElement('a');
  a.href = url;
  a.download = '';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  toast('正在导出当前筛选的预测记录 CSV…');
}

/* ------------------------------------------------------------------ 单条记录明细弹窗 */
function openArchiveDetail(pid) {
  if (!pid) return;
  state.archive.detailPid = String(pid);
  state.archive.detail = null;
  const modal = $('#archiveModal');
  modal.hidden = false;
  document.body.classList.add('modal-open');
  $('#archiveModalTitle').textContent = '预测明细加载中…';
  $('#archiveModalSub').textContent = `记录 #${pid}`;
  $('#archiveModalExport').disabled = true;
  $('#archiveModalDelete').disabled = true;
  $('#archiveModalBody').innerHTML =
    '<div class="arch-detail-empty"><div class="spinner"></div><p>正在读取该记录的全部投注单…</p></div>';
  const closeBtn = $('#archiveModalClose');
  if (closeBtn && !modal.dataset.prevFocus) modal.dataset.prevFocus = '';
  if (closeBtn) closeBtn.focus({ preventScroll: true });
  loadArchiveDetail(pid);
}

async function loadArchiveDetail(pid) {
  try {
    const d = await api('/api/predictions/detail?id=' + encodeURIComponent(pid));
    if (state.archive.detailPid !== String(pid)) return;
    state.archive.detail = d;
    renderArchiveDetail(d);
    $('#archiveModalExport').disabled = false;
    $('#archiveModalDelete').disabled = false;
  } catch (e) {
    if (state.archive.detailPid !== String(pid)) return;
    $('#archiveModalTitle').textContent = '预测明细读取失败';
    $('#archiveModalBody').innerHTML =
      `<div class="arch-detail-empty"><p style="color:var(--red)">${e.message}</p></div>`;
    toast(e.message, true);
  }
}

function closeArchiveDetail() {
  const modal = $('#archiveModal');
  if (!modal || modal.hidden) return;
  modal.hidden = true;
  if ($('#archiveDeleteModal').hidden) document.body.classList.remove('modal-open');
  state.archive.detailPid = null;
  state.archive.detail = null;
  $('#archiveModalExport').disabled = true;
  $('#archiveModalDelete').disabled = true;
}

function archTicketRow(t) {
  const stateHtml = t.pending
    ? '<span class="tag tag-gold">待开奖</span>'
    : (t.won ? '<span class="tag tag-win">中奖</span>' : '<span class="tag tag-mute">未中奖</span>');
  const balls = t.reds.map((n) => ball(n, 'red', 'xs')).join('') + `<span class="sep"></span>${ball(t.blue, 'blue', 'xs')}`;
  return `<tr class="${t.won ? 'arch-ticket-won' : ''}">
    <td class="num arch-ticket-no">${String(t.no).padStart(4, '0')}</td>
    <td><span class="balls balls-tight">${balls}</span></td>
    <td class="num">${fmtMoney(t.cost, 0)}</td>
    <td>${t.pending ? '—' : (t.tier_name || '未中奖')}</td>
    <td class="num">${t.pending ? '—' : fmtMoney(t.prize, 0)}</td>
    <td>${stateHtml}</td>
  </tr>`;
}

function renderArchiveDetail(d) {
  const r = d.evaluated ? d.result : null;
  const pick = `<span class="balls balls-tight">${d.pick_reds.map((n) => ball(n, 'red', 'xs')).join('')}${ball(d.pick_blue, 'blue', 'xs')}</span>`;
  const drawHtml = r && r.draw
    ? `<span class="balls balls-tight">${r.draw.reds.map((n) => ball(n, 'red', 'xs')).join('')}${ball(r.draw.blue, 'blue', 'xs')}</span><div class="arch-sub">${r.draw.code} 期 · ${r.draw.date}</div>`
    : '<span class="arch-muted">待开奖</span>';
  let settleHtml;
  if (r) {
    const profitCls = r.profit >= 0 ? 'arch-profit' : 'arch-loss';
    settleHtml = `中奖 <b>${fmtInt(d.won_tickets)}</b> / ${fmtInt(d.tickets_count)} 注 · 最高 <b>${r.best_tier_name}</b>
      <div class="arch-sub">成本 ${fmtMoney(r.cost, 0)} · 奖金 <b>${fmtMoney(r.total_payout, 0)}</b> ·
      <span class="${profitCls}">盈亏 ${fmtSignedMoney(r.profit, 0)}</span> · 回报率 <span class="${profitCls}">${(r.roi * 100).toFixed(1)}%</span></div>`;
  } else {
    settleHtml = `<span class="tag tag-gold">待开奖</span><div class="arch-sub">第 ${d.target_issue} 期开奖入库后自动逐注结算</div>`;
  }
  const statusTag = r
    ? (d.won_tickets > 0 ? '<span class="tag tag-win">已结算 · 中奖</span>' : '<span class="tag tag-mute">已结算 · 未中奖</span>')
    : '<span class="tag tag-gold">待开奖</span>';
  const ticketsHtml = d.tickets.map(archTicketRow).join('');
  $('#archiveModalTitle').textContent =
    `第 ${d.target_issue} 期 · ${d.model_name} · ${fmtMoney(d.budget, 0)}（${fmtInt(d.tickets_count)} 注）`;
  $('#archiveModalSub').innerHTML =
    `记录 #${d.id} · <span class="tag ${d.source === 'auto' ? 'tag-auto' : 'tag-manual'}">${d.source === 'auto' ? '全模型自动' : '手动方案'}</span>` +
    ` · ${fmtArchiveTime(d.created_at)} 留档${d.special ? ' · 特别规定' : ''} · ${d.model}`;
  $('#archiveModalBody').innerHTML = `
    <div class="arch-detail-grid">
      <div class="arch-detail-card">
        <span class="adc-label">预测选号（模型首选）</span>
        <div>${pick}</div>
        <div class="arch-sub">${statusTag}</div>
      </div>
      <div class="arch-detail-card">
        <span class="adc-label">开奖号码</span>
        <div>${drawHtml}</div>
      </div>
      <div class="arch-detail-card">
        <span class="adc-label">结算汇总 · ¥2 / 注</span>
        <div class="adc-settle">${settleHtml}</div>
      </div>
    </div>
    <div class="arch-detail-toolbar">
      <b>投注单明细（${fmtInt(d.tickets_count)} 注 · 合计 ${fmtMoney(d.budget, 0)}）</b>
      <span>逐注展示预测号码与结算结果；点击右上角「导出明细 CSV」可下载 ${fmtInt(d.tickets_count)} 行投注明细。</span>
    </div>
    <div class="arch-detail-tickets">
      <table class="table table-compact arch-ticket-table">
        <thead>
          <tr>
            <th class="num">序号</th>
            <th>红球 6 + 蓝球 1</th>
            <th class="num">金额</th>
            <th>奖级</th>
            <th class="num">奖金</th>
            <th>状态</th>
          </tr>
        </thead>
        <tbody>${ticketsHtml}</tbody>
      </table>
    </div>`;
}

function exportArchiveDetailCsv() {
  const pid = state.archive.detailPid;
  if (!pid) return;
  const a = document.createElement('a');
  a.href = `${API_BASE}/api/predictions/tickets.csv?id=${encodeURIComponent(pid)}`;
  a.download = '';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  toast(`正在导出记录 #${pid} 的投注明细 CSV…`);
}

/* ------------------------------------------------------------------ 删除留档 */
function archiveFindItem(pid) {
  const items = (state.archive.data && state.archive.data.items) || [];
  const found = items.find((it) => String(it.id) === String(pid));
  if (found) return found;
  const detail = state.archive.detail;
  return detail && String(detail.id) === String(pid) ? detail : null;
}

function openDeleteConfirm(pid) {
  if (!pid) return;
  state.archive.pendingDelete = String(pid);
  const item = archiveFindItem(pid);
  const modal = $('#archiveDeleteModal');
  modal.hidden = false;
  document.body.classList.add('modal-open');
  if (item) {
    $('#archiveDeleteTitle').textContent =
      `删除第 ${item.target_issue} 期 · ${item.model_name} · ${item.tickets_count} 注的留档记录？`;
    $('#archiveDeleteMsg').textContent =
      `记录 #${item.id}（预算 ${fmtMoney(item.budget, 0)}，${fmtArchiveTime(item.created_at)} 留档）删除后不可恢复，` +
      `对应的 ${item.tickets_count} 注预测数据与结算结果将一并移除。`;
  } else {
    $('#archiveDeleteTitle').textContent = '删除这条预测留档记录？';
    $('#archiveDeleteMsg').textContent = `记录 #${pid} 删除后不可恢复，其全部投注预测数据将一并移除。`;
  }
  const btn = $('#archiveDeleteConfirm');
  btn.disabled = false;
  btn.textContent = '确认删除';
  btn.focus({ preventScroll: true });
}

function closeDeleteConfirm() {
  const modal = $('#archiveDeleteModal');
  if (!modal || modal.hidden) return;
  modal.hidden = true;
  state.archive.pendingDelete = null;
  if ($('#archiveModal').hidden) document.body.classList.remove('modal-open');
}

async function confirmDeleteArchive() {
  const pid = state.archive.pendingDelete;
  if (!pid) return;
  const btn = $('#archiveDeleteConfirm');
  if (btn.disabled) return;
  btn.disabled = true;
  btn.textContent = '删除中…';
  try {
    await api(`/api/predictions?id=${encodeURIComponent(pid)}`, { method: 'DELETE' });
    closeDeleteConfirm();
    if (state.archive.detailPid === pid) closeArchiveDetail();
    state.archive.data = null;
    state.predictions = (state.predictions || []).filter((it) => String(it.id) !== String(pid));
    renderPredictions();
    await loadArchive();
    toast(`已删除留档记录 #${pid}`);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = '确认删除';
    toast(e.message, true);
  }
}
