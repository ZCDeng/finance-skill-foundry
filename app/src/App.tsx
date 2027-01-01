import './styles/base.css';
import { useEffect, useState, type ReactNode } from 'react';
import { PreferencesProvider } from './components/Preferences.js';
import { SignOut } from './components/SignOut.js';
import { Button } from './components/ui/button.js';
import { CadenceLanding } from './landing/CadenceLanding.js';
import {
  SESSION_CHANGED, SESSION_EXPIRED, SignInRequired, refreshRoles, reopenWorkspace, webSession, type WebSession,
} from './lib/webBridge.js';
import { PasswordForm, SessionUpdate } from './views/AccountSecurity.js';
import { ScopedFigures } from './views/ScopedFigures.js';
import { scopeWorkingCopies } from './views/analysis/workingCopy.js';
import { WebApp } from './web/WebApp.js';
import './styles/sign-in.css';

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

function isLandingPreviewPath() {
  try {
    return typeof window !== 'undefined' && window.location.pathname === '/landing';
  } catch {
    return false;
  }
}

export function App() {
  const [session, setSession] = useState<WebSession>();
  const [landingPreview, setLandingPreview] = useState(isLandingPreviewPath);
  function exitLandingPreview(replace = true) {
    if (isLandingPreviewPath()) {
      try {
        if (replace) history.replaceState(null, '', '/');
        else history.pushState(null, '', '/');
      } catch {}
    }
    setLandingPreview(false);
  }
  function activate(value: WebSession, options?: { fromLogin?: boolean }) {
    scopeWorkingCopies(value);
    setSession(value);
    if (value.mustChangePassword || options?.fromLogin) exitLandingPreview(true);
  }
  const [status, setStatus] = useState<'loading' | 'login' | 'expired' | 'error'>('loading');
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const onPop = () => setLandingPreview(isLandingPreviewPath());
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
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
    if (landingPreview && !session.mustChangePassword) {
      return <CadenceLanding
        expired={false}
        session={session}
        onSession={(next) => activate(next, { fromLogin: true })}
        onEnterWorkspace={() => exitLandingPreview(false)}
      />;
    }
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
  return <CadenceLanding expired={status === 'expired'} onSession={(next) => activate(next, { fromLogin: true })} />;
}
