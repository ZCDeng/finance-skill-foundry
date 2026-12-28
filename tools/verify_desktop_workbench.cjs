// Packaged business workflows, including a verified finance reply from the real local agent.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const { runDesktop, workspace, button, focus, chat, composer, openTask, nativePane, appearance } = require('./desktop_qa.cjs');
const { prepareMonth, sheet } = require('./desktop_qa_model.cjs');

async function business({ qa, cli, app, page, capture, step, model }) {
  step('import_csv');
  const file = qa + '/actual.csv', exported = qa + '/report.xlsx';
  fs.writeFileSync(file, 'region,revenue,cost,expense\n华东,120,70,20\n');
  await app.evaluate(({ dialog }, paths) => {
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [paths.file] });
    dialog.showSaveDialog = async () => ({ canceled: false, filePath: paths.exported });
  }, { file, exported });
  await workspace(page);
  const question = '华东利润分析';
  await page.getByLabel('你想分析什么？').fill(question);
  await button(page, '添加资料').click();
  await focus(page, '成果专注');
  await page.getByRole('tab', { name: /资料/ }).click();
  await page.getByRole('button', { name: /actual\.csv/ }).first().click();
  await page.getByRole('table', { name: '资料预览' }).getByText('华东').waitFor();
  await capture('02-data');
  const task = cli('task-list')[0].id;
  const state = () => cli('analysis-state', [], task);
  const [dataset] = state().datasets;
  assert.equal(model.stats.calls.length, 0, 'Import submitted an unconfirmed question');

  step('rerun_saved_analysis');
  cli('analysis-save', ['--spec', JSON.stringify({
    question, bindings: { actual: dataset.id },
    sql: 'SELECT revenue-cost-expense+CAST($adjustment AS DECIMAL(38,2)) AS profit FROM actual',
    parameters: { adjustment: '0' },
    parameter_metadata: [{ key: 'adjustment', label: '费用调整', type: 'decimal', unit: '万元', role: 'business' }],
    assumptions: [{ name: '单列总部费用', value: '0' }], metrics: [{ name: '经营利润', expression: '收入−成本−费用+调整' }],
  })], task);
  await button(page, '刷新').click();
  await page.getByRole('tab', { name: /财务分析/ }).click();
  const definition = page.locator('details.analysis-finance-setup').filter({ hasText: /范围与计算|计算定义与参数/ });
  const openDefinition = async () => {
    await definition.waitFor();
    if (!await definition.evaluate(node => node.open)) await definition.locator(':scope > summary').click();
  };
  await openDefinition();
  await button(page, '重跑当前已保存版本').click();
  const result = page.getByRole('table', { name: '业务结果', exact: true });
  await result.getByRole('cell').filter({ hasText: /^30\.00$/ }).waitFor();
  await capture('03-result');
  step('edit_parameter');
  await openDefinition();
  await page.getByLabel(/费用调整/).fill('5');
  await button(page, '保存新版并重跑').click();
  await result.getByRole('cell').filter({ hasText: /^35\.00$/ }).waitFor();

  step('draft_archive_and_export');
  await page.getByRole('tab', { name: /汇报/ }).click();
  await page.getByRole('tab', { name: /文稿/ }).click();
  const body = '华东利润30万元，单列总部费用后的测算为35万元。';
  await page.getByRole('textbox', { name: '文稿正文', exact: true }).fill(body);
  await button(page, '保存文稿新版').click();
  const toolbar = page.getByRole('group', { name: '文稿工具栏' });
  await toolbar.getByText(/^草稿 · 未阅/).waitFor();
  await capture('04-draft');
  await button(toolbar, '归档此版').click();
  await toolbar.getByText(/^已归档 ·/).waitFor();
  await button(toolbar, '导出').click();
  await page.getByRole('menuitem', { name: /导出工作簿/ }).click();
  await page.getByRole('status').filter({ hasText: '已导出工作簿：' + exported }).waitFor();
  execFileSync('/usr/bin/unzip', ['-tq', exported]);
  const files = execFileSync('/usr/bin/unzip', ['-Z1', exported], { encoding: 'utf8' });
  assert.match(files, /^xl\/workbook\.xml$/m);
  assert.match(files, /^xl\/worksheets\/sheet\d+\.xml$/m);
  const { datasets, analyses, runs, drafts } = state();
  assert.deepEqual([datasets.length, analyses.length, runs.length, drafts.length], [1, 2, 2, 2]);
  assert.equal(drafts[1].publication_status, 'archived');
  assert.equal(drafts[1].body, body);
  return { task, exported, datasets: datasets.length, analyses: analyses.length, runs: runs.length, drafts: drafts.length };
}

async function month(ctx) {
  const { page, app, cli, model, capture, step } = ctx;
  step('august_sample');
  const sample = prepareMonth(ctx);
  model.plan(sample);
  const row = cli('task-list').find(item => item.id === sample.task);
  assert.equal(row.period, '2026-08');
  assert.match(row.title, /华宸物业/);
  await page.reload();
  await openTask(page, row.title);
  await focus(page, '对话专注');
  await nativePane(app, page);
  const box = composer(page);
  step('finance_shortcuts');
  await box.fill('/');
  const choices = page.getByRole('listbox', { name: '财务指令' }).getByRole('option');
  await choices.first().waitFor();
  assert.equal(await choices.count(), 22);
  await choices.filter({ hasText: '利润为什么没达预算' }).click();
  assert.ok((await box.inputValue()).length > 1);

  step('stream_with_command_palette');
  await page.evaluate(() => {
    window.qaEvents = [];
    window.stopQaEvents = window.foundry.onAgentEvent((id, event) => {
      window.qaEvents.push({ id, type: event.type, name: event.name, state: event.state, proof: event.proof });
    });
  });
  await box.press('Enter');
  // The SDK can flush thinking and the first tool in the same frame.
  // Wait for the live turn here and verify the actual thinking event below.
  await button(chat(page), '停止').waitFor();
  await page.waitForFunction(() => window.qaEvents.some(e => e.type === 'user'));
  const palette = page.getByRole('dialog', { name: '快速命令与跳转' });
  await page.keyboard.press('Meta+k');
  await palette.waitFor();
  await nativePane(app, page);
  await capture('07-command-palette');
  // PublicReply withholds unverified finance prose. Measure the actual renderer
  // events and record the model's 120 upstream text chunks separately.
  await page.evaluate(() => {
    window.qaLongTasks = [];
    window.qaObserver = new PerformanceObserver(list => {
      window.qaLongTasks.push(...list.getEntries().map(entry => entry.duration));
    });
    window.qaObserver.observe({ type: 'longtask' });
  });
  model.resume();
  await page.waitForFunction(() => window.qaEvents.some(e => e.type === 'result'));
  await page.locator('section[aria-label="任务对话"] .fa-chat-tools').waitFor();
  await palette.waitFor();
  await nativePane(app, page);
  await page.keyboard.press('Escape');
  await palette.waitFor({ state: 'hidden' });

  step('verified_delivery');
  const saved = chat(page).locator('[aria-label="已保存的最终答复"]');
  await saved.waitFor({ timeout: 60000 });
  await button(chat(page), '发送').waitFor();
  const { events, longTasks } = await page.evaluate(() => {
    window.stopQaEvents();
    const extra = window.qaObserver.takeRecords().map(e => e.duration);
    window.qaObserver.disconnect();
    return { events: window.qaEvents, longTasks: [...window.qaLongTasks, ...extra].filter(ms => ms > 50) };
  });
  assert.equal(model.stats.chunks, 120);
  assert.equal(model.stats.calls.length, 6);
  assert.deepEqual(events.filter(e => e.type === 'tool').map(e => e.name), model.stats.calls);
  assert.deepEqual(events.filter(e => e.type === 'result').map(e => e.state), Array(6).fill('success'));
  assert.ok(events.some(e => e.type === 'thinking'));
  const deliveries = events.filter(e => e.type === 'delivery');
  assert.equal(deliveries.length, 1);
  const { id, proof } = deliveries[0];
  assert.equal(proof.status, 'verified');
  assert.equal(proof.bindings.session_id, id);
  assert.equal(proof.bindings.task_id, sample.task);
  assert.equal(proof.bindings.completion_status, 'complete');
  assert.equal((await saved.innerText()).trim(), proof.final_response);
  const draft = cli('analysis-state', [], sample.task).drafts.at(-1);
  assert.equal(draft.id, proof.bindings.draft_id);
  const chart = chat(page).locator('svg.fnd-waterfall');
  await chart.waitFor();
  assert.equal(await chart.locator('rect.fnd-waterfall__bar').count(), 5);
  await chat(page).getByRole('button', { name: /6 项工具.*已完成/ }).click();
  await chat(page).getByText('save_explanation_draft', { exact: true }).waitFor();
  await capture('08-verified-reply');
  await box.fill('§');
  await button(chat(page), '移除修订引用').click();

  step('appearance_during_review');
  await page.emulateMedia({ colorScheme: null });
  await appearance(page, 'dark', 'fa-gold');
  await nativePane(app, page);
  await chart.scrollIntoViewIfNeeded();
  await capture('08-waterfall-dark-gold');
  await appearance(page, 'light', 'blue');
  assert.equal((await saved.innerText()).trim(), proof.final_response);

  step('persisted_finance_reply');
  await page.reload();
  await openTask(page, row.title);
  await focus(page, '对话专注');
  await saved.waitFor();
  assert.equal((await saved.innerText()).trim(), proof.final_response);
  await chart.waitFor();

  step('workbook_provenance');
  const amount = chat(page).getByRole('button', { name: /414,696,250\.00.*(查看来源|打开来源单元格)/ });
  const direct = (await amount.getAttribute('aria-label')).includes('打开来源单元格');
  await amount.click();
  if (!direct) await button(page.getByRole('region', { name: '原表定位' }), sheet + '!B5').click();
  const preview = page.getByRole('region', { name: '工作簿只读预览' });
  await preview.getByRole('tab', { name: sheet, exact: true, selected: true }).waitFor();
  const cell = preview.getByRole('table', { name: sheet }).locator('td[data-cell="B5"][data-highlighted]');
  await cell.waitFor();
  assert.match((await cell.innerText()).replaceAll(',', ''), /414696250/);
  await capture('09-source-b5');
  assert.deepEqual(longTasks, [], 'Long tasks over 50 ms during finance stream');
  return { sample: sample.task, session: id, saved: draft.id, source: sheet + '!B5',
    rendererEvents: events.map(e => e.type), longTasks };
}

runDesktop('workbench', async ctx => ({ ...await business(ctx), ...await month(ctx) }))
  .catch(error => { console.error(error); process.exitCode = 1; });
