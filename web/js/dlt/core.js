/* 体彩 · 大乐透 · 概率实验室 — 前端核心：常量、全局状态、基础工具、API（/api/dlt/*）、图表管理、Tab 切换 */
'use strict';

const API_BASE = location.protocol === 'file:' ? 'http://127.0.0.1:8765' : '';
const api = async (path, options = {}) => apiRaw(`/api/dlt${path}`, options);
const COLORS = {
  red: '#c8102e', blue: '#1f5fd1', gold: '#c48a2c', green: '#1c7a5c', ink: '#1d2026', muted: '#726d63',
  softRed: '#ead0d3', softBlue: '#cbd9f1', softGold: '#ead9b8', grid: '#eee6d8',
};
const FONT = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif';
const TOOLTIP = {
  backgroundColor: 'rgba(29,32,38,.95)', borderWidth: 0, padding: [9, 12],
  textStyle: { color: '#fff', fontSize: 12, fontFamily: FONT }, confine: true,
};

/* 大乐透规则常量（前端展示用） */
const DLT = {
  FRONT_N: 35, BACK_N: 12, PICK_FRONT: 5, PICK_BACK: 2,
  TICKET_PRICE: 2, APPEND_PRICE: 3,
  TOTAL_COMBOS: 21425712, WINNING_WAYS: 1429197,
  BACK_PAIRS_TOTAL: 66,
  TIER_NAMES: { 1: '一等奖', 2: '二等奖', 3: '三等奖', 4: '四等奖', 5: '五等奖', 6: '六等奖', 7: '七等奖' },
};

const state = {
  tab: 'overview',
  overview: null, models: [], backtest: null, rules: null, trends: null, trendWindow: 100,
  charts: {},
  planner: { model: 'ensemble', budget: 100, appended: false, seed: undefined, plan: null, expanded: false, loading: false, loadedOnce: false, batch: null, batchLoading: false },
  curve: { model: 'ensemble', appended: false, data: null, cache: {}, loading: false },
  rulesMode: 'C_low',
  freqKind: 'front',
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
const shortIssue = (code) => String(code).slice(0, 2) + '-' + String(code).slice(2);
const ball = (n, type, size = '') => `<span class="ball ${type} ${size}">${pad2(n)}</span>`;
/* 一注：前区 5（红）+ 后区 2（蓝） */
const ticketBalls = (fronts, backs, size = 'xs') =>
  fronts.map((n) => ball(n, 'red', size)).join('') +
  '<span class="divider"></span>' +
  backs.map((n) => ball(n, 'blue', size)).join('');
function trimNum(n, d = 2) {
  const s = Number(n).toFixed(d);
  return s.replace(/\.?0+$/, '');
}
function debounce(fn, ms) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

function toast(msg, isError = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.toggle('error', !!isError);
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2800);
}

async function apiRaw(path, options = {}) {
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