import { useId, useState, type FormEvent, type KeyboardEvent } from 'react';
import { passwordLogin, webSession, type WebSession } from '../lib/webBridge.js';
import { request, useAction, useRead } from '../web/api.js';
import { CdIcon } from './CadenceIcons.js';

export type AuthOptions = { password: boolean; credential: boolean; oidc: boolean };

export type WorkspaceSignInFormProps = {
  expired: boolean;
  onSession(session: WebSession): void;
  session?: WebSession;
  onEnterWorkspace?(): void;
  planHint?: string | null;
};

/**
 * Live FA Foundry authentication form connected to /api/auth/options,
 * /api/auth/password, /api/auth/login (OIDC), and Bearer credential sign-in.
 * Preserves exact accessible labels, security password-clearing, and alert semantics.
 */
export function WorkspaceSignInForm({
  expired,
  onSession,
  session,
  onEnterWorkspace,
  planHint,
}: WorkspaceSignInFormProps) {
  const [revision, retry] = useState(0);
  const { data, error } = useRead(
    session ? undefined : 'login',
    () => request<AuthOptions>('/api/auth/options'),
    revision,
  );
  const { perform, pending, error: failure } = useAction();
  const [attempted, setAttempted] = useState(false);
  const [credentialOpen, setCredentialOpen] = useState(false);
  const credPanelId = useId();

  if (session) {
    return (
      <div className="cd-login-stack">
        <div className="cd-success" role="status">
          <span className="ic">
            <CdIcon name="check" />
          </span>
          <div>
            <b>已登录为 {session.user.id}</b>
            <p>当前工作空间：{session.workspaceId}。您可以直接返回继续分析、复核或查看报表。</p>
          </div>
        </div>
        {onEnterWorkspace && (
          <button
            type="button"
            className="cd-btn cd-btn-primary cd-btn-lg"
            onClick={onEnterWorkspace}
          >
            进入工作空间
            <CdIcon name="arrow-right" className="cd-i-arr" />
          </button>
        )}
      </div>
    );
  }

  function guardImeEnter(event: KeyboardEvent<HTMLFormElement>) {
    if (event.key === 'Enter' && (event.nativeEvent.isComposing || event.keyCode === 229)) {
      event.preventDefault();
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const credential = values.get('credential');
    const login = String(credential ?? values.get('login')).trim();
    const password = String(values.get('password') ?? '');
    const secret = form.elements.namedItem(
      credential === null ? 'password' : 'credential',
    ) as HTMLInputElement | null;
    if (secret) secret.value = '';
    setAttempted(true);
    void perform(async () => {
      if (!login) throw new Error(credential === null ? '请输入用户名或邮箱。' : '请输入成员凭证。');
      onSession(await (credential === null ? passwordLogin(login, password) : webSession(login)));
    });
  }

  return (
    <div className="cd-login-stack">
      {expired && !attempted && (
        <p role="alert" className="cd-auth-alert">
          <CdIcon name="alert" />
          <span>会话已过期，请重新登录。</span>
        </p>
      )}
      {planHint && <p className="cd-hint">{planHint}</p>}
      {error ? (
        <>
          <p role="alert" className="cd-auth-alert">
            <CdIcon name="alert" />
            <span>暂时无法获取登录方式，请检查连接后重试。</span>
          </p>
          <button
            type="button"
            className="cd-btn cd-btn-ghost"
            onClick={() => retry((value) => value + 1)}
          >
            重试
          </button>
        </>
      ) : !data ? (
        <p role="status" className="cd-small">
          正在获取登录方式…
        </p>
      ) : (
        <>
          {data.password && (
            <form onSubmit={submit} onKeyDown={guardImeEnter}>
              <label className="cd-fld">
                <span>用户名或邮箱</span>
                <input
                  className="cd-input"
                  name="login"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  placeholder="name@company.com 或用户名"
                  required
                  disabled={pending}
                />
              </label>
              <label className="cd-fld">
                <span>密码</span>
                <input
                  className="cd-input"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  placeholder="请输入账号密码"
                  required
                  disabled={pending}
                />
              </label>
              <button
                type="submit"
                className={`cd-btn cd-btn-primary cd-btn-lg${pending ? ' is-loading' : ''}`}
                disabled={pending}
              >
                {pending ? '正在登录…' : '登录'}
              </button>
            </form>
          )}
          {data.oidc && (
            <a className="cd-btn cd-btn-ghost cd-btn-lg" href="/api/auth/login">
              <CdIcon name="key" />
              使用组织账号登录
            </a>
          )}
          {data.credential && (
            <div className="cd-auth-alt">
              <button
                type="button"
                className="cd-btn cd-btn-ghost cd-btn-sm cd-auth-alt-btn"
                aria-expanded={credentialOpen}
                aria-controls={credPanelId}
                disabled={pending}
                onClick={() => setCredentialOpen((open) => !open)}
              >
                <span>使用成员凭证登录</span>
                <CdIcon name="chev-down" />
              </button>
              {credentialOpen && (
                <div id={credPanelId}>
                  <form onSubmit={submit} onKeyDown={guardImeEnter}>
                    <label className="cd-fld">
                      <span>成员凭证</span>
                      <input
                        className="cd-input"
                        name="credential"
                        type="password"
                        autoComplete="off"
                        placeholder="粘贴管理员签发的成员凭证"
                        required
                        disabled={pending}
                      />
                    </label>
                    <button
                      type="submit"
                      className={`cd-btn cd-btn-muted${pending ? ' is-loading' : ''}`}
                      disabled={pending}
                    >
                      凭证登录
                    </button>
                  </form>
                </div>
              )}
            </div>
          )}
          {!data.password && !data.credential && !data.oidc && (
            <p role="alert" className="cd-auth-alert">
              <CdIcon name="alert" />
              <span>暂无可用的登录方式，请联系管理员。</span>
            </p>
          )}
          {failure && (
            <p role="alert" className="cd-auth-alert">
              <CdIcon name="alert" />
              <span>{failure}</span>
            </p>
          )}
        </>
      )}
    </div>
  );
}
