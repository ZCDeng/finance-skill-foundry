// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import type { WebSession } from '../src/lib/webBridge.js';

const user: WebSession = { user: { id: 'alice', role: 'viewer' }, passwordEnabled: true, workspaceId: 'north', csrfToken: 'initial' };
const workspace = vi.hoisted(() => vi.fn());
vi.mock('../src/web/WebApp.js', () => ({ WebApp: ({session}: {session: WebSession}) => {
  workspace(session);
  return <div>已进入工作空间</div>;
} }));
vi.mock('../src/components/Preferences.js', () => ({ PreferencesProvider: ({children}: {children: ReactNode}) => <>{children}</> }));
const clipboard = navigator.clipboard;

beforeEach(() => vi.resetModules());
afterEach(() => {
  cleanup();
  workspace.mockClear();
  vi.unstubAllGlobals();
  Object.assign(navigator, {clipboard});
});

function stub(routes: Record<string, (options: RequestInit) => Response>) {
  const fetch = vi.fn(async (url: string, options: RequestInit = {}) => {
    const route = routes[url];
    if (!route) throw new Error('意外请求 ' + url);
    return route(options);
  });
  vi.stubGlobal('fetch', fetch);
  return fetch;
}
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), {target: {value}});
const click = (name: string) => fireEvent.click(screen.getByRole('button', {name}));
const unauthorized = () => Response.json({ detail: '请登录' }, {status: 401});

it('本机会话直接进入工作空间，不请求登录方式', async () => {
  const fetch = stub({'/api/session': () => Response.json(user)});
  const {App} = await import('../src/App.js');
  render(<App />);
  await screen.findByText('已进入工作空间');
  expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/api/session']);
});

it('仅显示服务端启用的方式，失败后清除密码并展示中文原因', async () => {
  const fetch = stub({
    '/api/session': unauthorized,
    '/api/auth/options': () => Response.json({password: true, oidc: true, credential: false}),
    '/api/auth/password': () => Response.json({detail: '账号不可用'}, {status: 401}),
  });
  const {App} = await import('../src/App.js');
  render(<App />);
  expect((await screen.findByRole('link', {name: '使用组织账号登录'}, {timeout: 5000})).getAttribute('href')).toBe('/api/auth/login');
  expect(screen.queryByText('使用成员凭证登录')).toBeNull();
  fill('用户名或邮箱', ' alice@example.test ');
  fill('密码', ' test password ');
  click('登录');
  expect((await screen.findByRole('alert')).textContent).toBe('账号不可用');
  expect((screen.getByLabelText('密码') as HTMLInputElement).value).toBe('');
  const options = fetch.mock.calls.at(-1)![1]!;
  expect(options.method).toBe('POST');
  expect(options.headers).toEqual({'Content-Type': 'application/json'});
  expect(JSON.parse(String(options.body))).toEqual({login: 'alice@example.test', password: ' test password '});
  expect(workspace).not.toHaveBeenCalled();
});

it('临时密码不能访问工作区，校验通过并轮换会话后再挂载，后续写入使用新 CSRF', async () => {
  const fetch = stub({
    '/api/session': unauthorized,
    '/api/auth/options': () => Response.json({password: true, oidc: false, credential: true}),
    '/api/auth/password': () => Response.json({...user, mustChangePassword: true}),
    '/api/account/password': () => Response.json({...user, csrfToken: 'rotated'}),
    '/api/account/devices': () => new Response(null, {status: 204}),
  });
  const {App} = await import('../src/App.js');
  render(<App />);
  await screen.findByLabelText('用户名或邮箱', {}, {timeout: 5000});
  expect(screen.queryByRole('link', {name: '使用组织账号登录'})).toBeNull();
  expect(screen.queryByLabelText('成员凭证')).toBeNull();
  click('使用成员凭证登录');
  expect(screen.getByLabelText('成员凭证')).toBeTruthy();
  click('使用成员凭证登录');
  fill('用户名或邮箱', 'alice');
  fill('密码', 'temporary-test-password');
  click('登录');
  await screen.findByLabelText('临时密码');
  fill('临时密码', 'temporary-test-password');
  for (const [next, reason] of [['test', '15 至 128'], [' '.repeat(16), '不能全为空格'],
    ['a'.repeat(129), '15 至 128'], ['temporary-test-password', '不能与原密码相同'], ['valid-test-password', '不一致']]) {
    fill('新密码', next);
    fill('确认新密码', 'different');
    click('保存并登录');
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain(reason));
  }
  expect(workspace).not.toHaveBeenCalled();
  expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/api/session', '/api/auth/options', '/api/auth/password']);
  fill('确认新密码', 'valid-test-password');
  click('保存并登录');
  await screen.findByText('已进入工作空间');
  expect(fetch.mock.calls.at(-1)![1]?.headers).toMatchObject({'X-CSRF-Token': 'initial'});
  expect(workspace).toHaveBeenCalledWith({...user, csrfToken: 'rotated'});
  const {webWrite} = await import('../src/lib/webBridge.js');
  await webWrite('/api/account/devices', 'DELETE');
  expect(fetch.mock.calls.at(-1)![1]).toMatchObject({method: 'DELETE', headers: {'X-CSRF-Token': 'rotated'}});
});

it('管理员不能操作自己或重置组织账号，其他成员可重置并仅在弹窗内复制一次性密码', async () => {
  const fetch = stub({
    '/api/session': () => Response.json(user),
    '/api/admin/accounts/bob/reset': () => Response.json({temporaryPassword: 'test-only'}),
  });
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.assign(navigator, {clipboard: {writeText}});
  const {Members} = await import('../src/views/Members.js');
  const refresh = vi.fn();
  render(<Members session={{...user, user: {id:'alice', role:'admin'}}} refresh={refresh}
    members={['alice','bob','org'].map(id => ({id, role: 'viewer', organizations: [], oidc: id === 'org'}))} />);
  const row = (name: string) => within(screen.getByRole('region',{name}));
  expect(row('alice').queryByRole('button')).toBeNull();
  expect(row('org').queryByText('重置密码')).toBeNull();
  fireEvent.click(row('bob').getByText('重置密码'));
  click('确认重置');
  await screen.findByText('test-only');
  expect(fetch.mock.calls.at(-1)![1]).toMatchObject({method:'POST', headers:{'X-CSRF-Token':'initial'}, body:undefined});
  expect(writeText).not.toHaveBeenCalled();
  click('复制临时密码');
  await screen.findByText('已复制临时密码。');
  expect(writeText).toHaveBeenCalledWith('test-only');
  click('关闭');
  expect(screen.queryByText('test-only')).toBeNull();
  expect(refresh).toHaveBeenCalledOnce();
});
