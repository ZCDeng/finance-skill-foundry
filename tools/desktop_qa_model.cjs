// OpenAI wire fixture for desktop acceptance. The desktop still owns
// provider discovery, agent-serve, tool execution, proof verification and persistence.
const assert = require('node:assert/strict');
const http = require('node:http');
const { once } = require('node:events');
const { setTimeout: delay } = require('node:timers/promises');

const modelId = 'foundry-local-qa';
const sheet = '04·合并利润表';

function prepareMonth({ cli, qa }) {
  const fs = require('node:fs');
  const task = cli('task-sample').id;
  const call = (cmd, spec) => cli(cmd, ['--spec', JSON.stringify(spec)], task);
  const book = cli('analysis-state', [], task).datasets.find(d => d.name.includes('月结财务套表'));
  const { revision, sheets } = call('structure-proposal-list', { dataset_id: book.id }).proposals[0];
  const table = sheets.find(s => s.sheet === sheet);
  const confirmed = call('structure-proposal-confirm', {
    dataset_id: book.id, revision, sheets: [{ ...table, decision: 'table' }],
  });
  const analysis = call('analysis-save', {
    question: '八月营业收入', bindings: { actual: confirmed.snapshot_ids[sheet] },
    sql: `SELECT CAST("col_B_本月2026年08月" AS DECIMAL(38,2)) AS revenue, '${sheet}!B5' AS source
          FROM actual WHERE "col_A_项目" = '一、营业总收入'`,
  });
  const revenue = cli('analysis-run', ['--analysis', analysis.id], task);
  assert.deepEqual(revenue.result.rows, [{ revenue: '414696250.00', source: sheet + '!B5' }]);

  // A separate, deliberately tiny variance ledger keeps the bridge independently checkable.
  const bindings = {}, scopes = {};
  for (const [scenario, values] of Object.entries({ actual: [120, 70, 20], budget: [100, 60, 15] })) {
    const file = qa + '/' + scenario + '.json';
    fs.writeFileSync(file, JSON.stringify(values.map((amount, i) => ({
      account_code: ['6001', '6401', '6601'][i], management_account: ['revenue', 'cost', 'expense'][i], amount,
    }))));
    bindings[scenario] = cli('dataset-add', ['--path', file, '--name', '验收样例 ' + scenario], task).id;
    scopes[scenario] = { ledger: 'QA', organization: '华宸物业', period: '2026-08', currency: 'CNY', unit: '万元', scenario };
  }
  const context = call('finance-context-save', { bindings, scopes });
  const run = call('explain-variance', { context_id: context.id });
  const display = { cards: [
    { kind: 'bridge', title: '利润桥', run_id: run.id, select: { match: {} } },
    { kind: 'figure', title: '营业收入', run_id: revenue.id, select: { match: {}, column: 'revenue' } },
  ] };
  // Bind the deliverable to a real, checkable requirement before opening the session.
  const actual = { actual: bindings.actual };
  const basis = call('finance-context-save', { bindings: actual, scopes: { actual: scopes.actual } });
  call('analysis-requirements-save', {
    question: '核对成本率', bindings: actual,
    items: [{ id: 'cost_ratio', metric: 'ratio', requires_drilldown: false }],
  });
  const ratio = call('run-metric', { context_id: basis.id, metric: {
    kind: 'ratio', numerator_accounts: ['cost'], denominator_accounts: ['revenue'], filters: { scenario: 'actual' },
  } });
  const run_ids = [ratio.id];
  const { facts } = call('prepare-explanation', { run_ids });
  assert.ok(facts.length);
  const save = { run_ids, body: '核对结果：' + facts.map(f => '{{fact:' + f.id + '}}').join('；') };
  return { task, display, save };
}

async function startModel() {
  const calls = [], errors = [];
  let script, release, paused, inspectOnce = false;
  const stats = { listings: 0, slots: 0, chunks: 0, calls };
  async function handle(req, res) {
    assert.equal(req.headers.authorization ?? req.headers['x-api-key'] ?? req.headers['x-goog-api-key'], undefined,
      'The keyless route sent credentials');
    function json(data) {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(data));
    }
    if (req.method === 'GET' && req.url === '/v1/models') {
      stats.listings++;
      return json({ object: 'list', data: [{ id: modelId, object: 'model', max_model_len: 131072 }] });
    }
    if (req.method === 'GET' && req.url === '/props') {
      stats.slots++;
      return json({ n_ctx: 131072, total_slots: 2 });
    }
    assert.equal(req.method + ' ' + req.url, 'POST /v1/chat/completions');
    let body = '';
    req.setEncoding('utf8');
    for await (const part of req) body += part;
    const input = JSON.parse(body);
    assert.equal(input.model, modelId);
    assert.equal(input.stream, true);
    const step = inspectOnce ? { name: 'analysis-state', args: {} } : script?.shift();
    inspectOnce = false;
    if (script || step) {
      assert.ok(step, 'Unexpected model request after terminal save');
      assert.ok(input.tools.some(t => t.function.name === step.name), 'Tool unavailable: ' + step.name);
      if (calls.length) assert.ok(input.messages.some(m => m.role === 'tool' && m.tool_call_id === 'qa-' + calls.length),
        'Missing receipt for previous tool');
    }
    const n = calls.push(step?.name ?? 'chat');
    const packet = { id: 'chatcmpl-' + n, object: 'chat.completion.chunk', created: Math.floor(Date.now() / 1000), model: modelId };
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' });
    const emit = (delta, finish_reason = null) => res.write('data: ' + JSON.stringify({
      ...packet, choices: [{ index: 0, delta, finish_reason }],
    }) + '\n\n');
    emit({ role: 'assistant' });
    if (step) {
      if (script && n === 1) {
        emit({ reasoning_content: '正在核对样例中的已归档数据。' });
        emit({ reasoning_content: '先确认范围。' });
        emit({ content: '核' });
        stats.chunks++;
        await paused; // The test releases this only after the palette covers the live pane.
        for (let i = 1; i < 120; i++) {
          emit({ content: i % 2 ? '对' : '核' });
          stats.chunks++;
          await delay(5);
        }
      }
      emit({ tool_calls: [{ index: 0, id: 'qa-' + n, type: 'function',
        function: { name: step.name, arguments: JSON.stringify(step.args) } }] });
      emit({}, 'tool_calls');
    } else {
      emit({ content: '已收到这次提问。' });
      emit({}, 'stop');
    }
    res.end('data: [DONE]\n\n');
  }
  const server = http.createServer((req, res) => {
    handle(req, res).catch(error => {
      errors.push(error.message);
      if (!res.headersSent) res.writeHead(400);
      res.end();
    });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return {
    url: 'http://127.0.0.1:' + server.address().port + '/v1', stats, errors,
    inspectOnce() { inspectOnce = true; },
    plan({ display, save }) {
      assert.equal(calls.length, 0);
      paused = new Promise(resolve => { release = resolve; });
      script = [
        { name: 'analysis-state', args: {} },
        { name: 'list_finance_context', args: {} },
        { name: 'answer_cards', args: { spec: display } },
        { name: 'prepare_explanation', args: { spec: { run_ids: save.run_ids } } },
        { name: 'validate_explanation', args: { spec: save } },
        { name: 'save_explanation_draft', args: { spec: save } },
      ];
    },
    resume() { release(); },
    close() {
      release?.();
      server.close();
      server.closeAllConnections();
    },
  };
}

module.exports = { startModel, prepareMonth, modelId, sheet };
