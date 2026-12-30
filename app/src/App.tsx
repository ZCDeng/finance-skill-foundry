import './styles/base.css';
import { useEffect, useState, type FormEvent } from 'react';
import { PreferencesProvider } from './components/Preferences.js';
import { Button } from './components/ui/button.js';
import { Input } from './components/ui/input.js';
import { SESSION_EXPIRED, SignInRequired, webSession, type WebSession } from './lib/webBridge.js';
import { ScopedFigures } from './views/ScopedFigures.js';
import { WebApp } from './web/WebApp.js';
import './styles/sign-in.css';

export function App() {
  const [session, setSession] = useState<WebSession>();
  const [status, setStatus] = useState<'loading' | 'login' | 'ready' | 'error'>('loading');
  const [message, setMessage] = useState('');
  const [attempt, retry] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    const expired = () => {
      setSession(undefined);
      setMessage('会话已过期，请重新登录。');
      setStatus('login');
    };
    window.addEventListener(SESSION_EXPIRED, expired);
    void webSession().then(value => {
      if (!live) return;
      setSession(value);
      setStatus('ready');
    }).catch(error => {
      if (!live) return;
      if (error instanceof SignInRequired) setStatus('login');
      else setStatus('error');
    });
    return () => { live = false; window.removeEventListener(SESSION_EXPIRED, expired); };
  }, [attempt]);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem('credential') as HTMLInputElement;
    const credential = input.value.trim();
    input.value = '';
    if (!credential || busy) return;
    setBusy(true);
    setMessage('');
    try {
      setSession(await webSession(credential));
      setStatus('ready');
    } catch (error) {
      setMessage(error instanceof SignInRequired ? error.message : '登录失败，请检查连接后重试。');
    } finally {
      setBusy(false);
    }
  }

  if (status === 'ready' && session) {
    // Restricted members must not mount the general workspace or its data-loading effects.
    if (session.user.organizations?.length) return <ScopedFigures session={session}/>;
    return <PreferencesProvider><WebApp /></PreferencesProvider>;
  }
  if (status === 'loading') return <main className="wa-start" role="status">正在打开工作空间…</main>;
  if (status === 'error') return <main className="wa-start" role="alert">
    无法连接服务。
    <Button onClick={() => { setStatus('loading'); retry(attempt + 1); }}>重新连接</Button>
  </main>;

  return <main className="fnd-sign-in">
    <form onSubmit={signIn}>
      <span>FA Foundry</span>
      <h1>登录工作空间</h1>
      <label htmlFor="credential">成员凭证</label>
      <Input id="credential" name="credential" type="password" autoComplete="off" required disabled={busy}/>
      {message && <p role="alert">{message}</p>}
      <Button type="submit" disabled={busy}>{busy ? '正在登录…' : '登录'}</Button>
      <a href="/api/auth/login">使用组织账号登录</a>
    </form>
  </main>;
}
