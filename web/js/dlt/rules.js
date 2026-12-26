/* 大乐透 · 规则与玩法页：奖级表（现行低/高奖池、历史 B/A 时代）、规则要点、复式/胆拖计算器 */
'use strict';
/* ================================================================== 规则与玩法 */
function ensureRules() {
  if (!state.rules) {
    loadRules();
  } else if (state.tab === 'rules') {
    renderRulesPrize();
  }
}

async function loadRules() {
  try {
    const r = await api('/rules');
    state.rules = r;
    renderRules(r);
  } catch (e) { toast(e.message, true); }
}

function renderRules(r) {
  const ov = state.overview;
  const poolText = ov
    ? `最新奖池 <b>¥${(ov.latest.poolmoney / 1e8).toFixed(2)} 亿</b>，${ov.pool_high ? '已达到 ≥ 8 亿元高奖池档位（三~七等奖按高档次发放）' : '低于 8 亿元，当前三~七等奖按低档次发放'}。`
    : '';
  $('#rulesMeta').innerHTML = `规则要点整理自 <a href="${r.source_url}" target="_blank" rel="noopener" style="color:var(--blue);text-decoration:underline">中国体彩网 · 超级大乐透</a>（${r.updated}）；历史开奖数据来源 <a href="${r.history_url}" target="_blank" rel="noopener" style="color:var(--blue);text-decoration:underline">lottery.gov.cn/kj/kjlb.html?dlt</a>。${poolText}`;

  renderRulesPrize();
  renderRulesSections(r);

  ['fushiFront', 'fushiBack', 'dantuoFrontDan', 'dantuoFrontTuo', 'dantuoBackDan', 'dantuoBackTuo'].forEach((id) => {
    const el = document.getElementById(id);
    if (el && !el.dataset.bound) { el.addEventListener('input', () => { calcFushi(); calcDantuo(); }); el.dataset.bound = '1'; }
  });
  calcFushi();
  calcDantuo();
}

function renderRulesPrize() {
  const r = state.rules;
  if (!r) return;
  const mode = state.rulesMode || 'C_low';
  const tables = {
    C_low: r.tier_table_current, C_high: r.tier_table_high_pool, B: r.tier_table_b, A: r.tier_table_a,
  };
  const rows = tables[mode] || [];
  $('#rulesPrizeTable tbody').innerHTML = rows.map((t) => {
    const total = t.tier === 0;
    return `<tr class="${total ? 'total-row' : ''}">
      <td><b>${t.name}</b>${t.tier >= 1 && t.tier <= 2 && !total ? '<span class="tag tag-red" style="margin-left:5px">浮动</span>' : ''}</td>
      <td style="font-size:12px;color:${total ? 'var(--ink-2)' : 'var(--muted)'}">${t.condition}</td>
      <td class="num"><b>${fmtPct(t.prob, 2)}</b><div style="font-size:10.5px;color:var(--muted);font-weight:400">约 1 / ${t.one_in >= 100 ? fmtInt(Math.round(t.one_in)) : t.one_in.toFixed(1)}</div></td>
      <td style="font-size:12px">${t.prize_text}</td>
    </tr>`;
  }).join('');
  const notes = {
    C_low: `现行规则（2026-02 起，7 个奖级）· 奖池 &lt; 8 亿元：三 5,000 / 四 300 / 五 150 / 六 15 / 七 5 元；一、二等奖为浮动奖。任意奖概率 <b>6.67%</b>（1,429,197 / 21,425,712，约 1/15.0），头奖 1/21,425,712。单注 2 元；追加投注 3 元，仅一、二等奖奖金 ×1.8。`,
    C_high: `现行规则（2026-02 起，7 个奖级）· 奖池 ≥ 8 亿元：三 6,666 / 四 380 / 五 200 / 六 18 / 七 7 元；一、二等奖浮动奖规则不变。该档位由开奖当期奖池是否达到 8 亿元决定（如 26015 期起为高档次、26147 期回落低档次）。`,
    B: `历史规则（2019-02-20 ~ 2026-01-31，9 个奖级，共 1,031 期）：一 5+2、二 5+1 浮动；三 5+0 ¥10,000；四 4+2 ¥3,000；五 4+1 ¥300；六 3+2 ¥200；七 4+0 ¥100；八 3+1 / 2+2 ¥15；九 3+0 / 2+1 / 1+2 / 0+2 ¥5。回测评估区间（19019 起）前期采用此表结算。`,
    A: `历史规则（2007-05-30 ~ 2019-02-18，6 个奖级，共 1,800 期）：一~六等奖；早期固定奖金额与追加比例多次调整，此处为 2014–2019 年档位（三 6,000 / 四 3,000 / 五 600 / 六 100 元的代表值）。本项目回测仅用该时代数据做模型预热，不计入评估成绩。`,
  };
  $('#prizeModeNote').innerHTML = notes[mode] || '';
  $$('#prizeModeToggle .seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.mode === mode));
}

function renderRulesSections(r) {
  const box = $('#rulesSections');
  if (!box) return;
  const parts = [];
  if (r.intro && r.intro.length) {
    parts.push('<div class="rules-intro">' + r.intro.map((p) => `<p>${p}</p>`).join('') + '</div>');
  }
  (r.sections || []).forEach((sec) => {
    parts.push(`<h4>${sec.heading}</h4>`);
    parts.push('<ul class="rules-list">' + (sec.items || []).map((it) => `<li>${it}</li>`).join('') + '</ul>');
  });
  if (r.disclaimer) parts.push(`<p class="rules-disclaimer">${r.disclaimer}</p>`);
  box.innerHTML = parts.join('');
}

function comb(n, k) {
  if (k < 0 || k > n) return 0;
  k = Math.min(k, n - k);
  let r = 1;
  for (let i = 1; i <= k; i++) r = (r * (n - k + i)) / i;
  return Math.round(r);
}

function calcFushi() {
  const out = $('#fushiResult');
  if (!out) return;
  const f = parseInt($('#fushiFront').value, 10);
  const b = parseInt($('#fushiBack').value, 10);
  if (!Number.isFinite(f) || !Number.isFinite(b) || f < 5 || f > 18 || b < 2 || b > 12) {
    out.innerHTML = `<div class="cr-warn">请输入前区 5–18 个、后区 2–12 个号码。</div>`;
    return;
  }
  const fComb = comb(f, 5);
  const bComb = comb(b, 2);
  const bets = fComb * bComb;
  const amount = bets * 2;
  const isFushi = f >= 6 || b >= 3;
  const tips = [];
  if (!isFushi) tips.push('前区 5 个 + 后区 2 个是单式投注（1 注），不是复式。');
  if (bets > 10000) tips.push('超过单张 10,000 注 / ¥20,000 上限，需拆成多张票或减少号码。');
  out.innerHTML = `
    <div class="cr-main">${fmtMoney(amount, 0)} <small>= ${fmtInt(bets)} 注 × ¥2（追加 ¥${fmtInt(bets * 3)}）</small></div>
    <div class="cr-line">前区组合 C(${f}, 5) = ${fmtInt(fComb)} × 后区组合 C(${b}, 2) = ${fmtInt(bComb)} → <b>${fmtInt(bets)} 注</b>；覆盖所选号码的全部前区 5 组合 × 后区 2 组合。</div>
    ${tips.length ? `<div class="cr-warn">${tips.join(' ')}</div>` : ''}`;
}

function calcDantuo() {
  const out = $('#dantuoResult');
  if (!out) return;
  const fd = parseInt($('#dantuoFrontDan').value, 10);
  const ft = parseInt($('#dantuoFrontTuo').value, 10);
  const bd = parseInt($('#dantuoBackDan').value, 10) || 0;
  const bt = parseInt($('#dantuoBackTuo').value, 10);
  if (!Number.isFinite(fd) || !Number.isFinite(ft) || !Number.isFinite(bd) || !Number.isFinite(bt)
    || fd < 1 || fd > 4 || ft < 1 || ft > 34 || bd < 0 || bd > 1 || bt < 1 || bt > 12) {
    out.innerHTML = `<div class="cr-warn">前区胆 1–4 个、前区拖 1–34 个、后区胆 0–1 个、后区拖 1–12 个。</div>`;
    return;
  }
  if (fd + ft < 6 || fd + ft > 35) {
    out.innerHTML = `<div class="cr-warn">前区胆 + 拖需在 6–35 个之间（当前 ${fd + ft} 个）。</div>`;
    return;
  }
  if (bd + bt < 3 || bd + bt > 12) {
    out.innerHTML = `<div class="cr-warn">后区胆 + 拖需在 3–12 个之间（当前 ${bd + bt} 个）。</div>`;
    return;
  }
  const fc = comb(ft, 5 - fd);
  const bc = comb(bt, 2 - bd);
  const bets = fc * bc;
  const amount = bets * 2;
  const tips = [];
  if (bets > 10000) tips.push('超过单张 10,000 注 / ¥20,000 上限，需拆票。');
  out.innerHTML = `
    <div class="cr-main">${fmtMoney(amount, 0)} <small>= ${fmtInt(bets)} 注 × ¥2（追加 ¥${fmtInt(bets * 3)}）</small></div>
    <div class="cr-line">前区：${fd} 个胆码每注必含，从 ${ft} 个拖码中选 ${5 - fd} 个 → C(${ft}, ${5 - fd}) = ${fmtInt(fc)} 注；后区：${bd} 个胆码，从 ${bt} 个拖码中选 ${2 - bd} 个 → C(${bt}, ${2 - bd}) = ${fmtInt(bc)} 注；合计 <b>${fmtInt(bets)} 注</b>。</div>
    ${tips.length ? `<div class="cr-warn">${tips.join(' ')}</div>` : ''}`;
}