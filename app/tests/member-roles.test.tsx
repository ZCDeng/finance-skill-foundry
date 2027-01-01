// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { Member } from '../src/views/Members.js';
import type { WebSession } from '../src/lib/webBridge.js';

const admin: WebSession = {
  workspaceId: 'north', csrfToken: 'initial', user: { id: 'alice', role: 'admin', roles: ['admin'] },
};
const self: Member = {id: 'alice', role: 'admin', roles: ['admin'], organizations: []};
const row = (id: string) => within(screen.getByRole('region', {name: id}));
const payload = (options?: RequestInit) => JSON.parse(String(options?.body));

beforeEach(() => vi.resetModules());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function setup(members: Member[], session = admin) {
  const { Members } = await import('../src/views/Members.js');
  const { SessionUpdate } = await import('../src/views/AccountSecurity.js');
  const refresh = vi.fn();
  const update = vi.fn();
  const fetch = vi.fn(async (path: string, _options?: RequestInit) => {
    if (path === '/api/session') return Response.json(session);
    if (path === '/api/admin/accounts') return Response.json({temporaryPassword:'test-only'});
    if (path.startsWith('/api/admin/members/')) return Response.json({ok:true});
    throw new Error('意外请求 ' + path);
  });
  vi.stubGlobal('fetch', fetch);
  render(<SessionUpdate.Provider value={update}>
    <Members members={members} session={session} refresh={refresh} />
  </SessionUpdate.Provider>);
  return { refresh, update, fetch };
}

it('创建默认只读，切换主角色不会暗中保留旧主角色，显式勾选才授予兼任', async () => {
  const {fetch} = await setup([]);
  fireEvent.click(screen.getByRole('button', {name: '创建成员'}));
  const form = within(screen.getByRole('form', {name: '创建成员'}));
  const primary = form.getByRole('combobox');
  expect((primary as HTMLSelectElement).value).toBe('viewer');
  expect(form.queryAllByRole('checkbox', {checked: true})).toHaveLength(0);
  fireEvent.change(form.getByLabelText('用户名'), {target: {value: 'bob'}});
  fireEvent.change(form.getByLabelText(/可见组织/), {target: {value: '上海、 苏州'}});
  fireEvent.change(primary, {target: {value: 'admin'}});
  fireEvent.change(primary, {target: {value: 'analyst'}});
  fireEvent.click(form.getByRole('checkbox', {name: '财务经理'}));
  fireEvent.submit(screen.getByRole('form'));
  await screen.findByText('test-only');
  expect(fetch.mock.calls[1][0]).toBe('/api/admin/accounts');
  expect(payload(fetch.mock.calls[1][1])).toEqual({
    id:'bob', email:'', role:'analyst', roles:['analyst','manager'], organizations:['上海','苏州'],
  });
});

it('编辑其他成员时可取消兼任，选择已兼任的主角色时去重', async () => {
  const {fetch, refresh} = await setup([{id:'bob', role:'viewer', roles:['viewer','manager','analyst'], organizations:['上海']}]);
  const bob = row('bob');
  expect(bob.getAllByRole('checkbox', {checked:true})).toHaveLength(2);
  fireEvent.click(bob.getByRole('checkbox', {name:'财务经理'}));
  fireEvent.change(bob.getByRole('combobox'), {target: {value:'analyst'}});
  fireEvent.click(bob.getByRole('button', {name:'保存权限'}));
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  expect(payload(fetch.mock.calls[1][1])).toEqual({role:'analyst', roles:['analyst'], organizations:['上海']});
});

it('管理员本人只能显式修改兼任，提交后读取真实授权并同步当前会话', async () => {
  const {fetch, update, refresh} = await setup([self]);
  const alice = row('alice');
  expect((alice.getByRole('combobox') as HTMLSelectElement).disabled).toBe(true);
  expect((alice.getByLabelText(/可见组织/) as HTMLInputElement).disabled).toBe(true);
  expect(alice.queryByRole('button', {name:/禁用|重置密码/})).toBeNull();
  expect(alice.queryAllByRole('checkbox', {checked:true})).toHaveLength(0);
  const {webSession} = await import('../src/lib/webBridge.js');
  await webSession();
  const next = {...admin, user:{...admin.user, roles:['admin','manager']}};
  fetch.mockResolvedValueOnce(Response.json({ok:true})).mockResolvedValueOnce(Response.json(next));
  fireEvent.click(alice.getByRole('checkbox', {name:'财务经理'}));
  fireEvent.click(alice.getByRole('button', {name:'保存兼任角色'}));
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  expect(fetch.mock.calls.map(([path]) => path)).toEqual(['/api/session','/api/admin/members/alice','/api/session']);
  expect(payload(fetch.mock.calls[1][1])).toEqual({role:'admin', roles:['admin','manager']});
  expect(update).toHaveBeenCalledWith(next);
  expect(await webSession()).toEqual(next);
});

it('兼任管理员自改仍保留原主角色和管理员身份', async () => {
  const roles = ['analyst', 'admin'] as const;
  const {fetch, refresh} = await setup([{...self, role:'analyst', roles:[...roles]}], {
    ...admin, user:{...admin.user, roles:[...roles]},
  });
  const alice = row('alice');
  expect((alice.getByRole('checkbox', {name:'组织管理员',checked:true}) as HTMLInputElement).disabled).toBe(true);
  fireEvent.click(alice.getByRole('checkbox', {name:'财务经理'}));
  fireEvent.click(alice.getByRole('button', {name:'保存兼任角色'}));
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  expect(payload(fetch.mock.calls[1][1])).toEqual({role:'analyst',roles:['analyst','admin','manager']});
});

it.each([{role:'analyst' as const}, {role:'admin' as const, organizations:['上海']}])(
  '非管理身份或限定组织的管理员不能进入授权表单', async access => {
    const {fetch} = await setup([self], {...admin, user:{...admin.user,...access}});
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByRole('alert').textContent).toContain('管理员');
    expect(fetch).not.toHaveBeenCalled();
  },
);
