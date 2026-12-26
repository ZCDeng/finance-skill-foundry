#!/usr/bin/env node
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');

const repo = path.resolve(__dirname, '..');
const appRoot = path.join(repo, 'app');
const appRequire = createRequire(path.join(appRoot, 'package.json'));
const reportDir = path.join(appRoot, 'build', 'contract-cash');
const outDir = process.env.C2C_SCREENSHOT_DIR || '/tmp';

async function main() {
  fs.mkdirSync(reportDir, { recursive: true });
  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(path.join(reportDir, 'fixture.html'), `<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Step 5 Contract-to-Cash</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="./fixture.tsx"></script>
  </body>
</html>
`);
  fs.copyFileSync(path.join(appRoot, 'tests/fixtures/contract-cash.tsx'), path.join(reportDir, 'fixture.tsx'));

  const [{ createServer }, reactModule, tailwindModule] = await Promise.all([
    import(appRequire.resolve('vite')),
    import(appRequire.resolve('@vitejs/plugin-react')),
    import(appRequire.resolve('@tailwindcss/vite')),
  ]);
  const pwPath = process.env.PLAYWRIGHT_MODULE || '/Users/zcdeng/.agents/skills/claude-design-card/node_modules/playwright-core';
  const { chromium } = require(pwPath);
  const server = await createServer({
    root: appRoot,
    configFile: false,
    plugins: [reactModule.default(), tailwindModule.default()],
    resolve: { alias: { '@': path.join(appRoot, 'src') } },
    server: { host: '127.0.0.1', port: 0, strictPort: false },
    logLevel: 'error',
  });
  await server.listen();
  const base = server.resolvedUrls.local[0];
  const executablePath = [
    process.env.CONTROL_STATES_BROWSER,
    chromium.executablePath().replace('chromium_headless_shell-', 'chromium-').replace('/chrome-headless-shell-mac-arm64/chrome-headless-shell', '/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing'),
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  ].find((candidate) => candidate && fs.existsSync(candidate));

  const browser = await chromium.launch(executablePath ? { executablePath } : {});
  try {
    for (const theme of ['light', 'dark']) {
      const page = await browser.newPage({ viewport: { width: 1280, height: 960 }, deviceScaleFactor: 2 });
      page.on('console', (m) => { if (m.type() === 'error') console.error(`[console:${theme}]`, m.text()); });
      page.on('response', (r) => { if (r.status() >= 400) console.error(`[http:${theme}]`, r.status(), r.url()); });
      page.on('pageerror', (e) => console.error(`[pageerror:${theme}]`, e.message));
      await page.emulateMedia({ colorScheme: theme });
      await page.goto(`${base}build/contract-cash/fixture.html`, { waitUntil: 'domcontentloaded', timeout: 20000 });
      await page.waitForTimeout(1500);
      if (!(await page.locator('section[aria-label="合同到收款"]').count())) {
        console.error('[text]', await page.evaluate(() => document.body.innerText));
      }
      await page.waitForSelector('section[aria-label="合同到收款"]', { timeout: 5000 });
      await page.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
      const openBtn = page.locator('button', { hasText: '修改设置' });
      if (await openBtn.count()) await openBtn.click();
      await page.locator('select[aria-label="账单与已收来源"]').selectOption('rollup');
      await page.waitForSelector('text=云海苑服务中心', { timeout: 10000 });
      await page.waitForTimeout(300);
      const dest = path.join(outDir, `step5-contract-cash-${theme}.png`);
      await page.screenshot({ path: dest, fullPage: true });
      console.log(`WROTE ${dest}`);
      await page.close();
    }
  } finally {
    await browser.close();
    await server.close();
  }
}

main().catch((err) => { console.error(err); process.exit(1); });
