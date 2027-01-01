import { useContext, useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { RiFileCopyLine, RiUserAddLine } from '@remixicon/react';
import { Checkbox } from '../components/boardui/base/checkbox/checkbox.js';
import {
  AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle,
} from '../components/ui/alert-dialog.js';
import { Badge } from '../components/ui/badge.js';
import { Button } from '../components/ui/button.js';
import { Input } from '../components/ui/input.js';
import { NativeSelect } from '../components/ui/native-select.js';
import { refreshRoles, webWrite } from '../lib/webBridge.js';
import { useAction, type Session } from '../web/api.js';
import { useGuidance } from '../web/guidance/contract.js';
import { roleName, type Role } from '../web/menu.js';
import { SessionUpdate } from './AccountSecurity.js';

export type Member = {
  id: string; role: Role; roles?: Role[]; organizations: string[]; email?: string; disabled?: boolean;
  passwordEnabled?: boolean; mustChangePassword?: boolean; oidc?: boolean;
};
type Temporary = { temporaryPassword: string };
type Issued = Temporary & { id: string };
type Issue = (result: Issued) => void;
const accounts = '/api/admin/accounts';

const roles = Object.keys(roleName) as Role[];

function Permissions({ member, self, disabled, children, target }: {
  member?: Member; self?: boolean; disabled?: boolean; children?: ReactNode; target?: string;
}) {
  const [primary, setPrimary] = useState<Role>(member?.role ?? 'viewer');
  const [extra, setExtra] = useState(() => member?.roles?.filter(role => role !== member.role) ?? []);
  return <>
    <div className="wa-form">
      {children}
      <label>工作空间角色（主角色）<NativeSelect name="role" disabled={self || disabled} value={primary}
        onChange={event => {
          const next = event.target.value as Role;
          setPrimary(next);
          setExtra(extra.filter(role => role !== next));
        }}>
        {roles.map(role => <option key={role} value={role}>{roleName[role]}</option>)}
      </NativeSelect></label>
      <label>可见组织（留空可查看全部）<Input name="organizations" disabled={self || disabled}
        defaultValue={member?.organizations.join('、')} placeholder="用顿号分隔组织编号" /></label>
    </div>
    <fieldset className="m-0 min-w-0 border-0 p-0" data-guide-target={target}>
      <legend className="p-0 text-body-2-regular text-text-secondary">兼任角色（可多选）</legend>
      <div className="flex flex-wrap gap-x-5 gap-y-1">
        {roles.filter(role => role !== primary).map(role =>
          <Checkbox key={role} className="min-h-9" name="roles" value={role}
            isDisabled={disabled || (self && role === 'admin')} isSelected={extra.includes(role)}
            onChange={checked => setExtra(checked ? [...extra, role] : extra.filter(item => item !== role))}>
            {roleName[role]}
          </Checkbox>)}
      </div>
    </fieldset>
  </>;
}

function permissions(fields: FormData, self?: Member) {
  const role = self?.role ?? String(fields.get('role'));
  const roles = [...new Set([role, ...(self?.roles?.includes('admin') ? ['admin'] : []), ...fields.getAll('roles')])];
  return {
    role, roles,
    ...(!self && { organizations: String(fields.get('organizations')).split(/[,，、]/).map(value => value.trim()).filter(Boolean) }),
  };
}

function CreateAccount({ issue, close }: { issue: Issue; close(): void }) {
  const { perform, pending, error } = useAction();
  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const id = String(fields.get('id')).trim();
    void perform(async () => {
      if (!/^[A-Za-z0-9_-]{1,80}$/.test(id)) throw new Error('用户名须为 1 至 80 个英文字母、数字、下划线或短横线。');
      const account = { id, email: String(fields.get('email')).trim(), ...permissions(fields) };
      const result = await webWrite<Temporary>(accounts, 'POST', account);
      issue({ id, ...result });
      close();
    });
  }
  return <form className="wa-card wa-stack" onSubmit={create} aria-label="创建成员">
    <h2>创建成员</h2>
    <Permissions disabled={pending}>
      <label>用户名<Input name="id" required maxLength={80} autoComplete="off" spellCheck={false}
        placeholder="英文字母、数字、下划线或短横线" /></label>
      <label>邮箱（可选）<Input name="email" type="email" maxLength={254} autoComplete="off" /></label>
    </Permissions>
    <p>创建后将显示一次临时密码。请单独交给本人，首次登录时须修改密码。</p>
    {error && <div role="alert">{error}</div>}
    <div className="flex gap-2">
      <Button type="submit" disabled={pending}>创建并生成临时密码</Button>
      <Button type="button" variant="outline" disabled={pending} onClick={close}>取消</Button>
    </div>
  </form>;
}

function ShowPassword({ issued, close }: { issued: Issued; close(): void }) {
  const { perform, pending, error, notice } = useAction();
  const copy = () => perform(async () => {
    try { await navigator.clipboard.writeText(issued.temporaryPassword); }
    catch { throw new Error('无法访问剪贴板，请选中上方密码手动复制。'); }
  }, '已复制临时密码。');
  return <AlertDialog open onOpenChange={open => { if (!open) close(); }}>
    <AlertDialogContent className="overflow-y-auto">
      <AlertDialogTitle>临时密码</AlertDialogTitle>
      <AlertDialogDescription className="wrap-anywhere">
        请将密码单独交给 {issued.id}。关闭后无法再次查看，首次登录时须修改。
      </AlertDialogDescription>
      <code className="select-all wrap-anywhere rounded-lg bg-background-secondary-default p-4 font-mono text-lg">
        {issued.temporaryPassword}
      </code>
      {(error || notice) && <p role={error ? 'alert' : 'status'}>{error || notice}</p>}
      <AlertDialogFooter>
        <Button variant="outline" onClick={close}>关闭</Button>
        <Button disabled={pending} onClick={copy}><RiFileCopyLine size={16} aria-hidden />复制临时密码</Button>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>;
}

function canEditSelf(member: Member) {
  return !member.organizations.length && (member.role === 'admin' || member.roles?.includes('admin'));
}

function MemberRow({ member, session, refresh, issue, target }: {
  member: Member; session: Session; refresh(): void; issue: Issue; target?: string;
}) {
  const self = session.user.id === member.id;
  const allowed = !self || canEditSelf(member);
  const update = useContext(SessionUpdate);
  const [confirm, setConfirm] = useState<'reset' | 'disable'>();
  const { perform, pending, error, notice } = useAction();
  const path = accounts + '/' + encodeURIComponent(member.id);
  const changeStatus = () => perform(async () => {
    await webWrite(path + '/status', 'POST', { disabled: !member.disabled });
    refresh();
  }, member.disabled ? '成员已启用。' : '成员已禁用。');
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!allowed) return;
    const fields = new FormData(event.currentTarget);
    void perform(async () => {
      await webWrite('/api/admin/members/' + encodeURIComponent(member.id), 'POST', permissions(fields, self ? member : undefined));
      if (self) update(await refreshRoles());
      refresh();
    }, self ? '已保存兼任角色，当前身份不变。' : '已保存权限，成员需重新登录。');
  }
  function accept() {
    if (confirm === 'reset') {
      void perform(async () => {
        const result = await webWrite<Temporary>(path + '/reset', 'POST');
        issue({ id: member.id, ...result });
      });
    } else void changeStatus();
    setConfirm(undefined);
  }
  return <section className="wa-card wa-stack wrap-anywhere" aria-label={member.id}>
    <div className="wa-split">
      <div className="flex flex-wrap items-center gap-2">
        <h3>{member.id}</h3>
        {self && <Badge variant="secondary">本人</Badge>}
        {member.disabled && <Badge variant="destructive">已禁用</Badge>}
        {member.mustChangePassword && <Badge>待修改密码</Badge>}
        <span className="text-text-secondary">{member.oidc ? '组织账号' : member.passwordEnabled ? '密码登录' : '成员凭证'}</span>
      </div>
      {member.email && <span>{member.email}</span>}
    </div>
    <form className="wa-stack" onSubmit={save}>
      <Permissions key={JSON.stringify([member.role, member.roles, member.organizations])}
        member={member} self={self} disabled={!allowed || pending} target={self && !pending ? target : undefined} />
      {allowed && <div className="wa-split">
        <Button type="submit" variant="outline" disabled={pending}>{self ? '保存兼任角色' : '保存权限'}</Button>
        {!self && <div className="flex flex-wrap gap-2">
          {!member.oidc && <Button type="button" variant="ghost" disabled={pending}
            onClick={() => setConfirm('reset')}>重置密码</Button>}
          <Button type="button" variant={member.disabled ? 'outline' : 'destructive'} disabled={pending}
            onClick={() => member.disabled ? changeStatus() : setConfirm('disable')}>{member.disabled ? '启用' : '禁用'}</Button>
        </div>}
      </div>}
    </form>
    {(notice || error) && <p role={error ? 'alert' : 'status'}>{error || notice}</p>}
    {confirm && <AlertDialog open onOpenChange={open => { if (!open) setConfirm(undefined); }}>
      <AlertDialogContent>
        <AlertDialogTitle>{confirm === 'reset' ? '重置密码' : '禁用成员'}</AlertDialogTitle>
        <AlertDialogDescription className="wrap-anywhere">
          {member.id} 将在所有设备退出登录。{confirm === 'reset' ? '请将新生成的临时密码单独交给本人。' : '重新启用前，该成员无法登录。'}
        </AlertDialogDescription>
        <AlertDialogFooter>
          <Button variant="outline" onClick={() => setConfirm(undefined)}>取消</Button>
          <Button variant="danger" onClick={accept}>{confirm === 'reset' ? '确认重置' : '确认禁用'}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>}
  </section>;
}

export function Members({ members, session, refresh }: { members: Member[]; session: Session; refresh(): void }) {
  const [creating, setCreating] = useState(false);
  const [issued, setIssued] = useState<Issued>();
  const { step, reject } = useGuidance() ?? {};
  const authorized = session.user.role === 'admin' && !session.user.organizations?.length;
  const guide = step?.kind === 'admin' && step.page === 'admin' ? step : undefined;
  const self = guide && members.filter(member => member.id === session.user.id);
  const reason = !authorized ? '需要组织管理员权限。'
    : guide && Object.keys(guide.params).length ? '仅支持检查本人授权。'
    : self && self.length !== 1 ? '无法唯一定位本人账号，请刷新成员列表。'
    : self && (self[0].disabled || !canEditSelf(self[0])) ? '本人授权已变更，请重新核对当前身份。'
    : issued ? '请先关闭临时密码对话框。' : undefined;
  useEffect(() => {
    if (guide && reason) reject?.(guide.id, reason);
  }, [guide, reason, reject]);
  if (!authorized) return <p role="alert">需要组织管理员权限。</p>;
  return <div className="wa-stack">
    <div className="wa-split">
      <span>共 {members.length} 位成员。登录时使用主角色，切换身份后只使用所选角色的权限。</span>
      {!creating && <Button onClick={() => setCreating(true)}><RiUserAddLine size={16} aria-hidden />创建成员</Button>}
    </div>
    {creating && <CreateAccount issue={setIssued} close={() => setCreating(false)} />}
    {issued && <ShowPassword issued={issued} close={() => { setIssued(undefined); refresh(); }} />}
    {members.map(member => <MemberRow key={member.id} member={member}
      target={reason ? undefined : guide?.id}
      session={session} refresh={refresh} issue={setIssued} />)}
  </div>;
}
