import type { Catalogue, ModelOption, Provider, ProviderInput } from '../../electron/credentials.js';
import { useEffect, useId, useState, type FormEvent, type ReactNode } from 'react';
import { RiCheckLine, RiFolderOpenLine, RiPaletteLine, RiSettings4Line, RiUserAddLine } from '@remixicon/react';
import { bridge, type AccentPreference, type Preferences } from '../bridge.js';
import { FEATURED_ACCENTS } from '../components/boardui/theme/accent.js';
import { usePreferences } from '../components/Preferences.js';
import { DisclosureSummary } from '../components/Disclosure.js';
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

export function Settings({ onWorkspace }: { onWorkspace(): void }) {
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
  const reveal = () => {
    setProblem('');
    void api?.appRevealData?.().then((answer) => { if (!answer.ok) setProblem(`打不开数据目录：${answer.message}`); })
      .catch((failure: unknown) => setProblem(`打不开数据目录：${failure instanceof Error ? failure.message : String(failure)}`));
  };

  return <div className="fnd-settings">
    <div className="fnd-settings__head">
      <h1 className="fnd-settings__title"><RiSettings4Line size={20} aria-hidden="true" />设置</h1>
      <p className="fnd-muted">这些选择只在这台电脑上生效。</p>
    </div>
    {!available ? <p className="fnd-settings__notice" role="note">当前安装版还不能保存设置，更新后即可使用。</p> : null}
    {problem ? <p className="fnd-settings__notice" role="alert">{problem}</p> : null}

    <Section title="使用者">
      <People available={available} people={preferences.people} current={preferences.current_person} change={change} />
    </Section>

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
      <Row label="打开应用时进入" note="总览看本月进度和待办；工作区直接进入任务和对话。">
        {(id) => <NativeSelect id={id} className="fnd-settings__select" value={preferences.start} disabled={!available}
          onChange={(event) => change({ start: event.target.value === 'workspace' ? 'workspace' : 'overview' })}>
          <option value="overview">总览</option>
          <option value="workspace">工作区</option>
        </NativeSelect>}
      </Row>
      <Row label="本月三句话默认展开" note="在总览页与工作区摘要中默认展开显示；关掉后收成一行，点开再看。">
        {(id) => <Switch id={id} checked={preferences.brief_open} disabled={!available} onCheckedChange={(on) => change({ brief_open: on })} />}
      </Row>
    </Section>

    <ModelSettings onWorkspace={onWorkspace} />

    <Section title="高级与排查">
      <Row label="显示技术信息" note="编号、摘要、脚本、SQL、原始结果和引擎诊断。平时用不到，排查问题时再打开；助手不受影响，照常能读。">
        {(id) => <Switch id={id} checked={preferences.technical} disabled={!available} onCheckedChange={(on) => change({ technical: on })} />}
      </Row>
      <Row label="显示旧版工具与数据台" note="在工作区任务栏与快捷命令中显示「数据台」与「任务记录与旧版流程」。若存在旧版流程任务会自动显示。">
        {(id) => <Switch id={id} checked={Boolean(preferences.legacy_tools)} disabled={!available} onCheckedChange={(on) => change({ legacy_tools: on })} />}
      </Row>
    </Section>

    <Section title="数据与存储">
      <Row label="数据目录" note={info ? <span className="fnd-settings__path">{info.data_folder}</span> : '任务、资料快照、计算记录和文稿都存在这里，只在这台电脑上。'}>
        {api?.appRevealData ? <Button variant="outline" size="sm" type="button" onClick={reveal}>
          <RiFolderOpenLine size={14} aria-hidden="true" />在访达中显示</Button> : null}
      </Row>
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

const labels: Record<Provider['type'], string> = {
  dashscope: '阿里云百炼', deepseek: 'DeepSeek', openai: 'OpenAI', anthropic: 'Anthropic',
  gemini: 'Gemini', zhipu: '智谱 GLM', moonshot: '月之暗面 Kimi', minimax: 'MiniMax',
  ollama: 'Ollama', openai_compatible: 'OpenAI 兼容接口', polystrata_local: 'PolyStrata',
};

function blank(type: Provider['type']): ProviderInput {
  const local = ['ollama', 'polystrata_local'].includes(type);
  return {id: '', type, label: labels[type], authMode: local ? 'none' : 'api_key',
    baseUrl: type === 'ollama' ? 'http://127.0.0.1:11434' : local ? 'http://127.0.0.1:8080/v1' : '',
    models: [{modelId: '', label: '', contextWindow: 65536, supportsThinking: false}], compat: {}};
}

function ModelSettings({onWorkspace}: {onWorkspace(): void}) {
  const api = bridge();
  const [list, setList] = useState<Catalogue>({providers: []});
  const [edit, setEdit] = useState<ProviderInput | null>(null);
  const [headers, setHeaders] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [remove, setRemove] = useState('');
  const [found, setFound] = useState<string[]>([]);
  const [modelIndex, setModelIndex] = useState(0);
  useEffect(() => {
    let live = true;
    void api?.providersList?.().then(result => {
      if (live) result.ok ? setList(result.value) : setMessage(result.message);
    });
    return () => { live = false; };
  }, [api]);
  const start = (row: ProviderInput | null) => {
    setMessage(''); setHeaders(''); setFound([]); setRemove('');
    setModelIndex(Math.max(0, row?.models.findIndex(m => m.modelId === list.selected?.model) ?? 0));
    setEdit(row);
  };
  const change = (patch: Partial<ProviderInput>) => edit && setEdit({...edit, ...patch});
  const run = async (operation: () => Promise<void>) => {
    setBusy(true); setMessage('');
    try { await operation(); }
    catch (error) { setMessage(error instanceof Error ? error.message : '检测失败。'); }
    finally { setBusy(false); }
  };
  const save = async () => {
    if (!edit || !api?.providerSave) return;
    let extra;
    if (headers.trim()) {
      try { extra = JSON.parse(headers); } catch { throw new Error('请求头请填写 JSON 对象。'); }
      if (!extra || Array.isArray(extra) || typeof extra !== 'object') throw new Error('请求头请填写 JSON 对象。');
    }
    const answer = await api.providerSave({...edit, apiKey: edit.apiKey || undefined, headers: extra,
      defaultModel: edit.models[modelIndex]?.modelId});
    if (!answer.ok) throw new Error(answer.message);
    setList(answer.value); start(null); setMessage('已保存并设为默认模型。');
  };
  const probe = async (discover: boolean) => {
    if (!edit || !api?.providerPreflight) return;
    const draft = {...edit, apiKey: edit.apiKey || undefined, headers: headers.trim() ? JSON.parse(headers) : undefined};
    const answer = await api.providerPreflight(draft, discover ? '' : edit.models[modelIndex].modelId);
    if (!answer.ok) throw new Error(answer.message);
    const {models, contextWindow} = answer.value;
    if (discover) {
      setFound(models);
      setMessage(models.length ? '选择模型 ID 或手动输入。' : '服务未返回列表，请手动输入模型 ID。');
    } else {
      const size = contextWindow ?? edit.models[modelIndex].contextWindow;
      setMessage(`连接成功 · ${size.toLocaleString()} tokens · ${size >= 65536 ? '完整分析' : size >= 32768 ? '按阶段分组' : '仅月结和追问'}`);
    }
  };
  const row = edit?.models[modelIndex];
  const update = (patch: Partial<ModelOption>) => edit && change({models: edit.models.map((m, i) => i === modelIndex ? {...m, ...patch} : m)});
  return <Section title="模型与推理服务">
    {list.migrationPending && <p role="status" className="fnd-settings__notice">
      旧模型配置尚未导入，原文件已保留。请检查钥匙串和配置文件后重启，也可以先添加免密钥服务。
    </p>}
    {list.providers.map(item => <Row key={item.id} label={item.label}
      note={item.models.map(m => (item.id === list.selected?.provider && m.modelId === list.selected.model ? '默认 · ' : '') + m.label).join('、')}>
      <Button type="button" variant="outline" size="sm" onClick={() => start(item)}>编辑</Button>
      <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => {
        if (remove !== item.id) { setRemove(item.id); return; }
        void run(async () => {
          const answer = await api!.providerDelete!(item.id);
          if (!answer.ok) throw new Error(answer.message);
          setList(answer.value); start(null);
        });
      }}>{remove === item.id ? '确认移除' : '移除'}</Button>
    </Row>)}
    {!edit && <Row label="添加推理服务" note="密钥和自定义请求头使用系统钥匙串加密。">
      <Button variant="outline" size="sm" type="button" onClick={onWorkspace}>去工作区</Button>
      <Button size="sm" disabled={!api?.providerSave} onClick={() => start(blank('openai_compatible'))}>添加服务</Button>
    </Row>}
    {edit && row && <fieldset className="m-0 min-w-0 border-0 p-0" disabled={busy}>
      <Row label="协议">{id => <NativeSelect id={id} value={edit.type} onChange={e => start({...blank(e.target.value as Provider['type']), id: edit.id})}>
        {Object.entries(labels).map(([value,label]) => <option key={value} value={value}>{label}</option>)}
      </NativeSelect>}</Row>
      <Row label="服务名称">{id => <Input id={id} value={edit.label} onChange={e => change({label:e.target.value})}/>}</Row>
      <Row label="服务地址" note="兼容接口请包含 /v1，原生协议可使用默认地址。">{id => <Input id={id} className="w-[min(360px,35vw)]" value={edit.baseUrl} placeholder="http://127.0.0.1:8000/v1" onChange={e => change({baseUrl:e.target.value})}/>}</Row>
      <Row label="免密钥连接">{id => <Switch id={id} checked={edit.authMode === 'none'} onCheckedChange={on => change({authMode:on?'none':'api_key',apiKey:undefined})}/>}</Row>
      {edit.authMode !== 'none' && <Row label="API 密钥">{id => <Input id={id} autoComplete="off" type="password" placeholder={edit.id ? '留空保留原密钥' : ''} value={edit.apiKey ?? ''} onChange={e => change({apiKey:e.target.value})}/>}</Row>}
      <Row label="默认模型">
        <NativeSelect aria-label="选择默认模型" value={modelIndex} onChange={e => setModelIndex(Number(e.target.value))}>
          {edit.models.map((m,i) => <option key={i} value={i}>{m.modelId || '新模型'}</option>)}
        </NativeSelect>
        <Button size="sm" variant="outline" onClick={() => {change({models:[...edit.models,blank(edit.type).models[0]]}); setModelIndex(edit.models.length);}}>添加模型</Button>
        {edit.models.length > 1 && <Button size="sm" variant="ghost" onClick={() => {change({models:edit.models.filter((_,i)=>i!==modelIndex)});setModelIndex(0);}}>移除模型</Button>}
      </Row>
      <Row label="模型 ID">{id => <Input id={id} value={row.modelId} list="foundry-models" onChange={e => update({modelId:e.target.value,label:e.target.value})}/>}</Row>
      <datalist id="foundry-models">{found.map(name => <option key={name} value={name}/>)}</datalist>
      <Row label="上下文窗口" note="32K 起按阶段加载工具，64K 起开放完整分析。">{id => <Input id={id} type="number" min={1} value={row.contextWindow} onChange={e => update({contextWindow:Number(e.target.value)})}/>}</Row>
      <Row label="支持推理">{id => <Switch id={id} checked={row.supportsThinking} onCheckedChange={on=>update({supportsThinking:on})}/>}</Row>
      <details className="px-5 py-3"><DisclosureSummary>高级协议设置</DisclosureSummary>
        <Row label="自定义请求头" note="留空保留，输入 {} 清空。">{id => <Input id={id} type="password" autoComplete="off" value={headers} onChange={e=>setHeaders(e.target.value)}/>}</Row>
        <Row label="联网搜索地址" note="默认关闭。填写后，助手可向此服务发送查询词。服务需接受 POST 的 queries 数组并返回 JSON。">
          {id => <Input id={id} type="url" value={edit.searchUrl ?? ''} placeholder="https://" onChange={e=>change({searchUrl:e.target.value})}/>}
        </Row>
        {edit.searchUrl && <Row label="搜索服务密钥">{id => <Input id={id} type="password" autoComplete="off" value={edit.searchKey ?? ''} onChange={e=>change({searchKey:e.target.value})}/>}</Row>}
        <Row label="输出上限字段">{id => <NativeSelect id={id} value={String(edit.compat.maxTokensField ?? 'max_tokens')} onChange={e=>change({compat:{...edit.compat,maxTokensField:e.target.value}})}>
          <option>max_tokens</option><option>max_completion_tokens</option>
        </NativeSelect>}</Row>
        {([['reasoningContent','回传推理块', row.supportsThinking],['streamOptions','请求流式用量',true],['omitReasoningEffortNone','省略关闭推理字段',true],['useResponses','OpenAI Responses',false]] as const).map(([key,label,initial]) =>
          <Row key={key} label={label}>{id => <Switch id={id} checked={Boolean(edit.compat[key] ?? initial)} onCheckedChange={on=>change({compat:{...edit.compat,[key]:on}})}/>}</Row>)}
      </details>
      <Row label="服务检测">
        <Button size="sm" variant="outline" onClick={() => void run(()=>probe(true))}>拉取模型列表</Button>
        <Button size="sm" variant="outline" onClick={() => void run(()=>probe(false))}>检测连接与席位能力</Button>
      </Row>
      <Row label={busy ? '处理中…' : '保存当前配置'}>
        <Button variant="ghost" size="sm" onClick={() => start(null)}>取消</Button>
        <Button size="sm" onClick={() => void run(save)}>保存并设为默认</Button>
      </Row>
    </fieldset>}
    {message && <p className="px-4 py-2" role="status">{message}</p>}
  </Section>;
}
