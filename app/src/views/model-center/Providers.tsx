import { useState } from 'react';
import { RiAddLine, RiArrowRightLine, RiKey2Line } from '@remixicon/react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { message, useAction } from '@/web/api.js';
import { presets, type Center, type Provider } from './catalogue.js';
import { useModelTarget } from './guidance.js';
import { Editor, EmptyProviders, EntryActions, Failure, Status } from './Controls.js';

function ProviderEditor({ center, provider, close }: { center: Center; provider?: Provider; close: () => void }) {
  const [type, setType] = useState(provider?.type ?? presets[0].type);
  const preset = presets.find(option => option.type === type);
  const [label, setLabel] = useState(provider?.label ?? preset?.label ?? '');
  const [url, setUrl] = useState(provider?.baseUrl ?? preset?.url ?? '');
  const [authMode, setAuthMode] = useState(provider?.authMode ?? 'api_key');
  const defaultEndpoint = provider?.type === type && !provider.baseUrl;
  const changed = provider && (provider.type !== type || provider.baseUrl !== url.trim());
  const keepKey = provider?.hasKey && provider.authMode === 'api_key' && !changed;
  const save = async (data: FormData) => {
    const apiKey = String(data.get('apiKey') ?? '').trim();
    if (!label.trim()) throw new Error('请填写服务商名称。');
    if (authMode === 'api_key' && !apiKey && !keepKey) throw new Error('请填写 API 密钥。');
    try {
      await center.save({ action: 'saveProvider', provider: {
        ...(provider && { id: provider.id }), label: label.trim(), type, baseUrl: url.trim(), authMode,
        enabled: provider?.enabled !== false, ...(apiKey && { apiKey }),
      } });
    } catch (reason) {
      if (apiKey) throw new Error(message(reason).replaceAll(apiKey, '••••••••'));
      throw reason;
    }
  };
  return <Editor title={provider ? '编辑服务商' : '新增服务商'} submit="保存服务商"
    close={close} refresh={center.refresh} save={save}>
    <div className="mc-grid">
      <label>服务类型<NativeSelect value={type} onChange={event => {
        const next = presets.find(option => option.type === event.target.value);
        if (!label.trim() || label === preset?.label) setLabel(next?.label ?? provider?.label ?? '');
        setUrl(next?.url ?? provider?.baseUrl ?? '');
        setType(event.target.value);
      }}>
        {provider && !presets.some(option => option.type === provider.type) &&
          <option value={provider.type}>{provider.type}</option>}
        {presets.map(option => <option key={option.type} value={option.type}>{option.label}</option>)}
      </NativeSelect></label>
      <label>服务商名称<Input required value={label} onChange={event => setLabel(event.target.value)} /></label>
    </div>
    <label>接口地址<Input type="url" required={!defaultEndpoint} autoComplete="off"
      placeholder={defaultEndpoint ? '沿用服务商默认地址' : 'https://example.com/v1'}
      spellCheck={false} value={url} onChange={event => {
        const key = event.currentTarget.form?.elements.namedItem('apiKey');
        if (key instanceof HTMLInputElement) key.value = '';
        setUrl(event.target.value);
      }} /></label>
    <label>认证方式<NativeSelect value={authMode} onChange={event =>
      setAuthMode(event.target.value === 'none' ? 'none' : 'api_key')}>
      <option value="api_key">API 密钥</option>
      <option value="none">无需密钥</option>
    </NativeSelect></label>
    {authMode === 'api_key' ? <div className="mc-field">
      <label>API 密钥<Input key={type} type="password" name="apiKey" autoComplete="new-password"
        spellCheck={false} required={!keepKey} placeholder={keepKey ? '••••••••' : '请输入密钥'} /></label>
      <p className="mc-note">{keepKey ? '留空沿用原密钥，输入新值可替换。' :
        changed ? '服务类型或地址已改变，请重新输入密钥。' : '密钥加密保存，保存后无法查看明文。'}</p>
    </div> : provider?.hasKey && <p className="mc-note">改为无需密钥后，将不再使用原密钥。</p>}
  </Editor>;
}

function ProviderRow({ center, provider, showModels, edit, target }: {
  center: Center; provider: Provider; showModels: () => void; edit: () => void; target?: string;
}) {
  const [result, setResult] = useState('');
  const { pending, perform, error } = useAction();
  const check = () => perform(async () => {
    setResult('');
    const { models, latencyMs } = await center.discover(provider.id);
    setResult('连接成功 · ' + latencyMs + ' ms · 发现 ' + models.length + ' 个模型');
  });
  const type = presets.find(option => option.type === provider.type)?.label ?? provider.type;
  return <article className="mc-row" aria-label={provider.label} data-guide-target={target}>
    <div className="mc-split">
      <div className="mc-field">
        <div className="mc-heading">
          <h3>{provider.label}</h3><Status enabled={provider.enabled} />
          {provider.label !== type && <span className="mc-note">{type}</span>}
        </div>
        <p className="mc-note">{provider.baseUrl || '服务商默认地址'}</p>
      </div>
      <Button variant="secondary" size="small" trailingIcon={RiArrowRightLine}
        onClick={showModels}>模型目录 · {provider.models.length}</Button>
    </div>
    <div className="mc-split">
      <span className="mc-status"><RiKey2Line aria-hidden size={16} />
        {provider.authMode === 'none' ? '无需密钥' : provider.hasKey ? '密钥 · ••••••••' : '未配置密钥'}
      </span>
      <EntryActions center={center} provider={provider} edit={edit}>
        <Button size="small" variant="secondary" disabled={pending || provider.enabled === false}
          onClick={check}>{pending ? '连接中…' : '测试连接'}</Button>
      </EntryActions>
    </div>
    {result && <p role="status" className="mc-note">{result}</p>}
    {error && <Failure error={error} refresh={center.refresh} />}
  </article>;
}

export function Providers({ center, showModels }: { center: Center; showModels: (id: string) => void }) {
  const [editing, setEditing] = useState<Provider | 'new'>();
  const { providers, revision, keyStoreReady, selected } = center.config;
  const target = useModelTarget('providers', center.config, editing ? '请先完成或关闭服务商编辑。' : undefined);
  const add = <Button leadingIcon={RiAddLine} disabled={!keyStoreReady}
    data-guide-target={!providers.length ? target : undefined}
    onClick={() => setEditing('new')}>新增服务商</Button>;
  return <>
    {!providers.length ? <EmptyProviders>{add}</EmptyProviders> : <>
      <div className="mc-split">
        <p className="mc-note">共 {providers.length} 个服务商，已启用 {providers.filter(p => p.enabled !== false).length} 个</p>
        {add}
      </div>
      <section className="wa-card mc-list" aria-label="服务商列表">
        {providers.map(provider => <ProviderRow key={revision + ':' + provider.id} provider={provider}
          target={!selected || provider.id === selected.provider ? target : undefined}
          center={center} showModels={() => showModels(provider.id)} edit={() => setEditing(provider)} />)}
      </section>
    </>}
    {editing && <ProviderEditor center={center} provider={editing === 'new' ? undefined : editing}
      close={() => setEditing(undefined)} />}
  </>;
}
