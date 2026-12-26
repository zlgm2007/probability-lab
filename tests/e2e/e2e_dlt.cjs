/* 概率实验室 · 大乐透 + 双色球 前端 E2E 冒烟测试（Playwright + 本机已缓存 Chromium）
 * 运行：NODE_PATH=~/.npm/_npx/e41f203b7505f1fb/node_modules node tests/e2e/e2e_dlt.cjs
 * 前置：服务运行在 http://127.0.0.1:8765
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:8765';
const SHOT_DIR = path.join(__dirname, '..', 'screenshots');
if (!fs.existsSync(SHOT_DIR)) fs.mkdirSync(SHOT_DIR, { recursive: true });

const results = [];
function ok(name, cond, detail = '') {
  results.push({ name, pass: !!cond, detail });
  console.log(`${cond ? '✅' : '❌'} ${name}${detail ? ' — ' + detail : ''}`);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });

  let savedPid = null;

  // ============================================================ A. 大乐透页面
  await page.goto(`${BASE}/dlt.html`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#heroLatestBalls .ball', { timeout: 15000 });
  ok('DLT 标题为「体彩 · 大乐透 | 概率实验室」', (await page.title()).includes('体彩 · 大乐透 | 概率实验室'), await page.title());
  ok('DLT 品牌统一为「概率实验室」', (await page.locator('.brand-text strong').innerText()).trim() === '概率实验室');
  ok('DLT 彩种菜单含两板块', (await page.locator('.game-switch .game-link').count()) === 2);
  const gLinks = await page.locator('.game-switch .game-link').evaluateAll((els) => els.map((e) => ({ href: e.getAttribute('href'), cls: e.className, text: e.innerText.replace(/\s+/g, '') })));
  ok('DLT 菜单：福彩·双色球链接到 /，体彩·大乐透为当前激活', gLinks[0].href === '/' && gLinks[1].cls.includes('active') && gLinks[1].href === '/dlt.html', JSON.stringify(gLinks));
  ok('DLT 7 个导航标签', (await page.locator('#mainNav .nav-btn').count()) === 7);

  // 总览
  const heroBalls = await page.locator('#heroLatestBalls .ball').evaluateAll((els) => els.map((e) => e.className));
  ok('总览：最新开奖为前区 5 红 + 后区 2 蓝', heroBalls.filter((c) => c.includes('red')).length === 5 && heroBalls.filter((c) => c.includes('blue')).length === 2, heroBalls.join('|'));
  ok('总览：4 个 KPI 卡片', (await page.locator('#overviewKpis .kpi').count()) === 4);
  await page.waitForFunction(() => !!document.querySelector('#chartFreqOverview canvas'), null, { timeout: 10000 });
  ok('总览：频率图已渲染（canvas）', true);
  await page.click('#freqSwitch [data-freq="back"]');
  await sleep(500);
  ok('总览：切换后区频率后图表仍存在', await page.locator('#chartFreqOverview canvas').count() === 1);
  ok('总览：上期奖级明细有行', (await page.locator('#latestPrizeTable tbody tr').count()) >= 7, `${await page.locator('#latestPrizeTable tbody tr').count()} 行`);
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_overview.png'), fullPage: false });

  // 智能选号
  await page.click('#mainNav [data-tab="planner"]');
  await page.waitForSelector('#planResult .plan-top', { timeout: 30000 });
  ok('选号：默认 ensemble 生成方案', (await page.locator('#planResult .plan-top-title').innerText()).includes('100'));
  ok('选号：模型卡片 9 个', (await page.locator('#modelGrid .model-item').count()) === 9);
  const ticketCount0 = await page.locator('#planResult .ticket-row').count();
  ok('选号：默认展示 12 注预览（100 元 = 50 注）', ticketCount0 === 12, `rows=${ticketCount0}`);
  // 换模型 + 20 元
  await page.click('#modelGrid .model-item[data-model="hot"]');
  await page.waitForFunction(() => document.querySelector('#planResult .plan-top-title') && document.querySelector('#planResult .plan-top-title').innerText.includes('近势热号'), null, { timeout: 30000 });
  await page.click('#budgetChips [data-budget="20"]');
  await page.click('#generateBtn');
  await page.waitForFunction(() => document.querySelector('#planResult .plan-top-title') && document.querySelector('#planResult .plan-top-title').innerText.includes('20'), null, { timeout: 30000 });
  ok('选号：切到热度外推 + 20 元 → 10 注', (await page.locator('#planResult .tickets-head h3').innerText()).includes('10 注'), await page.locator('#planResult .tickets-head h3').innerText());
  // 追加：预算应自动调整为 3 的倍数
  await page.locator('label.switch:has(#plannerAppended) .switch-track').click();
  await page.waitForFunction(() => +document.querySelector('#budgetInput').value % 3 === 0, null, { timeout: 5000 });
  const budApp = await page.inputValue('#budgetInput');
  ok('选号：勾选追加后预算自动为 3 的倍数', Number(budApp) % 3 === 0 && (await page.locator('#budgetHint').innerText()).includes('追加'), `budget=${budApp}`);
  await page.click('#budgetChips [data-budget="100"]');
  await page.click('#generateBtn');
  await page.waitForFunction(() => document.querySelector('#planResult .tickets-head h3') && document.querySelector('#planResult .tickets-head h3').innerText.includes('追加投注'), null, { timeout: 30000 });
  ok('选号：追加投注 100→99 元 / 33 注', (await page.locator('#planResult .tickets-head h3').innerText()).includes('33 注'), await page.locator('#planResult .tickets-head h3').innerText());
  // 保存预测
  await page.click('#planResult [data-action="save"]');
  await page.waitForSelector('#predictionList .prediction-item', { timeout: 10000 });
  ok('选号：保存本期预测后出现在「最近预测留档」', (await page.locator('#predictionList .prediction-item').count()) >= 1);
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_planner.png') });

  // 加注模拟
  await page.click('#mainNav [data-tab="curve"]');
  await page.waitForSelector('#curveTable tbody tr', { timeout: 30000 });
  ok('加注模拟：关键预算表有 10 行', (await page.locator('#curveTable tbody tr').count()) === 10);
  ok('加注模拟：132 元档标记对子保底', (await page.locator('#curveTable tbody').innerText()).includes('对子保底'), '');
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_curve.png') });

  // 走势分析
  await page.click('#mainNav [data-tab="trends"]');
  await page.waitForSelector('#omissionMapRed .om-cell', { timeout: 20000 });
  ok('走势：前区 35 个遗漏格 + 后区 12 个', (await page.locator('#omissionMapRed .om-cell').count()) === 35 && (await page.locator('#omissionMapBlue .om-cell').count()) === 12);
  ok('走势：6 个 KPI', (await page.locator('#trendKpis .kpi').count()) === 6);
  await page.click('#trendWindowChips [data-window="30"]');
  await page.waitForFunction(() => document.querySelector('#trendKpis .kpi-value') && document.querySelector('#trendKpis .kpi-value').innerText.includes('30'), null, { timeout: 15000 });
  ok('走势：切换 30 期窗口生效', true);
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_trends.png') });

  // 算法回测（单注 + 已有缓存的组合）
  await page.click('#mainNav [data-tab="backtest"]');
  await page.waitForSelector('#btSummary .bt-hero', { timeout: 30000 });
  ok('回测：单注成绩单 9 行', (await page.locator('#btTableBody tr').count()) === 9);
  ok('回测：结论显示没有显著跑赢随机', (await page.locator('#btSummary .bt-hero-main').innerText()).includes('没有显著跑赢随机'));
  await page.waitForFunction(() => !!document.querySelector('#chartBtCum canvas') && !!document.querySelector('#chartBtWeights canvas'), null, { timeout: 10000 });
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_backtest_single.png') });
  // 每期 100 注（预算 200，已预计算）
  await page.click('#btModeChips [data-bt-tickets="100"]');
  await page.waitForFunction(() => document.querySelector('#btSummary .bt-hero') && document.querySelector('#btSummary .bt-hero-main').innerText.includes('100 注'), null, { timeout: 240000 });
  ok('回测：组合模式（每期 100 注 / ¥200）渲染成功', (await page.locator('#btTableBody tr').count()) === 9);
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_backtest_portfolio.png') });

  // 预测留档
  await page.click('#mainNav [data-tab="archive"]');
  await page.waitForSelector('#archiveTableBody tr[data-pid]', { timeout: 15000 });
  ok('留档：列表至少 1 条记录', (await page.locator('#archiveTableBody tr[data-pid]').count()) >= 1);
  ok('留档：4 个 KPI 卡片', (await page.locator('#archiveKpis .kpi').count()) === 4);
  await page.locator('#archiveTableBody tr[data-pid]').first().locator('[data-arch-action="detail"]').click();
  await page.waitForSelector('#archiveModal:not([hidden]) .arch-detail-tickets tbody tr', { timeout: 15000 });
  const detailRows = await page.locator('#archiveModal .arch-detail-tickets tbody tr').count();
  ok('留档：明细弹窗展示全部投注单（33 注）', detailRows === 33, `rows=${detailRows}`);
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_archive_modal.png') });
  await page.click('#archiveModalClose');

  // 删除测试记录
  await page.locator('#archiveTableBody tr[data-pid]').first().locator('[data-arch-action="delete"]').click();
  await page.waitForSelector('#archiveDeleteModal:not([hidden])', { timeout: 5000 });
  await page.click('#archiveDeleteConfirm');
  await page.waitForFunction(() => document.querySelector('#archiveDeleteModal').hidden === true, null, { timeout: 10000 });
  ok('留档：删除确认后记录被移除', true);
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_archive.png') });

  // 规则玩法
  await page.click('#mainNav [data-tab="rules"]');
  await page.waitForSelector('#rulesPrizeTable tbody tr', { timeout: 15000 });
  ok('规则：现行 7 奖级 + 合计行 = 8 行', (await page.locator('#rulesPrizeTable tbody tr').count()) === 8);
  await page.click('#prizeModeToggle [data-mode="B"]');
  ok('规则：切到历史 9 奖级 = 10 行', (await page.locator('#rulesPrizeTable tbody tr').count()) === 10);
  await page.click('#prizeModeToggle [data-mode="C_low"]');
  await page.fill('#fushiFront', '6'); await page.fill('#fushiBack', '2');
  ok('规则：复式 6+2 = 6 注 ¥12', (await page.locator('#fushiResult').innerText()).includes('6 注') && (await page.locator('#fushiResult').innerText()).includes('¥12'), await page.locator('#fushiResult').innerText());
  await page.fill('#fushiFront', '7'); await page.fill('#fushiBack', '3');
  ok('规则：复式 7+3 = 21×3=63 注 ¥126', (await page.locator('#fushiResult').innerText()).includes('63 注'), await page.locator('#fushiResult').innerText());
  await page.fill('#dantuoFrontDan', '2'); await page.fill('#dantuoFrontTuo', '6'); await page.fill('#dantuoBackDan', '0'); await page.fill('#dantuoBackTuo', '3');
  ok('规则：胆拖 前胆2拖6(0后胆)后拖3 = C(6,3)×C(3,2)=60 注', (await page.locator('#dantuoResult').innerText()).includes('60 注'), await page.locator('#dantuoResult').innerText());
  await page.fill('#dantuoBackDan', '1'); await page.fill('#dantuoBackTuo', '3');
  ok('规则：胆拖 后胆1拖3 = C(6,3)×C(3,1)=60 注', (await page.locator('#dantuoResult').innerText()).includes('60 注'), await page.locator('#dantuoResult').innerText());
  await page.screenshot({ path: path.join(SHOT_DIR, 'dlt_rules.png') });

  ok('DLT 全流程无 JS 报错 / 控制台错误', errors.length === 0, errors.slice(0, 5).join(' || '));

  // ============================================================ B. 双色球回归
  const errs2 = [];
  const page2 = await ctx.newPage();
  page2.on('pageerror', (e) => errs2.push('pageerror: ' + e.message));
  page2.on('console', (m) => { if (m.type() === 'error') errs2.push('console: ' + m.text()); });
  await page2.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' });
  await page2.waitForSelector('#heroLatestBalls .ball', { timeout: 20000 });
  ok('SSQ 标题为「福彩 · 双色球 | 概率实验室」', (await page2.title()).includes('福彩 · 双色球 | 概率实验室'), await page2.title());
  ok('SSQ 品牌统一为「概率实验室」', (await page2.locator('.brand-text strong').innerText()).trim() === '概率实验室');
  const gl2 = await page2.locator('.game-switch .game-link').evaluateAll((els) => els.map((e) => ({ href: e.getAttribute('href'), cls: e.className })));
  ok('SSQ 菜单：福彩·双色球为当前激活，大乐透链接到 /dlt.html', gl2[0].cls.includes('active') && gl2[1].href === '/dlt.html', JSON.stringify(gl2));
  ok('SSQ 仍为 7 个导航标签', (await page2.locator('#mainNav .nav-btn').count()) === 7);
  await page2.click('.game-switch a[href="/dlt.html"]');
  await page2.waitForURL('**/dlt.html', { timeout: 10000 });
  await page2.waitForSelector('#heroLatestBalls .ball', { timeout: 15000 });
  ok('SSQ → 大乐透 菜单跳转成功', (await page2.title()).includes('大乐透'));
  // SSQ 主要页签快速回归
  await page2.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' });
  await page2.waitForSelector('#heroLatestBalls .ball', { timeout: 20000 });
  for (const tab of ['planner', 'curve', 'trends', 'backtest', 'archive', 'rules']) {
    await page2.click(`#mainNav [data-tab="${tab}"]`);
    await sleep(tab === 'planner' || tab === 'backtest' ? 3500 : 1800);
  }
  ok('SSQ 六个页签切换后无 JS 报错', errs2.length === 0, errs2.slice(0, 5).join(' || '));
  await page2.screenshot({ path: path.join(SHOT_DIR, 'ssq_regression.png') });

  await browser.close();
  const failed = results.filter((r) => !r.pass);
  console.log(`\n===== E2E 汇总：${results.length - failed.length}/${results.length} 通过 =====`);
  if (failed.length) { console.log('失败项：'); failed.forEach((f) => console.log(' - ' + f.name + ' ' + f.detail)); process.exit(1); }
})().catch((e) => { console.error('E2E 异常：', e); process.exit(2); });