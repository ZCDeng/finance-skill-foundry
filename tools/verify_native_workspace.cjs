#!/usr/bin/env node
// Packaged DOM, keyboard and layout acceptance. Only the model endpoint is synthetic.
// The Chromium composition probe does not exercise a physical macOS candidate window.
const assert = require('node:assert/strict');
const { runDesktop, chat, composer, openTask, button, focus, nativePane, workspace, appearance } = require('./desktop_qa.cjs');

const draft = '未发送：比较区域收入';
const other = '未发送：资金安排';

async function beforeSettings({ step, page, cli, app, model }) {
  step('blocked_without_model');
  cli('task-sample');
  cli('task-sample-next');
  const tasks = cli('task-list').sort((a, b) => a.period.localeCompare(b.period));
  assert.deepEqual(tasks.map(t => t.period), ['2026-08', '2026-09']);
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1520, 900));
  await page.reload();
  await openTask(page, tasks[0].title);
  await focus(page, '对话专注');
  const box = composer(page);
  await box.fill(draft);
  await box.press('Enter');
  await chat(page).getByRole('alert').filter({ hasText: /添加对话模型/ }).waitFor();
  assert.equal(await box.inputValue(), draft);
  assert.equal(model.stats.calls.length, 0);
  await page.evaluate(() => { window.qaDocument = true; });

  step('passive_drafts_and_layout');
  await openTask(page, tasks[1].title);
  assert.equal(await box.inputValue(), '');
  await box.fill(other);
  await openTask(page, tasks[0].title);
  assert.equal(await box.inputValue(), draft);
  await focus(page, '成果专注');
  await chat(page).waitFor({ state: 'hidden' });
  await focus(page, '同时查看');
  assert.equal(await box.inputValue(), draft);
  assert.equal(await page.evaluate(() => window.qaDocument), true, 'Task switch reloaded the window');
  await nativePane(app, page);
  return tasks;
}

async function checkLayout(ctx, width, scheme, accent) {
  const { page, app, step, capture } = ctx;
  step('composer_' + [width, scheme, accent].join('_'));
  const divider = page.getByRole('separator', { name: '调整对话宽度' });
  await divider.press('Home');
  for (let n = 360; n < width; n += 20) await divider.press('ArrowLeft');
  assert.equal(await divider.getAttribute('aria-valuenow'), String(width));
  await appearance(page, scheme, accent);
  await composer(page).focus();
  await nativePane(app, page);
  const layout = await chat(page).evaluate(node => {
    const box = node.getBoundingClientRect(), input = node.querySelector('textarea');
    const controls = [...node.querySelectorAll('header, select, textarea, button, .fa-chat-tools')];
    const outside = controls.filter(control => {
      const rect = control.getBoundingClientRect();
      return rect.width && (rect.left < box.left - 1 || rect.right > box.right + 1);
    }).map(control => control.getAttribute('aria-label') || control.tagName);
    return {
      width: box.width, top: box.top, bottom: box.bottom, viewport: innerHeight, outside,
      background: getComputedStyle(node).backgroundColor,
      font: getComputedStyle(input).fontFamily, accent: getComputedStyle(node).getPropertyValue('--color-accent-500'),
      focused: document.activeElement === input && input.closest('.fa-chat-input').matches(':focus-within'),
      fits: node.scrollWidth <= node.clientWidth + 1 && box.top >= 0 && box.bottom <= innerHeight + 1,
    };
  });
  assert.ok(Math.abs(layout.width - width) <= 1 && layout.fits && layout.focused, JSON.stringify(layout));
  assert.deepEqual(layout.outside, []);
  assert.match(layout.font, /Noto Sans SC/);
  await capture('composer-' + [width, scheme, accent].join('-'));
  return { ...layout, scheme, accentName: accent };
}

async function timeSwitches(page, tasks) {
  // Measure in the renderer clock from the real click, excluding Playwright's
  // actionability wait. The old task's editable textarea must not end the sample.
  const times = [];
  for (let i = 0; i < 7; i++) {
    const title = tasks[(i + 1) % 2].title;
    const expand = button(page, '展开任务列表');
    if (await expand.isVisible()) await expand.click();
    const item = page.locator('.workspace-task').filter({ hasText: title });
    await item.evaluate(node => {
      const old = document.querySelector('textarea[aria-label="消息"]');
      node.addEventListener('click', () => {
        const start = performance.now();
        window.qaSwitch = undefined;
        const observer = new MutationObserver(() => {
          const next = document.querySelector('textarea[aria-label="消息"]');
          if (!next || next === old || next.disabled || next.readOnly || !next.checkVisibility()) return;
          window.qaSwitch = performance.now() - start;
          observer.disconnect();
        });
        observer.observe(document.body, { childList: true, subtree: true, attributes: true });
      }, { once: true, capture: true });
    });
    await item.click();
    await page.waitForFunction(() => Number.isFinite(window.qaSwitch));
    assert.equal(await page.locator('.workspace-header h1').innerText(), title);
    assert.equal(await composer(page).inputValue(), i % 2 ? '' : other);
    times.push(await page.evaluate(() => window.qaSwitch));
  }
  return { times, median: [...times].sort((a, b) => a - b)[3] };
}

async function native(ctx, tasks) {
  const { app, page, model, step, cli } = ctx;
  step('retry_and_composition');
  await workspace(page);
  await focus(page, '同时查看');
  const box = composer(page);
  assert.equal(await box.inputValue(), draft);
  model.inspectOnce();
  await box.press('Enter');
  await chat(page).getByText('已收到这次提问。', { exact: true }).waitFor();
  assert.deepEqual(model.stats.calls, ['analysis-state', 'chat']);
  assert.equal(await chat(page).getByText(draft, { exact: true }).count(), 1);
  const tool = chat(page).getByRole('button', { name: /1 项工具.*已完成/ });
  await tool.click();
  await chat(page).getByText('analysis-state', { exact: true }).waitFor();
  await tool.press('Enter');
  await chat(page).getByText('analysis-state', { exact: true }).waitFor({ state: 'hidden' });
  await box.focus();
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Input.imeSetComposition', { text: '利润', selectionStart: 2, selectionEnd: 2 });
  await box.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', isComposing: true, keyCode: 229 });
  await cdp.send('Input.insertText', { text: '利润' });
  await cdp.detach();
  assert.equal(await box.inputValue(), '利润');
  await box.fill('');
  await page.emulateMedia({ colorScheme: null });
  const layouts = [];
  for (const width of [360, 460]) {
    for (const scheme of ['light', 'dark']) {
      for (const accent of ['blue', 'fa-gold']) layouts.push(await checkLayout(ctx, width, scheme, accent));
    }
  }
  assert.equal(new Set(layouts.map(v => v.background)).size, 2, 'Pane did not track appearance');
  assert.notEqual(layouts[0].accent, layouts[1].accent, 'Accent did not propagate to the pane');
  step('zoom_and_width_limits');
  const zoom = factor => app.evaluate(({ BrowserWindow }, value) =>
    BrowserWindow.getAllWindows()[0].webContents.setZoomFactor(value), factor);
  await zoom(1.25);
  await page.waitForFunction(() => innerWidth < 1300);
  await nativePane(app, page);
  const divider = page.getByRole('separator', { name: '调整对话宽度' });
  await divider.press('End');
  await divider.press('ArrowLeft');
  assert.equal(await divider.getAttribute('aria-valuenow'), '640');
  await divider.press('Home');
  await divider.press('ArrowRight');
  assert.equal(await divider.getAttribute('aria-valuenow'), '360');
  assert.ok(Math.abs((await chat(page).boundingBox()).width - 360) <= 1);
  await zoom(1);
  await page.waitForFunction(() => innerWidth >= 1360);
  step('seven_sample_switches');
  const switches = await timeSwitches(page, tasks);
  const ids = tasks.map(t => cli('task-show', [], t.id).sessions.find(s => s.role === 'analysis').session_id);
  assert.notEqual(ids[0], ids[1]);
  assert.deepEqual(model.stats.calls, ['analysis-state', 'chat'], 'Prompt replayed during IME or task switching');
  assert.ok(switches.median <= 180, 'Task switch median exceeds 180 ms: ' + JSON.stringify(switches));
  return { tasks: tasks.map(t => t.id), ids, layouts, switches };
}

runDesktop('native', native, beforeSettings).catch(error => { console.error(error); process.exitCode = 1; });
