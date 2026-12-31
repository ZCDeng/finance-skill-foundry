import { useState, type FormEvent } from 'react';
import { RiFileCopyLine, RiUserAddLine } from '@remixicon/react';
import {
  AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle,
} from '../components/ui/alert-dialog.js';
import { Badge } from '../components/ui/badge.js';
import { Button } from '../components/ui/button.js';
import { Input } from '../components/ui/input.js';
import { NativeSelect } from '../components/ui/native-select.js';
import { webWrite } from '../lib/webBridge.js';
import { useAction, type Session } from '../web/api.js';
import { roleName, type Role } from '../web/menu.js';

export type Member = {
  id: string; role: Role; organizations: string[]; email?: string; disabled?: boolean;
  passwordEnabled?: boolean; mustChangePassword?: boolean; oidc?: boolean;
};
type Temporary = { temporaryPassword: string };
type Issued = Temporary & { id: string };
type Issue = (result: Issued) => void;
const accounts = '/api/admin/accounts';

function Permissions({ member, disabled }: { member?: Member; disabled?: boolean }) {
  return <>
    <label>工作空间角色<NativeSelect name="role" disabled={disabled} defaultValue={member?.role ?? 'viewer'}>
      {Object.entries(roleName).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
    </NativeSelect></label>
    <label>可见组织（留空可查看全部）<Input name="organizations" disabled={disabled}
      defaultValue={member?.organizations.join('、')} placeholder="用顿号分隔组织编号" /></label>
  </>;
}

function permissions(fields: FormData) {
  return {
    role: String(fields.get('role')),
    organizations: String(fields.get('organizations')).split(/[,，、]/).map(value => value.trim()).filter(Boolean),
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
    <div className="wa-form">
      <label>用户名<Input name="id" required maxLength={80} autoComplete="off" spellCheck={false}
        placeholder="英文字母、数字、下划线或短横线" /></label>
      <label>邮箱（可选）<Input name="email" type="email" maxLength={254} autoComplete="off" /></label>
      <Permissions />
    </div>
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

function MemberRow({ member, self, refresh, issue }: {
  member: Member; self: boolean; refresh(): void; issue: Issue;
}) {
  const [confirm, setConfirm] = useState<'reset' | 'disable'>();
  const { perform, pending, error, notice } = useAction();
  const path = accounts + '/' + encodeURIComponent(member.id);
  const changeStatus = () => perform(async () => {
    await webWrite(path + '/status', 'POST', { disabled: !member.disabled });
    refresh();
  }, member.disabled ? '成员已启用。' : '成员已禁用。');
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    void perform(async () => {
      await webWrite('/api/admin/members/' + encodeURIComponent(member.id), 'POST', permissions(fields));
      refresh();
    }, '已保存权限，成员需重新登录。');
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
  return <section className="wa-card wa-stack" aria-label={member.id}>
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
      <div className="wa-form">
        <Permissions member={member} disabled={self || pending} />
      </div>
      {!self && <div className="wa-split">
        <Button type="submit" variant="outline" disabled={pending}>保存权限</Button>
        <div className="flex flex-wrap gap-2">
          {!member.oidc && <Button type="button" variant="ghost" disabled={pending}
            onClick={() => setConfirm('reset')}>重置密码</Button>}
          <Button type="button" variant={member.disabled ? 'outline' : 'destructive'} disabled={pending}
            onClick={() => member.disabled ? changeStatus() : setConfirm('disable')}>{member.disabled ? '启用' : '禁用'}</Button>
        </div>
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
  return <div className="wa-stack">
    <div className="wa-split">
      <span>共 {members.length} 位成员</span>
      {!creating && <Button onClick={() => setCreating(true)}><RiUserAddLine size={16} aria-hidden />创建成员</Button>}
    </div>
    {creating && <CreateAccount issue={setIssued} close={() => setCreating(false)} />}
    {issued && <ShowPassword issued={issued} close={() => { setIssued(undefined); refresh(); }} />}
    {members.map(member => <MemberRow key={member.id} member={member}
      self={session.user.id === member.id} refresh={refresh} issue={setIssued} />)}
  </div>;
}
