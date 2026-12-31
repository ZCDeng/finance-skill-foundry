// @vitest-environment jsdom
import { createHash, webcrypto } from 'node:crypto';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MessageRow } from '../src/views/conversation/MessageRow.js';
import { turnsOf } from '../src/views/conversation/conversation.js';

const props = {taskId: 'task', sessionId: 'session', onSource: vi.fn(), running: false};
const answer = '收入为 1,234.56 元。\n  保留前后空格和换行。\n';
const proof = {
  schema_version: 1, status: 'verified', channel: 'tool/result', final_response: answer,
  final_response_sha256: createHash('sha256').update(answer).digest('hex'),
  bindings: {session_id: 'session', task_id: 'task', request_key: 'request', call_id: 'call', draft_id: 'draft',
    draft_content_hash: 'a'.repeat(64), receipt_id: 'receipt', requirements_id: 'requirements', completion_status: 'complete'},
};
const [delivery] = turnsOf([{type: 'text', text: '未核验的替代文本'}, {type: 'delivery', proof}]);
const copy = {name: '复制最终答复'};
const writeText = vi.fn<(text: string) => Promise<void>>();
const clipboard = navigator.clipboard;

beforeEach(() => {
  if (!crypto.subtle) vi.stubGlobal('crypto', webcrypto);
  Object.assign(navigator, {clipboard: {writeText}});
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  Object.assign(navigator, {clipboard});
  writeText.mockReset();
});

it('copies the exact verified text only after verification and confirms a successful write', async () => {
  let finish!: () => void;
  writeText.mockReturnValue(new Promise<void>(resolve => { finish = resolve; }));
  const {container} = render(<MessageRow {...props} turn={delivery}/>);
  expect(screen.queryByRole('button', copy)).toBeNull();
  const button = await screen.findByRole('button', copy);
  expect(container.textContent).not.toContain('未核验的替代文本');
  expect(screen.getByLabelText('已保存的最终答复').textContent).toBe(answer);
  fireEvent.click(button);
  expect(screen.queryByText('已复制')).toBeNull();
  fireEvent.click(button);
  await act(async () => finish());
  expect(await screen.findByText('已复制')).toBeTruthy();
  expect(writeText).toHaveBeenCalledExactlyOnceWith(answer);
});

it.each(['missing', 'refused'])('reports a %s clipboard without claiming success or exposing the exception', async mode => {
  if (mode === 'missing') Object.assign(navigator, {clipboard: undefined});
  writeText.mockRejectedValue(new Error('内部剪贴板错误'));
  const {container} = render(<MessageRow {...props} turn={delivery}/>);
  fireEvent.click(await screen.findByRole('button', copy));
  expect(await screen.findByText(/复制失败/)).toBeTruthy();
  expect(container.textContent).not.toMatch(/已复制|内部剪贴板错误/);
});

it('immediately withdraws a verified answer on a session change, invalid proof or ordinary text', async () => {
  const {rerender, container} = render(<MessageRow {...props} turn={delivery}/>);
  await screen.findByRole('button', copy);
  rerender(<MessageRow {...props} sessionId="other" turn={delivery}/>);
  expect(screen.queryByRole('button', copy)).toBeNull();
  expect(container.textContent).not.toContain(answer);
  await screen.findByRole('alert');
  rerender(<MessageRow {...props} turn={{...delivery, delivery: {...proof, final_response: '篡改的答复'}}}/>);
  await screen.findByRole('alert');
  expect(screen.queryByRole('button', copy)).toBeNull();
  expect(container.textContent).not.toMatch(/篡改的答复|未核验的替代文本/);
  rerender(<MessageRow {...props} turn={{...delivery, delivery: undefined, text: '普通消息'}}/>);
  expect(screen.getByText('普通消息')).toBeTruthy();
  expect(screen.queryByRole('button', copy)).toBeNull();
  expect(writeText).not.toHaveBeenCalled();
});

it('shows only tool names and states, including missing or interrupted results, inside the disclosure', () => {
  const tool = {type: 'tool' as const, index: 0, name: '核对', args: {key: '原始参数'}};
  const result = {type: 'result' as const, index: 0, state: 'failed', output: '原始结果'};
  const [turn] = turnsOf([
    tool, result, {type: 'tool', index: 1, name: '查询'}, {type: 'result', index: 1, state: 'success'},
    {type: 'tool', index: 2, name: '汇总'}, {type: 'result', index: 2, state: 'interrupted'},
    {type: 'tool', index: 3, name: '保存'},
  ]);
  const {container} = render(<MessageRow {...props} turn={turn}/>);
  const header = screen.getByRole('button', {name: /4 项工具 · 需要处理/});
  expect(header.getAttribute('aria-expanded')).toBe('false');
  header.focus();
  fireEvent.keyDown(header, {key: 'Enter', code: 'Enter'});
  fireEvent.keyUp(header, {key: 'Enter', code: 'Enter'});
  expect(header.getAttribute('aria-expanded')).toBe('true');
  const list = within(screen.getByRole('list'));
  expect(list.getAllByRole('listitem').map(item => item.textContent)).toEqual([
    '核对需要处理', '查询已完成', '汇总已停止', '保存未完成',
  ]);
  expect(container.textContent).not.toMatch(/原始参数|原始结果|重试/);
});

it('follows live thinking and tool activity without a clock or lingering busy status', () => {
  const thinking = {type: 'thinking' as const, text: '原始推理'};
  const [turn] = turnsOf([{type: 'tool', index: 0, name: '核对'}, thinking]);
  const {container, rerender} = render(<MessageRow {...props} turn={turn} running/>);
  expect(screen.getByLabelText('正在思考').textContent).toBe('正在思考');
  expect(screen.getByRole('button', {name: /1 项工具 · 进行中/})).toBeTruthy();
  expect(container.textContent).not.toMatch(/原始推理|秒|\d+s/);
  rerender(<MessageRow {...props} turn={{...turn, thinking: false}} running/>);
  expect(screen.getByLabelText('正在处理')).toBeTruthy();
  rerender(<MessageRow {...props} turn={{...turn, stopped: true}} running/>);
  expect(screen.getByRole('button', {name: /1 项工具 · 已停止/})).toBeTruthy();
  expect(container.textContent).not.toMatch(/正在思考|正在处理|进行中/);
});

it('keeps the group live when a later tool is running after an earlier interruption', () => {
  const [turn] = turnsOf([
    {type: 'tool', index: 0, name: '查询'}, {type: 'result', index: 0, state: 'interrupted'},
    {type: 'tool', index: 1, name: '核对'}, {type: 'result', index: 1, state: 'running'},
  ]);
  render(<MessageRow {...props} turn={turn} running/>);
  expect(screen.getByRole('button', {name: /2 项工具 · 进行中/})).toBeTruthy();
});
