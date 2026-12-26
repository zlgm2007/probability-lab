/* 验证：顶栏下方主导航 7 个板块在常见视口全部可见可点（双色球 + 大乐透） */
const { chromium } = require('playwright');
const path = require('path');
const BASE = process.env.BASE_URL || 'http://127.0.0.1:8765';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ headless: true });
  let fail = 0;
  for (const [pagePath, name] of [['/dlt.html', '大乐透'], ['/', '双色球']]) {
    for (const w of [1440, 1280, 1024, 768, 390]) {
      const ctx = await browser.newContext({ viewport: { width: w, height: 900 }, locale: 'zh-CN' });
      const page = await ctx.newPage();
      await page.goto(BASE + pagePath, { waitUntil: 'domcontentloaded' });
      await page.waitForSelector('#mainNav .nav-btn', { timeout: 10000 });
      const info = await page.evaluate(() => {
        const nav = document.querySelector('#mainNav');
        const navRect = nav.getBoundingClientRect();
        const topbar = document.querySelector('.topbar').getBoundingClientRect();
        const btns = [...nav.querySelectorAll('.nav-btn')].map((b) => {
          const r = b.getBoundingClientRect();
          return { tab: b.dataset.tab, text: b.textContent.trim(), left: r.left, right: r.right, top: r.top, visible: r.width > 0 && r.left >= -1 && r.right <= window.innerWidth + 1 };
        });
        return { navTop: navRect.top, navBottom: navRect.bottom, topbarBottom: topbar.bottom, innerH: window.innerHeight, btns, scrollW: nav.scrollWidth, clientW: nav.clientWidth };
      });
      const hidden = info.btns.filter((b) => !b.visible);
      const belowTopbar = info.navTop >= 60; // 第二行：在顶栏第一行（约 68px）之下
      const ok = info.btns.length === 7 && hidden.length === 0 && belowTopbar && info.navBottom <= info.innerH;
      if (!ok) fail++;
      console.log(`${ok ? '✅' : '❌'} ${name} @${w}px: 按钮 ${info.btns.length}/7 可见=${info.btns.length - hidden.length} navTop=${info.navTop.toFixed(0)} navBottom=${info.navBottom.toFixed(0)}${hidden.length ? ' 隐藏:' + hidden.map((b) => b.text).join(',') : ''}`);
      if (w === 1440) {
        // 点击最后两个板块验证内容可正常加载
        for (const [tab, sel] of [['archive', '#archiveTableBody'], ['rules', '#rulesPrizeTable tbody tr']]) {
          await page.click(`#mainNav [data-tab="${tab}"]`);
          await page.waitForSelector(sel, { timeout: 15000 }).catch(() => {});
          const active = await page.evaluate((t) => {
            const btn = document.querySelector(`#mainNav [data-tab="${t}"]`).classList.contains('active');
            const panel = document.querySelector(`#tab-${t}`).classList.contains('active');
            return btn && panel;
          }, tab);
          if (!active) fail++;
          console.log(`   ${active ? '✅' : '❌'} ${name} 点击「${tab === 'archive' ? '预测留档' : '规则玩法'}」→ 面板激活`);
        }
        await page.click('#mainNav [data-tab="overview"]');
        await sleep(600);
        await page.screenshot({ path: path.join(__dirname, '..', 'screenshots', `nav_${name === '大乐透' ? 'dlt' : 'ssq'}_1440.png`) });
      }
      await ctx.close();
    }
  }
  await browser.close();
  console.log(fail ? `失败 ${fail} 项` : '全部通过');
  process.exit(fail ? 1 : 0);
})();
