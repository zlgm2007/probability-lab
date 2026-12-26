/* 规则与玩法页：奖级表、特别规定、规则原文、复式/胆拖计算器 */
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
    const r = await api('/api/rules');
    state.rules = r;
    renderRules(r);
  } catch (e) { toast(e.message, true); }
}

const RULE_CN_NUM = '一二三四五六七八九十';
function isChapter(p) { return /^第[一二三四五六七八九十]+章/.test(p); }
function isArticle(p) { return /^第[一二三四五六七八九十百]+条$/.test(p.replace(/\s/g, '')); }

function renderRules(r) {
  const ov = state.overview;
  const pub = r.published || '';
  $('#rulesMeta').innerHTML = `规则原文：<b>${r.title}</b>（${pub ? pub + ' 发布，' : ''}来源：中国福彩网，抓取日期 ${r.fetched_at || '2026-12-21'}）。` +
    (ov ? `最新奖池 ¥${(ov.latest.poolmoney / 1e8).toFixed(2)} 亿，${ov.special_active ? '处于特别规定期间' : '未达到 15 亿特别规定触发线，当前按标准规则'}。` : '');

  renderRulesPrize();
  renderRulesOriginal(r);
  ['fushiRed', 'fushiBlue', 'dantuoDan', 'dantuoTuo', 'dantuoBlue'].forEach((id) => {
    const el = document.getElementById(id);
    if (el && !el.dataset.bound) { el.addEventListener('input', () => { calcFushi(); calcDantuo(); }); el.dataset.bound = '1'; }
  });
  calcFushi();
  calcDantuo();
}

function renderRulesPrize() {
  const r = state.rules;
  if (!r) return;
  const special = state.rulesSpecial;
  const rows = special ? r.tier_table_special : r.tier_table_std;
  $('#rulesPrizeTable tbody').innerHTML = rows.map((t) => {
    const total = t.tier === 0;
    return `<tr class="${total ? 'total-row' : ''}">
      <td><b>${t.name}</b>${t.tier === 7 ? '<span class="tag tag-gold" style="margin-left:5px">特别规定</span>' : ''}</td>
      <td style="font-size:12px;color:${total ? 'var(--ink-2)' : 'var(--muted)'}">${t.condition}</td>
      <td class="num"><b>${fmtPct(t.prob, 2)}</b><div style="font-size:10.5px;color:var(--muted);font-weight:400">约 1 / ${t.one_in >= 100 ? fmtInt(Math.round(t.one_in)) : t.one_in.toFixed(1)}</div></td>
      <td style="font-size:12px">${t.prize_text}</td>
    </tr>`;
  }).join('');
  $('#prizeModeNote').innerHTML = special
    ? `特别规定：奖池 ≥ 15 亿元时开始执行，直至某期开奖后奖池低于 3 亿元停止。期间新增福运奖（3 红 + 0 蓝，¥5），任意奖概率由 6.71% 升至 <b>11.66%</b>；但福运奖奖金从当期奖金中列支，总返奖规模不变。当前最新奖池 ¥${(state.overview.latest.poolmoney / 1e8).toFixed(2)} 亿，尚未触发。`
    : `标准规则：每注 ¥2，任意奖概率 <b>6.71%</b>（约 1/14.9），头奖 1/17,721,088。双色球按当期销售额的 51%（奖金）、13%（发行费）、36%（公益金）计提；其中当期奖金 49%、调节基金 2%。<br>各奖级组合数：一等奖 1、二等奖 15、三等奖 162、四等奖 7,695、五等奖 137,475、六等奖 1,043,640（福运奖 877,500）；总组合数 C(33,6)×16 = 17,721,088。`;
  $$('#prizeModeToggle .seg-btn').forEach((b) => b.classList.toggle('active', (b.dataset.special === '1') === special));
}

function renderRulesOriginal(r) {
  const box = $('#rulesOriginal');
  if (!box) return;
  const parts = [`<p style="font-size:12px;color:var(--muted);margin-bottom:10px">来源：<a href="${r.source_url}" target="_blank" rel="noopener" style="color:var(--red);text-decoration:underline">${r.source_url}</a>（${r.published || '2026-01-29'} 发布）。以下为官网规则原文，仅做排版分段。</p>`];
  const ps = r.paragraphs || [];
  for (let i = 0; i < ps.length; i++) {
    const p = ps[i];
    if (!p) continue;
    if (isChapter(p)) {
      parts.push(`<h4>${p.replace(/\s+/g, ' ')}</h4>`);
    } else if (isArticle(p)) {
      parts.push(`<p class="article-no">${p}</p>`);
    } else {
      parts.push(`<p>${p}</p>`);
    }
  }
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
  const r = parseInt($('#fushiRed').value, 10);
  const b = parseInt($('#fushiBlue').value, 10);
  if (!Number.isFinite(r) || !Number.isFinite(b) || r < 6 || r > 20 || b < 1 || b > 16) {
    out.innerHTML = `<div class="cr-warn">请输入红球 6–20 个、蓝球 1–16 个。</div>`;
    return;
  }
  const redComb = comb(r, 6);
  const bets = redComb * b;
  const amount = bets * 2;
  const isFushi = r >= 7 || b >= 2;
  const tips = [];
  if (!isFushi) tips.push('红球 6 个 + 蓝球 1 个是单式投注（1 注），不是复式。');
  if (bets > 10000) tips.push(`超过单张 10,000 注 / ¥20,000 上限，需拆成多张票或减少号码。`);
  out.innerHTML = `
    <div class="cr-main">${fmtMoney(amount, 0)} <small>= ${fmtInt(bets)} 注 × ¥2</small></div>
    <div class="cr-line">红球组合 C(${r}, 6) = ${fmtInt(redComb)} 注 × 蓝球 ${b} 个 = <b>${fmtInt(bets)} 注</b>；覆盖全部 C(${r}, 6) 个红球 6 组合。若倍投 2 倍则为 ${fmtMoney(amount * 2, 0)}。</div>
    ${tips.length ? `<div class="cr-warn">${tips.join(' ')}</div>` : ''}`;
}

function calcDantuo() {
  const out = $('#dantuoResult');
  if (!out) return;
  const d = parseInt($('#dantuoDan').value, 10);
  const t = parseInt($('#dantuoTuo').value, 10);
  const b = parseInt($('#dantuoBlue').value, 10);
  if (!Number.isFinite(d) || !Number.isFinite(t) || !Number.isFinite(b) || d < 1 || d > 5 || b < 1 || b > 16 || t < 1 || t > 32) {
    out.innerHTML = `<div class="cr-warn">胆码 1–5 个、拖码 1–32 个、蓝球 1–16 个。</div>`;
    return;
  }
  if (d + t < 7) {
    out.innerHTML = `<div class="cr-warn">胆码 + 拖码至少 7 个（当前 ${d + t} 个），否则无法组成足够的 6 红组合。</div>`;
    return;
  }
  if (d + t > 33) {
    out.innerHTML = `<div class="cr-warn">胆码 + 拖码不能超过 33 个（当前 ${d + t} 个）。</div>`;
    return;
  }
  const c = comb(t, 6 - d);
  const bets = c * b;
  const amount = bets * 2;
  const tips = [];
  if (bets > 10000) tips.push('超过单张 10,000 注 / ¥20,000 上限，需拆票。');
  out.innerHTML = `
    <div class="cr-main">${fmtMoney(amount, 0)} <small>= ${fmtInt(bets)} 注 × ¥2</small></div>
    <div class="cr-line">${d} 个胆码每注必含，从 ${t} 个拖码中选 ${6 - d} 个：C(${t}, ${6 - d}) = ${fmtInt(c)} 注 × 蓝球 ${b} 个 = <b>${fmtInt(bets)} 注</b>。</div>
    ${tips.length ? `<div class="cr-warn">${tips.join(' ')}</div>` : ''}`;
}

