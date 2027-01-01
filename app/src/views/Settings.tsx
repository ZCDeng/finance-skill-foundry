import { AccountSecurity } from './AccountSecurity.js';
import type { WebSession } from '../lib/webBridge.js';
import { SignOut } from '../components/SignOut.js';
import { RoleSwitcher } from '../components/RoleSwitcher.js';
import { roleName } from '../web/menu.js';
import type { Catalogue } from '../types/credentials.js';
import { useEffect, useId, useState, type FormEvent, type ReactNode } from 'react';
import { RiCheckLine, RiPaletteLine, RiSettings4Line, RiUserAddLine } from '@remixicon/react';
import { bridge, isWebBridge, type AccentPreference, type Preferences } from '../bridge.js';
import { FEATURED_ACCENTS } from '../components/boardui/theme/accent.js';
import { usePreferences } from '../components/Preferences.js';
import { ThemeSwitch } from '../components/ThemeSwitch.js';
import { Button } from '../components/ui/button.js';
import { Input } from '../components/ui/input.js';
import { NativeSelect } from '../components/ui/native-select.js';
import { Switch } from '../components/ui/switch.js';
import './settings.css';

type Person = Preferences['people'][number];
const ROLE_WORDS: Record<Person['role'], string> = { manager: '经理', analyst: '财务分析', reviewer: '复核人' };
const MAX_PEOPLE = 20;
const HEX_COLOR = /^#[0-9a-f]{6}$/i;

type ModelActions = { onWorkspace(): void; onManage?: () => void };

export function Settings({ onWorkspace, session, onManage }: ModelActions & {session?: WebSession}) {
  const api = bridge();
  const { preferences, available, set } = usePreferences();
  const [problem, setProblem] = useState('');
  const [info, setInfo] = useState<{ version: string; data_folder: string } | null>(null);
  useEffect(() => {
    if (!api?.appInfo) return;
    let live = true;
    void api.appInfo().then((answer) => { if (live && answer.ok) setInfo(answer.value); }).catch(() => {});
    return () => { live = false; };
  }, [api]);
  const change = (patch: Parameters<typeof set>[0]): Promise<boolean> => {
    setProblem('');
    return set(patch).then(() => true, (failure: unknown) => {
      setProblem(`没有保存：${failure instanceof Error ? failure.message : String(failure)}`);
      return false;
    });
  };
  return <div className="fnd-settings">
    <div className="fnd-settings__head">
      <h1 className="fnd-settings__title"><RiSettings4Line size={20} aria-hidden="true" />设置</h1>
      <p className="fnd-muted">外观和显示选项按个人保存。「本期不做」只影响对应任务。</p>
    </div>
    {!available ? <p className="fnd-settings__notice" role="note">暂时无法保存个人偏好。</p> : null}
    {problem ? <p className="fnd-settings__notice" role="alert">{problem}</p> : null}

    {session && <>
      <Section title="工作空间身份">
        <Row label={roleName[session.user.role]} note={<span className="wrap-anywhere">{session.workspaceId} · {session.user.id}</span>}>
          <RoleSwitcher user={session.user} />
        </Row>
      </Section>
      <AccountSecurity session={session} />
    </>}
    {!isWebBridge() && <Section title="使用者">
      <People available={available} people={preferences.people} current={preferences.current_person} change={change} />
    </Section>}

    <Section title="通用">
      <Row label="外观" note="跟随系统、浅色或深色。">
        <ThemeSwitch />
      </Row>
      <Row label="强调色" note="默认使用 BoardUI 蓝，也可切换 FA 琥珀金或输入自定义十六进制色值。负数暗红与警示红始终独立。">
        <AccentPicker
          value={preferences.accent ?? 'blue'}
          disabled={!available}
          onChange={(accent) => { void change({ accent }); }}
        />
      </Row>
      {!isWebBridge() && <Row label="打开应用时进入" note="总览看本月进度和待办；工作区直接进入任务和对话。">
        {(id) => <NativeSelect id={id} className="fnd-settings__select" value={preferences.start} disabled={!available}
          onChange={(event) => change({ start: event.target.value === 'workspace' ? 'workspace' : 'overview' })}>
          <option value="overview">总览</option>
          <option value="workspace">工作区</option>
        </NativeSelect>}
      </Row>}
      <Row label="本月三句话默认展开" note="在总览页与工作区摘要中默认展开显示；关掉后收成一行，点开再看。">
        {(id) => <Switch id={id} checked={preferences.brief_open} disabled={!available} onCheckedChange={(on) => change({ brief_open: on })} />}
      </Row>
    </Section>

    {session?.user.role !== 'viewer' && <ModelSettings onWorkspace={onWorkspace} onManage={onManage} />}

    <Section title="高级与排查">
      <Row label="显示技术信息" note="编号、摘要、脚本、SQL、原始结果和引擎诊断。平时用不到，排查问题时再打开；助手不受影响，照常能读。">
        {(id) => <Switch id={id} checked={preferences.technical} disabled={!available} onCheckedChange={(on) => change({ technical: on })} />}
      </Row>
    </Section>

    <Section title="数据与存储">
      <Row label="工作空间" note="任务、资料快照、计算记录和文稿保存在当前工作空间。导出的文件由浏览器下载。" />
      {isWebBridge() && <Row label="当前会话" note="退出前请先保存正在编辑的内容。"><SignOut /></Row>}
    </Section>

    <Section title="关于">
      <Row label="FA Foundry" note={info ? `版本 ${info.version}` : '可追溯的 AI 财务分析师。'} />
    </Section>
  </div>;
}

function AccentPicker({
  value,
  disabled,
  onChange,
}: {
  value: AccentPreference;
  disabled: boolean;
  onChange(next: AccentPreference): void;
}) {
  const [hexDraft, setHexDraft] = useState(HEX_COLOR.test(value) ? value : '');
  useEffect(() => {
    setHexDraft(HEX_COLOR.test(value) ? value : '');
  }, [value]);

  const commitHex = () => {
    const clean = hexDraft.trim();
    if (HEX_COLOR.test(clean)) onChange(clean.toLowerCase() as AccentPreference);
  };

  return (
    <div className="fnd-settings__accents">
      <div className="fnd-settings__swatches" role="radiogroup" aria-label="强调色预设">
        {FEATURED_ACCENTS.map((preset) => {
          const active = value === preset.id;
          return (
            <button
              key={preset.id}
              type="button"
              role="radio"
              aria-checked={active}
              aria-label={preset.label}
              title={preset.label}
              disabled={disabled}
              data-active={active ? 'true' : undefined}
              className="fnd-settings__swatch"
              style={{ backgroundColor: preset.swatch }}
              onClick={() => onChange(preset.id as AccentPreference)}
            >
              {active ? <RiCheckLine size={12} aria-hidden="true" /> : null}
            </button>
          );
        })}
      </div>
      <div className="fnd-settings__hex">
        <RiPaletteLine size={14} aria-hidden="true" />
        <Input
          aria-label="自定义强调色"
          placeholder="自定义色值"
          value={hexDraft}
          disabled={disabled}
          maxLength={7}
          className="fnd-settings__hex-input"
          onChange={(event) => {
            const next = event.target.value;
            setHexDraft(next);
            if (HEX_COLOR.test(next.trim())) onChange(next.trim().toLowerCase() as AccentPreference);
          }}
          onBlur={commitHex}
          onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); commitHex(); } }}
        />
      </div>
    </div>
  );
}

function People({ available, people, current, change }: {
  available: boolean; people: Person[]; current: string; change(patch: Partial<Preferences>): Promise<boolean>;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const signing = people.some((person) => person.id === current) ? current : '';
  const save = (person: Person) => {
    const known = people.some((row) => row.id === person.id);
    change({ people: known ? people.map((row) => (row.id === person.id ? person : row)) : [...people, person],
      ...(!known && !people.length ? { current_person: person.id } : {}) })
      .then((saved) => { if (saved) setEditing(null); });
  };
  const remove = (person: Person) => void change({ people: people.filter((row) => row.id !== person.id), ...(person.id === current ? { current_person: '' } : {}) });
  return <>
    <Row label="当前使用者" note="处置差异和复核时自动填上这个人的署名，填上后仍可改；认可看板卡和导出一页纸时记下这个署名。同一台电脑上切换使用者不要密码：这是署名，不是权限。">
      {(id) => <NativeSelect id={id} className="fnd-settings__select" value={signing} disabled={!available || !people.length}
        onChange={(event) => change({ current_person: event.target.value })}>
        <option value="">没有选（不自动署名）</option>
        {people.map((person) => <option key={person.id} value={person.id}>{`${person.name} · ${ROLE_WORDS[person.role]}`}</option>)}
      </NativeSelect>}
    </Row>
    {people.map((person) => editing === person.id
      ? <PersonForm key={person.id} person={person} onSave={save} onCancel={() => setEditing(null)} />
      : <Row key={person.id} label={person.name} note={`${ROLE_WORDS[person.role]} · 署名「${person.signature}」${person.id === signing ? ' · 当前使用者' : ''}`}>
        <Button variant="ghost" size="sm" type="button" disabled={!available || editing !== null} onClick={() => setEditing(person.id)}
          aria-label={`改「${person.name}」`}>改</Button>
        <Button variant="ghost" size="sm" type="button" disabled={!available || editing !== null} onClick={() => remove(person)}
          aria-label={`删除「${person.name}」`}>删除</Button>
      </Row>)}
    {editing === 'new' ? <PersonForm onSave={save} onCancel={() => setEditing(null)} />
      : people.length < MAX_PEOPLE ? <Row label={people.length ? '再加一个人' : '还没有使用者'} note={people.length ? undefined : '加上自己，以后署名不用每次手填。'}>
        <Button variant="outline" size="sm" type="button" disabled={!available || editing !== null} onClick={() => setEditing('new')}>
          <RiUserAddLine size={14} aria-hidden="true" />添加使用者</Button>
      </Row> : null}
  </>;
}

function PersonForm({ person, onSave, onCancel }: { person?: Person; onSave(person: Person): void; onCancel(): void }) {
  const id = useId();
  const [name, setName] = useState(person?.name ?? '');
  const [role, setRole] = useState<Person['role']>(person?.role ?? 'manager');
  const [signature, setSignature] = useState(person?.signature ?? '');
  const tidy = (text: string) => text.replace(/\s+/g, ' ').trim();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!tidy(name)) return;
    onSave({ id: person?.id ?? crypto.randomUUID().replace(/-/g, ''), name: tidy(name), role, signature: tidy(signature) || tidy(name) });
  };
  return <form className="fnd-settings__row fnd-settings__person" aria-label={person ? `改「${person.name}」` : '添加使用者'} onSubmit={submit}>
    <div className="fnd-settings__fields">
      <label htmlFor={`${id}-name`}>姓名</label>
      <Input id={`${id}-name`} value={name} maxLength={80} required onChange={(event) => setName(event.target.value)} />
      <label htmlFor={`${id}-role`}>角色</label>
      <NativeSelect id={`${id}-role`} value={role} onChange={(event) => setRole(event.target.value as Person['role'])}>
        {(Object.keys(ROLE_WORDS) as Person['role'][]).map((key) => <option key={key} value={key}>{ROLE_WORDS[key]}</option>)}
      </NativeSelect>
      <label htmlFor={`${id}-signature`}>署名</label>
      <Input id={`${id}-signature`} value={signature} maxLength={80} placeholder={tidy(name) || '和姓名一样'} onChange={(event) => setSignature(event.target.value)} />
    </div>
    <div className="fnd-settings__control">
      <Button size="sm" type="submit" disabled={!tidy(name)}>{person ? '保存' : '添加'}</Button>
      <Button variant="ghost" size="sm" type="button" onClick={onCancel}>取消</Button>
    </div>
  </form>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return <section className="fnd-settings__section" aria-labelledby={id}>
    <h2 className="fnd-settings__h" id={id}>{title}</h2>
    <div className="fnd-settings__rows">{children}</div>
  </section>;
}

function Row({ label, note, children }: { label: string; note?: ReactNode; children?: ReactNode | ((id: string) => ReactNode) }) {
  const id = useId();
  const control = typeof children === 'function' ? children(id) : children;
  return <div className="fnd-settings__row">
    <div className="fnd-settings__text">
      {typeof children === 'function' ? <label className="fnd-settings__label" htmlFor={id}>{label}</label>
        : <p className="fnd-settings__label">{label}</p>}
      {note ? <p className="fnd-settings__note">{note}</p> : null}
    </div>
    {control ? <div className="fnd-settings__control">{control}</div> : null}
  </div>;
}

export function ModelSettings({onWorkspace, onManage}: ModelActions) {
  const api = bridge();
  const [list, setList] = useState<Catalogue>();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    void api?.providersList?.().then(result => {
      if (live) result.ok ? setList(result.value) : setMessage(result.message);
    }).catch(() => { if (live) setMessage('未能读取可用模型，请稍后重试。'); });
    return () => { live = false; };
  }, [api]);
  const run = async (operation: () => Promise<void>) => {
    setBusy(true); setMessage('');
    try { await operation(); }
    catch (error) { setMessage(error instanceof Error ? error.message : '检测失败。'); }
    finally { setBusy(false); }
  };
  const hasModels = list?.providers.some(p => p.models.length > 0);
  const hint = !list ? (message ? undefined : '正在读取模型…')
    : hasModels ? '对话默认跟随工作空间的调用策略，也可以在输入框下方手动选择。'
    : onManage ? '暂无可用模型，请先添加服务商并启用模型。' : '暂无可用模型，请联系组织管理员添加服务商并启用模型。';
  return <Section title="模型与推理服务">
    <Row label="可用模型" note={hint}>
      {onManage && <Button type="button" size="sm" onClick={onManage}>管理模型服务</Button>}
    </Row>
    {list?.providers.flatMap(item => item.models.map(model => <Row key={item.id + '/' + model.modelId}
      label={model.label || model.modelId} note={item.label + (list.selected?.provider === item.id && list.selected.model === model.modelId ? ' · 默认' : '')}>
      {api?.providerPreflight && <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void run(async () => {
        const result = await api.providerPreflight!(item.id, model.modelId);
        if (!result.ok) throw new Error(result.message);
        setMessage((model.label || model.modelId) + ' 连接成功。');
      })}>检测连接</Button>}
    </Row>))}
    <Row label="财务助手" note="检测连接仅查询模型目录，不产生对话。">
      <Button type="button" size="sm" variant="outline" onClick={onWorkspace}>回到工作区</Button>
    </Row>
    {message && <p role="status" className="fnd-settings__notice">{message}</p>}
  </Section>;
}
