// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import type { WebSession } from '../src/lib/webBridge.js';

vi.mock('../src/web/WebApp.js', () => ({WebApp: () => <div>原工作空间</div>}));
vi.mock('../src/components/Preferences.js', () => ({
  PreferencesProvider: ({children}: {children:ReactNode}) => <>{children}</>,
}));

const initial: WebSession = {
  workspaceId:'north', csrfToken:'old-secret', user:{id:'alice',role:'admin',roles:['admin','manager']},
};
const next: WebSession = {...initial,csrfToken:'new-secret',user:{...initial.user,role:'manager'}};
const replace = vi.fn();
const network = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.resetModules();
  network.mockReset().mockResolvedValueOnce(Response.json(initial));
  replace.mockClear();
  vi.stubGlobal('fetch', network);
  vi.stubGlobal('location', {replace,search:'?report=private&version=2'});
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

it('切换只提交一次，沿用当前 CSRF，抛弃旧响应和深链接，不向旧页面提供新凭证', async () => {
  const {switchRole, webRead, webWrite, webSession, SESSION_CHANGED} = await import('../src/lib/webBridge.js');
  await webSession();
  let finish!: (value:Response) => void;
  network.mockReturnValueOnce(new Promise(resolve => { finish = resolve; })).mockResolvedValueOnce(Response.json(next));
  const old = webRead('/api/admin');
  await waitFor(() => expect(network).toHaveBeenCalledTimes(2));
  await switchRole('manager');
  expect(network.mock.calls[2]).toEqual(['/api/account/role',expect.objectContaining({
    method:'POST', credentials:'same-origin', headers:{'X-CSRF-Token':'old-secret','Content-Type':'application/json'},
    body:JSON.stringify({role:'manager'}),
  })]);
  expect(replace).toHaveBeenCalledWith('/w/north/home');
  expect(localStorage.getItem(SESSION_CHANGED)).toMatch(/^\d+$/);
  finish(Response.json({private:true}));
  await expect(old).rejects.toThrow('会话已变化');
  await expect(webWrite('/api/admin/members/bob','POST',{})).rejects.toThrow('会话已变化');
  expect(network).toHaveBeenCalledTimes(3);
});

it('没有显式授权或已经在当前身份时不请求切换，服务拒绝后不重放', async () => {
  const {switchRole, webSession} = await import('../src/lib/webBridge.js');
  await switchRole('admin');
  await expect(switchRole('analyst')).rejects.toThrow('没有该身份');
  network.mockResolvedValueOnce(Response.json({detail:'未获授该身份'},{status:403}));
  await expect(switchRole('manager')).rejects.toThrow('未获授该身份');
  expect(network).toHaveBeenCalledTimes(2);
  expect(await webSession()).toEqual(initial);
  expect(replace).not.toHaveBeenCalled();
});

it('切换过程中拒绝第二个请求和旧表单写入', async () => {
  const {switchRole, webWrite} = await import('../src/lib/webBridge.js');
  let finish!: (value:Response) => void;
  network.mockReturnValueOnce(new Promise(resolve => {finish=resolve;}));
  const pending = switchRole('manager');
  await waitFor(() => expect(network).toHaveBeenCalledTimes(2));
  await expect(switchRole('manager')).rejects.toThrow('正在切换');
  await expect(webWrite('/api/bridge/tasks','POST',{})).rejects.toThrow('正在切换');
  finish(Response.json(next));
  await pending;
  expect(network).toHaveBeenCalledTimes(2);
});

it.each([
  {...next,user:{...next.user,id:'bob'}},
  {...next,workspaceId:'other'},
  {...next,user:{...next.user,organizations:['上海']}},
  {...next,user:{...next.user,role:'admin'}},
  {...next,csrfToken:initial.csrfToken},
])('换角返回的成员、范围、身份或凭证不匹配时不采纳响应 %#', async response => {
  network.mockResolvedValueOnce(Response.json(response));
  const {switchRole, webSession} = await import('../src/lib/webBridge.js');
  await expect(switchRole('manager')).rejects.toThrow('会话不匹配');
  expect(replace).toHaveBeenCalledWith('/');
  await expect(webSession()).rejects.toThrow('会话已变化');
});

it('其他标签页切换后卸载旧工作空间，忽略无关存储事件', async () => {
  const {App} = await import('../src/App.js');
  const {SESSION_CHANGED} = await import('../src/lib/webBridge.js');
  const {request} = await import('../src/web/api.js');
  render(<App/>);
  await screen.findByText('原工作空间');
  fireEvent(window,new StorageEvent('storage',{key:'other'}));
  expect(replace).not.toHaveBeenCalled();
  fireEvent(window,new StorageEvent('storage',{key:SESSION_CHANGED,newValue:'123'}));
  expect(screen.queryByText('原工作空间')).toBeNull();
  expect(replace).toHaveBeenCalledWith('/');
  await expect(request('/api/admin', initial, {})).rejects.toMatchObject({name:'AbortError'});
  expect(network).toHaveBeenCalledOnce();
});

it('服务端可能已完成切换但响应丢失时，重新打开工作空间且不重放请求', async () => {
  const {switchRole, webSession} = await import('../src/lib/webBridge.js');
  network.mockRejectedValueOnce(new Error('网络断开'));
  await expect(switchRole('manager')).rejects.toThrow('网络断开');
  expect(replace).toHaveBeenCalledWith('/');
  await expect(webSession()).rejects.toThrow('会话已变化');
  expect(network).toHaveBeenCalledTimes(2);
});

it('同一身份在其他标签页调整兼任后，重新聚焦会更新授权列表', async () => {
  const {App} = await import('../src/App.js');
  const {webSession} = await import('../src/lib/webBridge.js');
  render(<App/>);
  await screen.findByText('原工作空间');
  const updated = {...initial,user:{...initial.user,roles:['admin','analyst']}};
  network.mockResolvedValueOnce(Response.json(updated));
  fireEvent(window,new Event('focus'));
  await waitFor(async () => expect(await webSession()).toEqual(updated));
  expect(replace).not.toHaveBeenCalled();
});

it('浏览器从缓存恢复页面时，发现服务端身份已变则返回安全首页', async () => {
  const {App} = await import('../src/App.js');
  render(<App/>);
  await screen.findByText('原工作空间');
  network.mockResolvedValueOnce(Response.json(next));
  fireEvent(window,new PageTransitionEvent('pageshow',{persisted:true}));
  await waitFor(() => expect(replace).toHaveBeenCalledWith('/w/north/home'));
  expect(screen.queryByText('原工作空间')).toBeNull();
});

it('工作副本按工作空间、成员、角色和可见组织隔离，切回可恢复，菜单偏好保留', async () => {
  const {readCopy,writeCopy,scopeWorkingCopies} = await import('../src/views/analysis/workingCopy.js');
  scopeWorkingCopies(initial);
  writeCopy('task:question','管理员问题');
  writeCopy('faf.menu','A');
  for (const other of [next,{...initial,workspaceId:'west'},
    {...initial,user:{...initial.user,id:'bob'}},{...initial,user:{...initial.user,organizations:['上海']}}]) {
    scopeWorkingCopies(other);
    expect(readCopy('task:question')).toBeUndefined();
    expect(readCopy('faf.menu')).toBe('A');
    writeCopy('task:question','其他身份');
  }
  scopeWorkingCopies(initial);
  expect(readCopy('task:question')).toBe('管理员问题');
});

it('限定组织成员只能选择已授权身份，切回仍进入原工作空间', async () => {
  const viewer:WebSession = {...initial,user:{...initial.user,role:'viewer',roles:['viewer','manager'],organizations:['上海']}};
  network.mockReset().mockResolvedValueOnce(Response.json(viewer))
    .mockResolvedValueOnce(Response.json({periods:[]}))
    .mockResolvedValueOnce(Response.json({...next,user:{...viewer.user,role:'manager'}}));
  const {App} = await import('../src/App.js');
  render(<App/>);
  fireEvent.click(await screen.findByRole('button',{name:'切换身份'}));
  const switcher = await screen.findByRole('button',{name:'切换为财务经理'});
  expect(screen.queryByText('切换为组织管理员')).toBeNull();
  fireEvent.click(switcher);
  await waitFor(() => expect(replace).toHaveBeenCalledWith('/w/north/home'));
});
