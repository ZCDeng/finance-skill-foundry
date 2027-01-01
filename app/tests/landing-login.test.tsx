// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import type { WebSession } from '../src/lib/webBridge.js';

const user: WebSession = {
  user: { id: 'lin', role: 'manager' },
  passwordEnabled: true,
  workspaceId: 'huachen',
  csrfToken: 'landing-csrf',
};

const workspace = vi.hoisted(() => vi.fn());
vi.mock('../src/web/WebApp.js', () => ({
  WebApp: ({ session }: { session: WebSession }) => {
    workspace(session);
    return <div>已进入工作空间</div>;
  },
}));
vi.mock('../src/components/Preferences.js', () => ({
  PreferencesProvider: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

beforeEach(() => {
  vi.resetModules();
  window.history.replaceState(null, '', '/');
});

afterEach(() => {
  cleanup();
  workspace.mockClear();
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute('data-cadence-landing');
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

const unauthorized = () => Response.json({ detail: '请先登录' }, { status: 401 });

it('未登录访问根路径展示 Cadence Landing 页，并内置真实登录、计费切换与常见问题交互', async () => {
  stub({
    '/api/session': unauthorized,
    '/api/auth/options': () => Response.json({ password: true, oidc: false, credential: true }),
    '/api/auth/password': () => Response.json(user),
  });
  const { App } = await import('../src/App.js');
  render(<App />);

  expect((await screen.findByRole('heading', { level: 1 }, { timeout: 5000 })).textContent).toContain('让每一笔财务分析与判断');
  expect(document.documentElement.getAttribute('data-cadence-landing')).toBe('true');
  await screen.findByLabelText('用户名或邮箱', {}, { timeout: 5000 });

  // Billing toggle swaps price cleanly
  expect(screen.getByText('¥4,800')).toBeTruthy();
  fireEvent.click(screen.getByRole('radio', { name: /按年/ }));
  expect(screen.getByText('¥4,000')).toBeTruthy();

  // Compare table disclosure opens
  const compareBtn = screen.getByRole('button', { name: '对比全部功能' });
  expect(compareBtn.getAttribute('aria-expanded')).toBe('false');
  fireEvent.click(compareBtn);
  expect(compareBtn.getAttribute('aria-expanded')).toBe('true');

  // FAQ single-open accordion
  const faq1 = screen.getByRole('button', { name: /FA Foundry 需要直连我们的 ERP/ });
  const faq2 = screen.getByRole('button', { name: /导入带公式的 Excel 工作簿/ });
  fireEvent.click(faq1);
  expect(faq1.getAttribute('aria-expanded')).toBe('true');
  fireEvent.click(faq2);
  expect(faq1.getAttribute('aria-expanded')).toBe('false');
  expect(faq2.getAttribute('aria-expanded')).toBe('true');

  // Real login directly from the Landing page enters workspace and cleans up landing theme flag
  fireEvent.change(screen.getByLabelText('用户名或邮箱'), { target: { value: 'lin@huachen.example' } });
  fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'valid-manager-password' } });
  fireEvent.click(screen.getByRole('button', { name: '登录' }));

  await screen.findByText('已进入工作空间', {}, { timeout: 5000 });
  expect(workspace).toHaveBeenCalledWith(user);
  expect(document.documentElement.getAttribute('data-cadence-landing')).toBeNull();
});

it('支持独立登录页、更新日志筛选与搜索、实践案例及安全说明路由', async () => {
  stub({
    '/api/session': unauthorized,
    '/api/auth/options': () => Response.json({ password: true, oidc: true, credential: false }),
  });
  const { App } = await import('../src/App.js');
  render(<App />);
  await screen.findByLabelText('用户名或邮箱', {}, { timeout: 5000 });

  // Switch to dedicated #/signin route
  fireEvent.click(screen.getAllByRole('link', { name: '账号登录' })[0]);
  expect(await screen.findByRole('heading', { level: 1, name: '登录工作空间' }, { timeout: 5000 })).toBeTruthy();
  expect(screen.getByRole('link', { name: '使用组织账号登录' }).getAttribute('href')).toBe('/api/auth/login');
  // Exactly one login form in DOM (no duplicates)
  expect(screen.getAllByLabelText('用户名或邮箱')).toHaveLength(1);

  // Switch to #/changelog and test filter + search + empty state
  fireEvent.click(screen.getAllByRole('link', { name: '更新日志' })[0]);
  expect(await screen.findByRole('heading', { level: 1, name: '更新日志' })).toBeTruthy();
  const search = screen.getByLabelText('搜索更新记录');
  fireEvent.change(search, { target: { value: '不存在的关键词xyz' } });
  expect(screen.getByText('没有匹配的更新记录')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '清除筛选' }));
  expect(screen.getByText(/空白资料模板直接下载/)).toBeTruthy();

  // Switch to customer story route
  fireEvent.click(screen.getByRole('link', { name: '华宸物业示例拆解' }));
  expect((await screen.findByRole('heading', { level: 1 })).textContent).toContain('83 条勾稽');

  // Switch to legal/security route
  fireEvent.click(screen.getByRole('link', { name: '安全架构' }));
  expect((await screen.findByRole('heading', { level: 1 })).textContent).toContain('安全、边界与数据归属说明');

  // Unknown hash shows 404
  window.history.pushState(null, '', '#/nonexistent-route');
  fireEvent(window, new HashChangeEvent('hashchange'));
  expect(await screen.findByRole('heading', { level: 1, name: '未找到该页面' })).toBeTruthy();
});

it('已登录用户访问 /landing 可预览落地页并一键进入工作空间，不请求登录方式接口', async () => {
  window.history.replaceState(null, '', '/landing');
  const fetch = stub({
    '/api/session': () => Response.json(user),
  });
  const { App } = await import('../src/App.js');
  render(<App />);

  expect(await screen.findByText('已登录为 lin')).toBeTruthy();
  expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/api/session']);

  fireEvent.click(screen.getAllByRole('button', { name: '进入工作空间' })[0]);
  await waitFor(() => expect(screen.getByText('已进入工作空间')).toBeTruthy());
  expect(window.location.pathname).toBe('/');
});

it('从 /landing 使用临时密码登录时立即规范化路径为 /，避免改密后停留在预览路径', async () => {
  window.history.replaceState(null, '', '/landing');
  stub({
    '/api/session': unauthorized,
    '/api/auth/options': () => Response.json({ password: true, oidc: false, credential: false }),
    '/api/auth/password': () => Response.json({ ...user, mustChangePassword: true }),
    '/api/account/password': () => Response.json({ ...user, csrfToken: 'rotated-csrf' }),
  });
  const { App } = await import('../src/App.js');
  render(<App />);

  fireEvent.change(await screen.findByLabelText('用户名或邮箱', {}, { timeout: 5000 }), { target: { value: 'lin' } });
  fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'temporary-test-password' } });
  fireEvent.click(screen.getByRole('button', { name: '登录' }));

  await screen.findByLabelText('临时密码', {}, { timeout: 5000 });
  expect(window.location.pathname).toBe('/');
  fireEvent.change(screen.getByLabelText('临时密码'), { target: { value: 'temporary-test-password' } });
  fireEvent.change(screen.getByLabelText('新密码'), { target: { value: 'new-valid-long-password' } });
  fireEvent.change(screen.getByLabelText('确认新密码'), { target: { value: 'new-valid-long-password' } });
  fireEvent.click(screen.getByRole('button', { name: '保存并登录' }));

  await screen.findByText('已进入工作空间', {}, { timeout: 5000 });
  expect(window.location.pathname).toBe('/');
});

it('方案沟通弹窗本地生成可复制摘要并明确提示未外发', async () => {
  stub({
    '/api/session': unauthorized,
    '/api/auth/options': () => Response.json({ password: true, oidc: false, credential: false }),
  });
  const { App } = await import('../src/App.js');
  render(<App />);
  await screen.findByLabelText('用户名或邮箱', {}, { timeout: 5000 });

  fireEvent.click(screen.getAllByRole('button', { name: '预约方案沟通' })[0]);
  fireEvent.change(screen.getByLabelText('姓名'), { target: { value: '林知微' } });
  fireEvent.change(screen.getByLabelText('工作邮箱'), { target: { value: 'lin@huachen.example' } });
  fireEvent.change(screen.getByLabelText('公司或组织'), { target: { value: '华宸物业' } });
  fireEvent.change(screen.getByLabelText('财务团队规模'), { target: { value: '11-50' } });
  fireEvent.click(screen.getByRole('button', { name: '生成沟通摘要' }));

  await screen.findByText('已生成部署沟通摘要（本机未外发）', {}, { timeout: 5000 });
  expect(screen.getByText(/联系人：林知微/)).toBeTruthy();
  expect(screen.getByRole('button', { name: '复制评估摘要' })).toBeTruthy();
});
