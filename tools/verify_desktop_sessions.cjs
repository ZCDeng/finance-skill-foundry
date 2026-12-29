// Real task filing, renderer state and agent-serve recovery in a disposable profile.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const { runDesktop, workspace, openTask, button, focus, chat, composer, nativePane } = require('./desktop_qa.cjs');

function agentPid(app, varRoot) {
  // Limit the signal to the sole child of this Electron process serving this QA store.
  const children = execFileSync('/bin/ps', ['-ax', '-o', 'pid=,ppid=,command='], { encoding: 'utf8' })
    .split('\n').map(row => row.trim().split(/\s+/))
    .filter(([, parent, ...args]) => Number(parent) === app.process().pid && args.includes('agent-serve')
      && args.includes('--var') && args[args.indexOf('--var') + 1] === varRoot);
  assert.equal(children.length, 1, 'Could not uniquely identify this QA agent-serve process');
  return Number(children[0][0]);
}

async function checkSessions({ page, app, step, capture, cli, qa, varRoot, model }) {
  const seed = '冷启动：现金回款晚两周';
  const followup = '重启后保留的追问';
  const draft = '未保存的财务经理判断';
  const log = chat(page).getByRole('log');
  function session(task) {
    const rows = cli('task-show', [], task).sessions.filter(s => s.role === 'analysis' && !s.parent_session_id);
    assert.equal(rows.length, 1, 'Expected one root analysis session for ' + task);
    return rows[0].session_id;
  }

  step('cold_start_seed');
  await workspace(page);
  await page.getByLabel('你想分析什么？').fill(seed);
  await button(page, '开始分析').click();
  await focus(page, '对话专注');
  await log.getByText(seed, { exact: true }).waitFor();
  await log.getByText('已收到这次提问。', { exact: true }).waitFor();
  await nativePane(app, page);
  const [{ id: task, title }] = cli('task-list');
  assert.equal(await page.locator('.workspace-header h1').innerText(), title);
  const first = session(task);
  await capture('05-conversation');

  step('unsaved_draft_across_chat');
  await focus(page, '成果专注');
  await page.getByRole('tab', { name: /汇报/ }).click();
  await page.getByRole('tab', { name: /文稿/ }).click();
  const body = page.getByRole('textbox', { name: '文稿正文', exact: true });
  await body.fill(draft);
  await focus(page, '对话专注');
  const file = qa + '/助手补入资料.csv';
  fs.writeFileSync(file, 'amount\n123\n');
  await app.evaluate(({ dialog }, path) => {
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [path] });
  }, file);
  await button(chat(page), '添加附件').click();
  await chat(page).getByRole('status').filter({ hasText: /资料|归档|附件/ }).waitFor();
  await focus(page, '成果专注');
  assert.equal(await body.inputValue(), draft);
  step('refresh_after_chat');
  await page.getByRole('tab', { name: /资料/ }).click();
  await page.getByRole('button', { name: /助手补入资料/ }).first().waitFor();

  step('task_pane_isolation');
  const other = cli('task-new', ['--title', '任务 B']);
  await page.reload();
  await openTask(page, '任务 B');
  await focus(page, '对话专注');
  await composer(page).fill('仅属于任务 B 的追问');
  assert.ok(!(await log.innerText()).includes(seed), 'A transcript leaked into B');
  const second = session(other);
  assert.notEqual(first, second);
  await composer(page).press('Enter');
  await log.getByText('已收到这次提问。', { exact: true }).waitFor();
  await nativePane(app, page);

  step('resume_A_B_A');
  await openTask(page, title);
  await focus(page, '对话专注');
  await log.getByText(seed, { exact: true }).waitFor();
  assert.ok(!(await log.innerText()).includes('仅属于任务 B'), 'B transcript leaked into A');
  assert.equal(session(task), first);

  step('runtime_restart_seed');
  const before = agentPid(app, varRoot);
  process.kill(before, 'SIGTERM');
  await button(page, '重新连接').click();
  await log.getByText(seed, { exact: true }).waitFor();
  const after = agentPid(app, varRoot);
  assert.notEqual(after, before);
  await composer(page).fill(followup);
  await capture('06-native-conversation');
  await composer(page).press('Enter');
  await log.getByText(followup, { exact: true }).waitFor();
  await log.getByText('已收到这次提问。', { exact: true }).nth(1).waitFor();
  assert.equal(session(task), first);
  assert.equal(model.stats.calls.length, 3, 'Unexpected replay during task switch or recovery');
  return { task, first, second, workspaceTitles: [title, '任务 B'], before, after };
}

runDesktop('sessions', checkSessions).catch(error => { console.error(error); process.exitCode = 1; });
