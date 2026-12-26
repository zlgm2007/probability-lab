/* 为 docs/user-guide.md 生成项目截图（输出到 docs/assets/screenshots/）
 * 运行：NODE_PATH=~/.npm/_npx/e41f203b7505f1fb/node_modules node scripts/capture_screenshots.cjs
 */
const { chromium } = require('playwright');
const path = require('path');
const BASE = process.env.BASE_URL || 'http://127.0.0.1:8765';
const OUT = path.join(__dirname, '..', 'docs', 'assets', 'screenshots');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, locale: 'zh-CN' });
  const shot = async (page, name) => { await sleep(700); await page.screenshot({ path: path.join(OUT, name + '.png') }); console.log('saved', name); };

  // ---------------- 双色球
  let page = await ctx.newPage();
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#heroLatestBalls .ball', { timeout: 20000 });
  await sleep(1500);
  await shot(page, 'ssq_overview');
  await page.click('#mainNav [data-tab="planner"]');
  await page.waitForSelector('#planResult .plan-top', { timeout: 40000 });
  await sleep(1200);
  await shot(page, 'ssq_planner');
  await page.close();

  // ---------------- 大乐透
  page = await ctx.newPage();
  await page.goto(`${BASE}/dlt.html`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#heroLatestBalls .ball', { timeout: 20000 });
  await sleep(1500);
  await shot(page, 'dlt_overview');

  await page.click('#mainNav [data-tab="planner"]');
  await page.waitForSelector('#planResult .plan-top', { timeout: 40000 });
  await sleep(1500);
  await shot(page, 'dlt_planner');
  await page.locator('.plan-top').scrollIntoViewIfNeeded();
  await sleep(600);
  await shot(page, 'dlt_plan');
  await page.locator('.tickets-card').scrollIntoViewIfNeeded();
  await sleep(600);
  await shot(page, 'dlt_tickets');

  await page.click('#mainNav [data-tab="curve"]');
  await page.waitForSelector('#curveTable tbody tr', { timeout: 40000 });
  await sleep(1200);
  await shot(page, 'dlt_curve');

  await page.click('#mainNav [data-tab="trends"]');
  await page.waitForSelector('#omissionMapRed .om-cell', { timeout: 20000 });
  await sleep(1500);
  await shot(page, 'dlt_trends');
  await page.locator('#chartTrendOddBig').scrollIntoViewIfNeeded();
  await sleep(600);
  await shot(page, 'dlt_trends_2');

  await page.click('#mainNav [data-tab="backtest"]');
  await page.waitForSelector('#btSummary .bt-hero', { timeout: 40000 });
  await sleep(1800);
  await shot(page, 'dlt_backtest');
  await page.locator('#btTable').scrollIntoViewIfNeeded();
  await sleep(600);
  await shot(page, 'dlt_backtest_table');

  await page.click('#mainNav [data-tab="archive"]');
  await page.waitForSelector('#archiveTableBody tr[data-pid]', { timeout: 20000 });
  await sleep(1200);
  // 滚到留档列表，让截图同时包含统计卡与留档记录
  await page.evaluate(() => {
    const el = document.querySelector('#archiveTableBody');
    window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 330);
  });
  await sleep(600);
  await shot(page, 'dlt_archive');

  await page.click('#mainNav [data-tab="rules"]');
  await page.waitForSelector('#rulesPrizeTable tbody tr', { timeout: 20000 });
  await sleep(1000);
  await shot(page, 'dlt_rules');
  await page.close();

  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
