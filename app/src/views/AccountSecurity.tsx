import { createContext, useContext, useId, useState, type FormEvent } from 'react';
import { RiComputerLine, RiLockPasswordLine } from '@remixicon/react';
import { Badge } from '../components/ui/badge.js';
import { Button } from '../components/ui/button.js';
import { Input } from '../components/ui/input.js';
import { changePassword, webRead, webWrite, type WebSession } from '../lib/webBridge.js';
import { useAction, useRead } from '../web/api.js';
import './settings.css';

export const SessionUpdate = createContext<(value: WebSession) => void>(() => {});

export function PasswordForm({ firstLogin = false, onDone }: { firstLogin?: boolean; onDone?(): void }) {
  const update = useContext(SessionUpdate);
  const { pending, perform, error } = useAction();
  const hint = useId();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const current = String(fields.get('currentPassword'));
    const next = String(fields.get('newPassword'));
    void perform(async () => {
      const length = Array.from(next).length;
      if (length < 15 || length > 128 || !next.trim()) throw new Error('新密码须为 15 至 128 个字符，不能全为空格。');
      if (current.normalize() === next.normalize()) throw new Error('新密码不能与原密码相同。');
      if (fields.get('confirm') !== next) throw new Error('两次输入的新密码不一致。');
      const session = await changePassword(current, next);
      form.reset();
      update(session);
      onDone?.();
    });
  }
  return <form onSubmit={submit} className="fnd-password-form">
    <label>{firstLogin ? '临时密码' : '当前密码'}
      <Input name="currentPassword" type="password" autoComplete="current-password" required disabled={pending} />
    </label>
    <label>新密码
      <Input name="newPassword" type="password" autoComplete="new-password" aria-describedby={hint} required disabled={pending} />
    </label>
    <p id={hint}>使用 15 至 128 个字符，不能全为空格，也不能与原密码相同。</p>
    <label>确认新密码
      <Input name="confirm" type="password" autoComplete="new-password" required disabled={pending} />
    </label>
    {error && <p role="alert">{error}</p>}
    <Button type="submit" size="lg" disabled={pending}>{pending ? '正在保存…' : firstLogin ? '保存并登录' : '保存新密码'}</Button>
  </form>;
}

type Device = { id: string; current: boolean; agent: string; created: number; expires: number };
const devicesPath = '/api/account/devices';
const time = (seconds: number) => new Date(seconds * 1000).toLocaleString('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
});

function deviceName(agent: string) {
  const browser = /Edg(A|iOS)?\//.test(agent) ? 'Edge' : /OPR\//.test(agent) ? 'Opera'
    : /Firefox|FxiOS/.test(agent) ? 'Firefox' : /Chrome|CriOS/.test(agent) ? 'Chrome'
    : /Safari/.test(agent) ? 'Safari' : '';
  const system = ['iPhone', 'iPad', 'Android', 'Windows', 'Macintosh', 'Linux'].find(name => agent.includes(name));
  return browser ? [browser, system === 'Macintosh' ? 'macOS' : system].filter(Boolean).join(' · ') : agent || '未知设备';
}

function Devices({ revision }: { revision: number }) {
  const [attempt, setAttempt] = useState(0);
  const refresh = () => setAttempt(value => value + 1);
  const list = useRead('devices-' + revision + '-' + attempt, () => webRead<{ devices: Device[] }>(devicesPath));
  const { perform, pending, error, notice } = useAction();
  function revoke(device?: Device) {
    void perform(async () => {
      await webWrite(device ? devicesPath + '/' + encodeURIComponent(device.id) : devicesPath, 'DELETE');
      refresh();
    }, device ? '该设备已退出登录。' : '其他设备已全部退出登录。');
  }
  const devices = list.data?.devices;
  return <>
    <div className="fnd-account__row">
      <h3><RiComputerLine size={18} aria-hidden />登录设备</h3>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="ghost" disabled={pending || (!list.error && !devices)} onClick={refresh}>刷新</Button>
        <Button size="sm" variant="outline" disabled={pending || !devices?.some(item => !item.current)}
          onClick={() => revoke()}>退出其他设备</Button>
      </div>
    </div>
    {list.error || error ? <p className="fnd-settings__notice" role="alert">{list.error || error}</p>
      : notice && <p className="px-5 pb-3" role="status">{notice}</p>}
    {!devices && !list.error && <p className="px-5 pb-4" role="status">正在读取登录设备…</p>}
    {devices?.length === 0 && <p className="px-5 pb-4">暂无登录设备。</p>}
    {devices?.map(device => <div className="fnd-account__row" key={device.id}>
      <div className="min-w-0 flex-1">
        <div className="fnd-account__agent" title={device.agent}>{deviceName(device.agent)}</div>
        <p className="fnd-settings__note flex flex-wrap gap-x-4">
          <span>登录于 {time(device.created)}</span><span>到期于 {time(device.expires)}</span>
        </p>
      </div>
      {device.current ? <Badge variant="secondary">当前设备</Badge>
        : <Button variant="outline" size="sm" disabled={pending} onClick={() => revoke(device)}>退出此设备</Button>}
    </div>)}
  </>;
}

export function AccountSecurity({ session }: { session: WebSession }) {
  const [editing, setEditing] = useState(false);
  const [revision, refresh] = useState(0);
  return <section className="fnd-settings__section" aria-label="账号与安全">
    <h2 className="fnd-settings__h">账号与安全</h2>
    <div className="fnd-settings__rows">
      {session.passwordEnabled && <>
        <div className="fnd-account__row">
          <h3><RiLockPasswordLine size={18} aria-hidden />登录密码</h3>
          <Button variant="outline" size="sm" aria-expanded={editing}
            onClick={() => setEditing(value => !value)}>{editing ? '收起' : '修改密码'}</Button>
        </div>
        {editing ? <PasswordForm onDone={() => { setEditing(false); refresh(value => value + 1); }} />
          : revision > 0 && <p className="px-5 pb-4" role="status">密码已修改。</p>}
      </>}
      <Devices revision={revision} />
    </div>
  </section>;
}
