// Shared by verify_desktop_sessions, verify_desktop_workbench and verify_native_workspace.
// PLAYWRIGHT_MODULE points at an existing Playwright install. QA_APP selects a
// packaged executable, QA_FOUNDRY selects the CLI for an unpackaged desktop.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { _electron } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const { startModel, modelId } = require('./desktop_qa_model.cjs');

const root = path.resolve(__dirname, '../app');
const button = (scope, name) => scope.getByRole('button', { name, exact: true });
const chat = page => page.getByRole('region', { name: '任务对话' });
const composer = page => chat(page).getByRole('textbox', { name: '消息', exact: true });
const focus = (page, name) => button(page.getByRole('group', { name: '工作区布局' }), name).click();

async function workspace(page) {
  const tab = button(page.getByRole('navigation', { name: '主导航' }), '工作区');
  await tab.waitFor();
  if (await tab.getAttribute('aria-current') !== 'page') await tab.click();
  await page.locator('.workspace-header').waitFor();
}

async function openTask(page, title) {
  await workspace(page);
  const expand = button(page, '展开任务列表');
  if (await expand.isVisible()) await expand.click();
  await page.locator('.workspace-task').filter({ hasText: title }).click();
  await page.locator('.workspace-header h1').getByText(title, { exact: true }).waitFor();
}

async function nativePane(app, page) {
  const count = await app.evaluate(({ BrowserWindow }) => {
    const [window] = BrowserWindow.getAllWindows();
    return window.contentView.children.length;
  });
  assert.equal(count, 0, 'Unexpected native child view over the workspace');
  // Command palettes can make the background inert. Inspect the actual
  // rendered region even when it is temporarily outside the accessibility tree.
  const pane = page.locator('section[aria-label="任务对话"]');
  await pane.waitFor();
  assert.ok(await pane.evaluate(node => {
    const box = node.getBoundingClientRect();
    return node.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })
      && box.right > 0 && box.bottom > 0 && box.x < innerWidth && box.y < innerHeight;
  }), 'Conversation hidden or outside the viewport');
}

async function appearance(page, scheme, accent) {
  const expand = button(page, '展开导航栏');
  if (await expand.isVisible()) await expand.click();
  const radio = page.getByRole('radio', { name: scheme === 'dark' ? '深色' : '浅色', exact: true });
  await radio.click();
  await page.waitForFunction(dark => document.documentElement.classList.contains('dark') === dark
    && matchMedia('(prefers-color-scheme: dark)').matches === dark
    && !document.documentElement.classList.contains('theme-transitioning'), scheme === 'dark');
  assert.equal(await radio.getAttribute('aria-checked'), 'true');
  await page.keyboard.press('Meta+k');
  const palette = page.getByRole('dialog', { name: '快速命令与跳转' });
  await palette.getByText(accent === 'blue' ? '切换强调色：BoardUI 蓝' : '切换强调色：FA 琥珀金', { exact: true }).click();
  await palette.waitFor({ state: 'hidden' });
  await page.waitForFunction(expected => (document.documentElement.dataset.accentName || 'blue') === expected, accent);
}

async function configure(page, model) {
  const settings = button(chat(page), '模型设置');
  await (await settings.isVisible() ? settings : button(page, '设置')).click();
  const panel = page.getByRole('region', { name: '模型与推理服务' });
  await button(panel, '添加服务').click();
  const field = name => panel.getByLabel(name, { exact: true });
  await field('协议').selectOption('openai_compatible');
  await field('服务名称').fill('本地验收');
  await field('服务地址').fill(model.url);
  for (const label of ['免密钥连接', '支持推理']) {
    const toggle = field(label);
    if (await toggle.getAttribute('aria-checked') !== 'true') await toggle.click();
    assert.equal(await toggle.getAttribute('aria-checked'), 'true');
  }
  assert.equal(await field('API 密钥').count(), 0);
  await button(panel, '拉取模型列表').click();
  await panel.locator('datalist option[value="' + modelId + '"]').waitFor({ state: 'attached' });
  const before = { ...model.stats };
  assert.ok(before.listings > 0, 'Model discovery did not reach the local endpoint');
  await field('模型 ID').fill(modelId);
  await field('上下文窗口').fill('131072');
  await button(panel, '检测连接与席位能力').click();
  await panel.getByText(/连接成功.*完整分析/).waitFor();
  assert.ok(model.stats.listings > before.listings && model.stats.slots > 0, 'Missing endpoint preflight');
  await button(panel, '保存并设为默认').click();
  await panel.getByText('已保存并设为默认模型。', { exact: true }).waitFor();
}

async function policy(app, page, packed) {
  // Observe the policy the main process actually applied to the renderer document.
  await app.evaluate(({ session }) => {
    session.defaultSession.webRequest.onResponseStarted(details => {
      if (details.resourceType !== 'mainFrame') return;
      const headers = details.responseHeaders ?? {};
      globalThis.qaPolicy = Object.entries(headers).find(([key]) => key.toLowerCase() === 'content-security-policy')?.[1];
    });
  });
  await page.reload({ waitUntil: 'domcontentloaded' });
  const headers = await app.evaluate(({ session }) => {
    session.defaultSession.webRequest.onResponseStarted(null);
    return globalThis.qaPolicy;
  });
  assert.ok(headers?.length, 'No Content-Security-Policy on the desktop document');
  const directives = headers.flatMap(value => value.split(';').map(s => s.trim().replace(/\s+/g, ' ')));
  const defaults = directives.filter(d => d.startsWith('default-src '));
  assert.deepEqual(defaults, ["default-src 'none'"]);
  // An omitted connect-src inherits default-src under CSP.
  const connections = directives.filter(d => d.startsWith('connect-src '));
  if (packed) {
    if (connections.length) assert.deepEqual(connections, ["connect-src 'none'"]);
  } else {
    // Only the optional developer session smoke test uses the existing local Vite server.
    assert.deepEqual(connections, ["connect-src 'self' ws://localhost:5273"]);
  }
  return headers;
}

async function runDesktop(name, check, beforeSettings) {
  const qa = fs.realpathSync(fs.mkdtempSync('/tmp/foundry-' + name + '-'));
  const profile = qa + '/profile', varRoot = qa + '/var';
  const packed = Boolean(process.env.QA_APP) || name !== 'sessions';
  const executablePath = process.env.QA_APP || (packed
    ? root + '/release/mac-arm64/FA Foundry.app/Contents/MacOS/FA Foundry'
    : root + '/node_modules/electron/dist/Electron.app/Contents/MacOS/Electron');
  const bin = process.env.QA_FOUNDRY || (packed ? path.resolve(executablePath, '../../Resources/foundry/foundry')
    : root + '/extra/foundry/foundry');
  // No inherited provider, proxy, home, workspace, dev-server or credential settings.
  const env = { PATH: process.env.PATH, LANG: 'en_US.UTF-8', HOME: qa, TMPDIR: qa, FOUNDRY_VAR: varRoot };
  if (!packed) env.FOUNDRY_BIN = bin;
  const cli = (cmd, args = [], task) => {
    const output = execFileSync(bin, ['--var', varRoot, ...(task ? ['--task', task] : []), cmd, ...args],
      { encoding: 'utf8', env, maxBuffer: 32 * 1024 * 1024, timeout: 120000 }).trim();
    return cmd === 'task-new' ? output : JSON.parse(output);
  };
  const errors = [], checks = [], screenshots = [];
  let app, page, stage = 'launch';
  const step = label => { checks.push(stage); stage = label; };
  const model = await startModel();
  const report = {
    status: 'failed', qa, reportPath: qa + '/report.json', executablePath, bin, model: model.stats,
    checks, screenshots, errors, mockErrors: model.errors,
  };
  try {
    app = await _electron.launch({
      executablePath, env, timeout: 45000,
      args: [...(packed ? [] : [root]), '--user-data-dir=' + profile, '--disable-background-networking',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost'],
    });
    app.context().on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()); });
    app.context().on('weberror', error => errors.push(error.error().message));
    page = await app.firstWindow();
    page.setDefaultTimeout(30000);
    await page.waitForLoadState('domcontentloaded');
    const runtime = await app.evaluate(({ app }) => ({
      packaged: app.isPackaged, path: app.getAppPath(), profile: app.getPath('userData'), data: process.env.FOUNDRY_VAR,
    }));
    assert.equal(runtime.packaged, packed);
    report.packed = runtime;
    if (runtime.path.endsWith('.asar')) {
      report.appAsarSha256 = createHash('sha256').update(fs.readFileSync(runtime.path)).digest('hex');
    }
    assert.equal(fs.realpathSync(runtime.profile), profile);
    assert.equal(runtime.data, varRoot);
    assert.ok(packed ? page.url().startsWith('file:') : new URL(page.url()).origin === 'http://localhost:5273');
    step('renderer_csp');
    report.csp = await policy(app, page, packed);
    const capture = async file => {
      const path = qa + '/' + file + '.png';
      await page.screenshot({ path });
      screenshots.push(path);
    };
    const ctx = { qa, app, page, cli, model, step, capture, varRoot };
    const prepared = await beforeSettings?.(ctx);
    step('keyless_settings');
    await configure(page, model);
    if (name === 'native') {
      // Measure the renderer-to-daemon round trip, including IPC and credential lookup.
      const times = await page.evaluate(async () => {
        const api = window.foundry;
        const catalogue = await api.providersList();
        const {provider, model} = catalogue.value.selected;
        const samples = [];
        for (let i = 0; i < 7; i++) {
          const start = performance.now();
          const reply = await api.providerPreflight(provider, model);
          if (!reply.ok || !reply.value.models.includes(model)) throw new Error('Local model missing');
          samples.push(performance.now() - start);
        }
        return samples;
      });
      report.preflight = {times, median: [...times].sort((a,b) => a-b)[3]};
      assert.ok(report.preflight.median <= 50, 'Warm loopback preflight above 50 ms');
    }
    Object.assign(report, await check(ctx, prepared));
    await app.close();
    app = undefined;
    assert.deepEqual(model.errors, [], 'Unexpected model request');
    assert.deepEqual(errors, [], 'Renderer console errors');
    checks.push(stage);
    report.status = 'passed';
  } catch (error) {
    report.failure = { stage, message: error.message };
    console.error('Desktop QA failed', { stage, qa, errors, model: model.stats, mockErrors: model.errors });
    if (page && !page.isClosed()) {
      await page.screenshot({ path: qa + '/failure.png', timeout: 5000 })
        .then(() => screenshots.push(qa + '/failure.png')).catch(() => {});
      console.error((await page.locator('body').innerText({ timeout: 2000 }).catch(() => '')).slice(-1200));
    }
    throw error;
  } finally {
    model.close();
    fs.writeFileSync(report.reportPath, JSON.stringify(report, null, 2) + '\n');
    await app?.close();
  }
  console.log(JSON.stringify(report));
}

module.exports = { runDesktop, button, chat, composer, focus, workspace, openTask, nativePane, appearance };
