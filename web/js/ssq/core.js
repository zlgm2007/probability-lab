/* 概率实验室（福彩 · 双色球）— 前端核心：常量、全局状态、基础工具、API、图表管理、Tab 切换 */
/* 概率实验室（福彩 · 双色球）— 前端逻辑（原生 JS + 本地 ECharts） */
'use strict';

const API_BASE = location.protocol === 'file:' ? 'http://127.0.0.1:8765' : '';
const COLORS = {
  red: '#c8102e', blue: '#1f5fd1', gold: '#c48a2c', green: '#1c7a5c', ink: '#1d2026', muted: '#726d63',
  softRed: '#ead0d3', softBlue: '#cbd9f1', softGold: '#ead9b8', grid: '#eee6d8',
};
const FONT = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif';
const TOOLTIP = {
  backgroundColor: 'rgba(29,32,38,.95)', borderWidth: 0, padding: [9, 12],
  textStyle: { color: '#fff', fontSize: 12, fontFamily: FONT }, confine: true,
};

const state = {
  tab: 'overview',
  overview: null, models: [], backtest: null, rules: null, trends: null, trendWindow: 100,
  charts: {},
  planner: { model: 'ensemble', budget: 100, special: false, seed: undefined, plan: null, expanded: false, loading: false, loadedOnce: false, batch: null, batchLoading: false },
  curve: { model: 'ensemble', special: false, data: null, cache: {}, loading: false },
  rulesSpecial: false,
  freqKind: 'red',
  predictions: [],
  archive: { data: null, loading: false, detail: null, detailPid: null },
  bt: { mode: '1', data: {}, loading: false },
};
let planSeq = 0;
let toastTimer = null;

/* ------------------------------------------------------------------ 基础工具 */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const pad2 = (n) => String(n).padStart(2, '0');
const fmtInt = (n) => Number(n).toLocaleString('en-US');
const fmtMoney = (n, d = 2) =>
  '¥' + Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtSignedMoney = (v, d = 2) => {
  const s = v >= 0 ? '+' : '-';
  return `${s}¥${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}`;
};
function fmtPct(p, d = 2) {
  if (p === null || p === undefined || isNaN(p)) return '—';
  const v = p * 100;
  if (v === 0) return '0%';
  if (v >= 0.01) return v.toFixed(d) + '%';
  if (v >= 0.0001) return v.toFixed(d + 2) + '%';
  return v.toExponential(2) + '%';
}
const oneIn = (p) => (p > 0 ? `1 / ${fmtInt(Math.round(1 / p))}` : '—');
const shortIssue = (code) => String(code).slice(2, 4) + '-' + String(code).slice(4);
const ball = (n, type, size = '') => `<span class="ball ${type} ${size}">${pad2(n)}</span>`;
function trimNum(n, d = 2) {
  const s = Number(n).toFixed(d);
  return s.replace(/\.?0+$/, '');
}
function debounce(fn, ms) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}
function countUp(el, target, formatter, duration = 650) {
  const start = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - k, 3);
    el.textContent = formatter(target * eased);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function toast(msg, isError = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.toggle('error', !!isError);
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2800);
}

async function api(path, options = {}) {
  const opts = { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } };
  let res;
  try {
    res = await fetch(API_BASE + path, opts);
  } catch (e) {
    throw new Error('无法连接本地服务，请确认 python3 server.py 正在运行');
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (!res.ok) throw new Error((data && data.error) || `请求失败（${res.status}）`);
  return data;
}

/* ------------------------------------------------------------------ ECharts 管理 */
function getChart(id) {
  const el = document.getElementById(id);
  if (!el || !window.echarts) return null;
  if (state.charts[id]) {
    try { state.charts[id].dispose(); } catch (e) { /* ignore */ }
    delete state.charts[id];
  }
  const chart = echarts.init(el, null, { renderer: 'canvas' });
  state.charts[id] = chart;
  return chart;
}
function disposeChart(id) {
  if (state.charts[id]) {
    try { state.charts[id].dispose(); } catch (e) { /* ignore */ }
    delete state.charts[id];
  }
}
function resizeVisibleCharts() {
  Object.values(state.charts).forEach((c) => { try { c.resize(); } catch (e) { /* ignore */ } });
}

/* ------------------------------------------------------------------ 路由 / Tab */
const TAB_LOADERS = {
  overview: () => ensureOverview(),
  planner: () => ensurePlanner(false),
  curve: () => ensureCurve(),
  trends: () => ensureTrends(),
  backtest: () => ensureBacktest(),
  archive: () => ensureArchive(),
  rules: () => ensureRules(),
};

function switchTab(tab, opts = {}) {
  if (!TAB_LOADERS[tab]) tab = 'overview';
  state.tab = tab;
  $$('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
  $$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === `tab-${tab}`));
  if (history.replaceState) history.replaceState(null, '', `#${tab}`);
  if (!opts.keepScroll) window.scrollTo({ top: 0, behavior: 'auto' });
  try { TAB_LOADERS[tab](); } catch (e) { console.error(e); }
  setTimeout(resizeVisibleCharts, 80);
}

