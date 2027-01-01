import { RiUserSharedLine } from '@remixicon/react';
import { switchRole } from '../lib/webBridge.js';
import { useAction, type Session } from '../web/api.js';
import { roleName } from '../web/menu.js';
import { Popover, PopoverTrigger } from './boardui/base/popover/popover.js';
import { Button } from './ui/button.js';

export function RoleSwitcher({ user, compact = false }: { user: Session['user']; compact?: boolean }) {
  const { perform, pending, error } = useAction();
  const options = [...new Set(user.roles)].filter(role => role !== user.role && Object.hasOwn(roleName, role));
  if (!options.length) return null;
  const current = roleName[user.role];
  return <PopoverTrigger>
    <Button type="button" variant={compact ? 'ghost' : 'outline'} size={compact ? 'sm' : 'default'}
      aria-label="切换身份" title={'切换身份，当前为' + current}>
      <RiUserSharedLine size={18} aria-hidden />
      <span>{compact ? current : '切换身份'}</span>
    </Button>
    <Popover placement="bottom end" aria-label="切换身份" dialogClassName="grid w-64 max-w-full gap-1 p-2">
      <div className="grid gap-1 px-3 py-2">
        <strong className="wrap-anywhere text-body-medium">{user.id} · {current}</strong>
        <p className="text-body-2-regular text-text-secondary">切换后，本浏览器的工作空间标签页将返回首页。请先保存修改。</p>
      </div>
      {options.map(role => <Button key={role} type="button" variant="ghost" className="h-10 justify-start"
        disabled={pending} onClick={() => void perform(() => switchRole(role))}>
        切换为{roleName[role]}
      </Button>)}
      {pending && <p className="px-3" role="status">正在切换身份…</p>}
      {error && <p className="wrap-anywhere px-3 text-[var(--fnd-warning)]" role="alert">{error}</p>}
    </Popover>
  </PopoverTrigger>;
}
