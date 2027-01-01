// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AdminAssistant } from '../src/web/AdminAssistant.js';
import { switchRole } from '../src/lib/webBridge.js';
import type { Session } from '../src/web/api.js';

vi.mock('../src/lib/webBridge.js', () => ({switchRole:vi.fn()}));
const session:Session = {user:{id:'a',role:'admin'}, workspaceId:'demo',csrfToken:'synthetic'};
const base = '/api/admin/assistant';
const api = vi.fn();
const open = vi.fn();
const click = (name:string) => fireEvent.click(screen.getByRole('button',{name}));
const status = {status:'configured', model:'model-v1', enabledModels:3, revision:'1', message:'未测试'};
const ok = (data:unknown) => new Response(JSON.stringify(data), {status:200});
beforeEach(() => vi.stubGlobal('fetch',api));
afterEach(() => {cleanup();vi.unstubAllGlobals();vi.resetAllMocks();});

it('当前默认模型和目录检测分开，保存策略后忽略旧检测', async () => {
  let finish!: (value:Response) => void;
  api.mockResolvedValueOnce(ok(status)).mockImplementationOnce(() => new Promise<Response>(resolve => {finish=resolve;}))
    .mockResolvedValueOnce(ok({...status, model:'v2', revision:'2'}));
  render(<AdminAssistant session={session} open={open}/>);
  await screen.findByText('已配置');
  expect(screen.queryByText('连接正常')).toBeNull();
  click('测试连接');
  expect(api.mock.calls[1][0]).toBe(base+'/check');
  expect(api.mock.calls[1][1].headers['X-CSRF-Token']).toBe('synthetic');
  fireEvent(window,new Event('fnd:model-changed'));
  await screen.findByText('v2');
  finish(ok({...status,status:'connected'}));
  await new Promise(resolve => setTimeout(resolve,0));
  expect(screen.queryByText('model-v1')).toBeNull();
  expect(screen.queryByText('连接正常')).toBeNull();
  expect(screen.queryByText('切换为财务经理')).toBeNull();
  click('设置兼任身份');
  expect(open).toHaveBeenCalledWith('admin');
});

it('模型未配置时可在本地检查，不能通过回复进入越权页面', async () => {
  api.mockResolvedValueOnce(ok({...status, status:'unconfigured',model:null,enabledModels:0}))
    .mockResolvedValueOnce(ok({topic:'governance',answer:'待整改 3 组',sources:['治理记录'],
      actions:[{page:'admin/audit',label:'打开审计日志'},{page:'data/issues',label:'隐藏操作'}]}));
  render(<AdminAssistant session={session} open={open}/>);
  await screen.findByText('尚未启用模型');
  click('数据治理检查');
  await screen.findByText('待整改 3 组');
  expect(screen.queryByText('模型补充说明')).toBeNull();
  expect(screen.queryByText('隐藏操作')).toBeNull();
  expect(api.mock.calls.map(args => args[0])).toEqual([base,base+'/ask']);
  click('打开审计日志');
  expect(open).toHaveBeenCalledWith('admin/audit');
});

it('连接异常与读取失败各有指引，兼任时能切换并显示失败原因', async () => {
  api.mockRejectedValueOnce(new Error('读取失败'))
    .mockResolvedValueOnce(ok({...status,status:'error',message:'服务商拒绝请求'}));
  vi.mocked(switchRole).mockRejectedValueOnce(new Error('授权已变更'));
  render(<AdminAssistant session={{...session,user:{...session.user,roles:['admin','analyst']}}} open={open}/>);
  await screen.findByText('读取失败');
  click('重试');
  await screen.findByText('连接异常');
  expect(screen.getByText('服务商拒绝请求')).toBeTruthy();
  click('切换为财务分析师');
  await waitFor(() => expect(switchRole).toHaveBeenCalledWith('analyst'));
  await screen.findByText('授权已变更');
});
