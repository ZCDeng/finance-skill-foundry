import './styles/base.css';
import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { RiArrowDownSLine } from '@remixicon/react';
import { PreferencesProvider } from './components/Preferences.js';
import { SignOut } from './components/SignOut.js';
import { Button } from './components/ui/button.js';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from './components/ui/collapsible.js';
import { Input } from './components/ui/input.js';
import {
  SESSION_CHANGED, SESSION_EXPIRED, SignInRequired, passwordLogin, refreshRoles, reopenWorkspace, webSession, type WebSession,
} from './lib/webBridge.js';
import { PasswordForm, SessionUpdate } from './views/AccountSecurity.js';
import { ScopedFigures } from './views/ScopedFigures.js';
import { scopeWorkingCopies } from './views/analysis/workingCopy.js';
import { request, useAction, useRead } from './web/api.js';
import { WebApp } from './web/WebApp.js';
import './styles/sign-in.css';

type Options = { password: boolean; credential: boolean; oidc: boolean };

function SignInPanel({ title, children }: { title: string; children: ReactNode }) {
  return <main className="fnd-sign-in">
    <section className="fnd-sign-in__panel">
      <div className="fnd-sign-in__brand">
        <img src={new URL('./assets/logo.png', import.meta.url).href} alt="" width={28} height={28} />
        FA Foundry
      </div>
      <h1>{title}</h1>
      {children}
    </section>
  </main>;
}

function Login({ expired, onSession }: { expired: boolean; onSession(session: WebSession): void }) {
  const [revision, retry] = useState(0);
  const { data, error } = useRead('login', () => request<Options>('/api/auth/options'), revision);
  const { perform, pending, error: failure } = useAction();
  const [attempted, setAttempted] = useState(false);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const credential = values.get('credential');
    const login = String(credential ?? values.get('login')).trim();
    const password = String(values.get('password') ?? '');
    const secret = form.elements.namedItem(credential === null ? 'password' : 'credential') as HTMLInputElement;
    secret.value = '';
    setAttempted(true);
    void perform(async () => {
      if (!login) throw new Error(credential === null ? '请输入用户名或邮箱。' : '请输入成员凭证。');
      onSession(await (credential === null ? passwordLogin(login, password) : webSession(login)));
    });
  }
  return <SignInPanel title="登录工作空间">
    {expired && !attempted && <p role="alert">会话已过期，请重新登录。</p>}
    {error ? <>
      <p role="alert">暂时无法获取登录方式，请检查连接后重试。</p>
      <Button variant="outline" onClick={() => retry(value => value + 1)}>重试</Button>
    </> : !data ? <p role="status">正在获取登录方式…</p> : <>
      {data.password && <form onSubmit={submit}>
        <label>用户名或邮箱<Input name="login" autoComplete="username" autoCapitalize="none" spellCheck={false} required disabled={pending} /></label>
        <label>密码<Input name="password" type="password" autoComplete="current-password" required disabled={pending} /></label>
        <Button type="submit" size="lg" disabled={pending}>{pending ? '正在登录…' : '登录'}</Button>
      </form>}
      {data.oidc && <Button asChild variant="outline" size="lg"><a href="/api/auth/login">使用组织账号登录</a></Button>}
      {data.credential && <Collapsible className="fnd-sign-in__alternative">
        <CollapsibleTrigger asChild><Button type="button" variant="ghost" disabled={pending}>
          使用成员凭证登录<RiArrowDownSLine size={16} aria-hidden />
        </Button></CollapsibleTrigger>
        <CollapsibleContent>
          <form onSubmit={submit}>
            <label>成员凭证<Input name="credential" type="password" autoComplete="off" required disabled={pending} /></label>
            <Button type="submit" disabled={pending}>凭证登录</Button>
          </form>
        </CollapsibleContent>
      </Collapsible>}
      {!data.password && !data.credential && !data.oidc && <p role="alert">暂无可用的登录方式，请联系管理员。</p>}
      {failure && <p role="alert">{failure}</p>}
    </>}
  </SignInPanel>;
}

export function App() {
  const [session, setSession] = useState<WebSession>();
  function activate(value: WebSession) {
    scopeWorkingCopies(value);
    setSession(value);
  }
  const [status, setStatus] = useState<'loading' | 'login' | 'expired' | 'error'>('loading');
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let live = true;
    const expired = () => {
      live = false;
      setSession(undefined);
      setStatus('expired');
    };
    const changed = () => {
      live = false;
      setSession(undefined);
      setStatus('loading');
    };
    window.addEventListener(SESSION_EXPIRED, expired);
    window.addEventListener(SESSION_CHANGED, changed);
    void webSession().then(value => {
      if (live) activate(value);
    }).catch(error => {
      if (live) setStatus(error instanceof SignInRequired ? 'login' : 'error');
    });
    return () => {
      live = false;
      window.removeEventListener(SESSION_EXPIRED, expired);
      window.removeEventListener(SESSION_CHANGED, changed);
    };
  }, [attempt]);
  useEffect(() => {
    if (!session) return;
    // Cookies are shared across tabs. Storage can be disabled and bfcache can skip the signal.
    function changed(event: StorageEvent) {
      if (event.key === SESSION_CHANGED) reopenWorkspace();
    }
    function verify() {
      void refreshRoles().then(next => setSession(current => current === session ? next : current)).catch(() => {});
    }
    function restored(event: PageTransitionEvent) { if (event.persisted) verify(); }
    window.addEventListener('storage', changed);
    window.addEventListener('focus', verify);
    window.addEventListener('pageshow', restored);
    return () => {
      window.removeEventListener('storage', changed);
      window.removeEventListener('focus', verify);
      window.removeEventListener('pageshow', restored);
    };
  }, [session]);

  if (session) {
    // Never start preferences or workspace effects until the account is cleared for access.
    return <SessionUpdate.Provider value={activate}>
      {session.mustChangePassword ? <SignInPanel title="设置新密码">
        <p>请为 {session.user.id} 设置新密码后再进入工作空间。</p>
        <PasswordForm firstLogin />
        <SignOut />
      </SignInPanel> : session.user.organizations?.length ? <ScopedFigures session={session} />
        : <PreferencesProvider><WebApp session={session} /></PreferencesProvider>}
    </SessionUpdate.Provider>;
  }
  if (status === 'loading') return <main className="wa-start" role="status">正在打开工作空间…</main>;
  if (status === 'error') return <main className="wa-start" role="alert">
    无法连接服务。
    <Button onClick={() => { setStatus('loading'); retry(attempt + 1); }}>重新连接</Button>
  </main>;
  return <Login expired={status === 'expired'} onSession={activate} />;
}
