import { useEffect, useState } from 'react';
import { RiAddLine, RiSearchLine } from '@remixicon/react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { Chip } from '@/components/boardui/base/badges/chip.js';
import { AlertDialog } from '@/components/boardui/base/modal/modal.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { message, useAction } from '@/web/api.js';
import { useGuidance } from '@/web/guidance/contract.js';
import { useModelTarget } from './guidance.js';
import { EmptyProviders, EntryActions, Failure, Status } from './Controls.js';
import { efforts, ModelEditor } from './ModelEditor.js';
import { money, number, type Center, type Model, type Provider } from './catalogue.js';

type ListProps = { center: Center; provider: Provider; target?: string };

function ModelRow({ center, provider, model, edit, target }: ListProps & { model: Model; edit: () => void }) {
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState('');
  const [error, setError] = useState('');
  const test = async () => {
    setError('');
    setResult('');
    try {
      const { latencyMs } = await center.test(provider.id, model.modelId);
      setResult('调用成功 · ' + number(latencyMs) + ' ms');
    } catch (reason) {
      setError(message(reason));
      throw reason;
    }
  };
  return <article className="mc-row" aria-label={model.label} data-guide-target={target}>
    <div className="mc-split">
      <div className="mc-field">
        <div className="mc-heading">
          <h3>{model.label}</h3>
          <Status enabled={model.enabled} />
          {model.supportsThinking && <Chip variant="caption" color="blue">深度思考</Chip>}
          {model.capabilities.map(tag => <Chip variant="caption" className="whitespace-normal" key={tag}>{tag}</Chip>)}
        </div>
        {model.modelId !== model.label && <p className="mc-note">{model.modelId}</p>}
      </div>
      <EntryActions center={center} provider={provider} model={model} edit={edit}>
        <Button variant="secondary" size="small" disabled={model.enabled === false || provider.enabled === false}
          onClick={() => { setError(''); setTesting(true); }}>调用测试</Button>
      </EntryActions>
    </div>
    <div className="mc-meta">
      <span>上下文 {number(model.contextWindow)} Token</span>
      {model.reasoningEffort && <span>推理强度 {efforts[model.reasoningEffort]}</span>}
      <span>输入 {money(model.inputPrice)} · 输出 {money(model.outputPrice)} / 百万 Token</span>
    </div>
    {result && <p className="mc-note" role="status">{result}</p>}
    {testing && <AlertDialog isOpen onOpenChange={setTesting} title={'测试「' + model.label + '」？'}
      description="将发送一次固定测试请求，不含工作空间数据。调用可能产生费用并计入月度用量。"
      variant="default" confirmLabel="确认调用" pendingLabel="测试中…" cancelLabel="取消" onConfirm={test}>
      {error && <div className="mc-field">
        <Failure error={error} refresh={center.refresh} />
        <p className="mc-note">请核对模型 ID、访问权限、推理参数和剩余额度。</p>
      </div>}
    </AlertDialog>}
  </article>;
}

function CatalogueList({ center, provider, target }: ListProps) {
  const [entry, setEntry] = useState<Model | string>();
  const [found, setFound] = useState<string[]>();
  const [query, setQuery] = useState('');
  const { pending, perform, error } = useAction();
  const canSave = center.config.keyStoreReady;
  const search = () => perform(async () => {
    setFound(undefined);
    setQuery('');
    const { models } = await center.discover(provider.id);
    setFound([...new Set(models)]);
  });
  const registered = new Set(provider.models.map(model => model.modelId));
  const matches = found?.filter(id => id.toLowerCase().includes(query.trim().toLowerCase()));
  return <>
    <div className="mc-split">
      <h2>已配置模型 · {provider.models.length}</h2>
      <div className="mc-buttons">
        <Button variant="secondary" leadingIcon={RiSearchLine} disabled={pending || provider.enabled === false}
          onClick={search}>{pending ? '正在发现…' : '发现模型'}</Button>
        <Button leadingIcon={RiAddLine} disabled={!canSave} onClick={() => setEntry('')}>手动添加</Button>
      </div>
    </div>
    {provider.enabled === false && <p className="mc-note">服务商已停用，启用后可发现模型和测试调用。</p>}
    {error && <div className="mc-field">
      <Failure error={error} refresh={center.refresh} />
      <p className="mc-note">请检查接口地址与密钥。如果服务商不支持模型列表，可手动添加。</p>
    </div>}
    {found && <section className="wa-card mc-fields">
      <div className="mc-split">
        <h3>发现 {found.length} 个模型</h3>
        <Button variant="ghost" size="small" onClick={() => setFound(undefined)}>关闭列表</Button>
      </div>
      {!!found.length && <Input type="search" aria-label="筛选发现的模型" placeholder="按模型 ID 筛选"
        value={query} onChange={event => setQuery(event.target.value)} />}
      {!matches?.length ? <p className="mc-note">{found.length ? '没有匹配的模型。' : '未发现模型，可手动添加。'}</p> :
        <div className="mc-results fnd-scroll-fade">
          {matches.map(id => <div key={id} className="mc-split">
            <span>{id}</span>
            {registered.has(id) ? <span className="mc-note">已添加</span> :
              <Button variant="secondary" size="small" aria-label={'添加 ' + id}
                disabled={!canSave} onClick={() => setEntry(id)}>添加</Button>}
          </div>)}
        </div>}
    </section>}
    {!!provider.models.length ? <section className="wa-card mc-list" aria-label="已配置模型">
      {provider.models.map(model => <ModelRow key={center.config.revision + ':' + model.modelId}
        target={model.modelId === center.config.selected?.model ? target : undefined}
        center={center} provider={provider} model={model} edit={() => setEntry(model)} />)}
    </section> : !found && <div className="wa-empty">
      <h2>尚未添加模型</h2>
      <p className="mc-note">从服务商发现可用模型，或填写模型 ID 和上下文窗口手动添加。</p>
    </div>}
    {entry !== undefined && <ModelEditor center={center} provider={provider} entry={entry} close={() => setEntry(undefined)} />}
  </>;
}

export function Models({ center, provider, onProvider }: {
  center: Center; provider?: Provider; onProvider: (id: string) => void;
}) {
  const guidance = useGuidance();
  const target = useModelTarget('models', center.config);
  const selected = center.config.selected?.provider;
  useEffect(() => {
    if (target && selected) onProvider(selected);
  }, [target, selected, onProvider]);
  if (!provider) return <EmptyProviders>
    <Button onClick={() => center.onPage('providers')}>前往服务商管理</Button>
  </EmptyProviders>;
  return <>
    <div className="mc-split">
      <label className="mc-picker">服务商<NativeSelect value={provider.id} onChange={event => {
        if (target && event.target.value !== selected) guidance?.reject(target, '已切换服务商，请重新检查默认模型。');
        onProvider(event.target.value);
      }}>
        {center.config.providers.map(item => <option key={item.id} value={item.id}>
          {item.label}{item.enabled === false ? '（已停用）' : ''}
        </option>)}
      </NativeSelect></label>
      <Button variant="ghost" size="small" onClick={() => center.onPage('policy')}>设置调用策略</Button>
    </div>
    <CatalogueList key={provider.id} center={center} provider={provider}
      target={provider.id === selected ? target : undefined} />
  </>;
}
