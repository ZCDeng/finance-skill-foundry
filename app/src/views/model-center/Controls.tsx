import { useId, useState, type ReactNode } from 'react';
import { RiDeleteBinLine, RiServerLine } from '@remixicon/react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { StatusDot } from '@/components/boardui/base/badges/status-dot.js';
import { AlertDialog, Modal, ModalBody, ModalFooter, ModalHeader } from '@/components/boardui/base/modal/modal.js';
import { WaitLoop } from '@/components/WaitLoop.js';
import { message, useAction } from '@/web/api.js';
import { assignments, modelFields, providerFields, type Center, type Model, type Provider } from './catalogue.js';

export function Loading({ children }: { children: ReactNode }) {
  return <p className="wa-actions mc-note" role="status"><WaitLoop />{children}</p>;
}

export function Failure({ error, refresh }: { error: string; refresh: () => void }) {
  return <div role="alert" className="mc-failure">
    <span>{error}</span>
    <Button variant="secondary" size="small" onClick={refresh}>重新加载</Button>
  </div>;
}

export function EmptyProviders({ children }: { children: ReactNode }) {
  return <section className="wa-empty mc-empty">
    <RiServerLine aria-hidden size={36} />
    <h2>接入第一个模型服务商</h2>
    <p className="mc-note">支持 OpenAI、Anthropic、DeepSeek、通义千问和 OpenAI 兼容服务。</p>
    {children}
  </section>;
}

export function Status({ enabled = true }: { enabled?: boolean }) {
  return <span className="mc-status">
    {enabled && <StatusDot aria-hidden />} {enabled ? '已启用' : '已停用'}
  </span>;
}

export function Editor({ title, submit, close, children, save, refresh }: {
  title: string; submit: string; close: () => void; children: ReactNode;
  save: (data: FormData) => Promise<void>; refresh: () => void;
}) {
  const formId = useId();
  const { pending, perform, error } = useAction();
  return <Modal isOpen size="lg" onOpenChange={open => { if (!open) close(); }}
    isKeyboardDismissDisabled={pending} isDismissable={false}>
    <ModalHeader title={title} closeLabel="关闭" showCloseButton={!pending} />
    <ModalBody>
      <form className="mc-fields" id={formId} onSubmit={event => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        void perform(async () => {
          await save(data);
          close();
        });
      }}>
        <fieldset className="mc-fields" disabled={pending}>{children}</fieldset>
      </form>
    </ModalBody>
    {error && <div className="mc-dialog-error"><Failure error={error} refresh={refresh} /></div>}
    <ModalFooter>
      <Button variant="secondary" disabled={pending} onClick={close}>取消</Button>
      <Button type="submit" form={formId} disabled={pending}>{pending ? '保存中…' : submit}</Button>
    </ModalFooter>
  </Modal>;
}

export function EntryActions({ center, provider, model, edit, children }: {
  center: Center; provider: Provider; model?: Model; edit: () => void; children: ReactNode;
}) {
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const { pending, perform, error } = useAction();
  const { config, save } = center;
  const { id: providerId } = provider;
  const entry = model ?? provider;
  const enabled = entry.enabled !== false;
  const inUse = assignments(config, providerId, model?.modelId);
  const locked = pending || !config.keyStoreReady;
  const name = entry.label || model?.modelId || providerId;
  const toggle = () => perform(() => model
    ? save({ action: 'saveModel', providerId, model: modelFields(provider, { ...model, enabled: !enabled }) })
    : save({ action: 'saveProvider', provider: { ...providerFields(provider), enabled: !enabled } }));
  const remove = async () => {
    setDeleteError('');
    try {
      await save(model ? { action: 'deleteModel', providerId, modelId: model.modelId }
        : { action: 'deleteProvider', providerId });
    } catch (reason) {
      setDeleteError(message(reason));
      throw reason;
    }
  };
  return <>
    <div className="mc-buttons">
      {children}
      <Button size="small" variant="ghost" disabled={locked} onClick={edit}>编辑</Button>
      <Button size="small" variant="ghost" disabled={locked || (enabled && !!inUse.length)}
        onClick={toggle}>{enabled ? '停用' : '启用'}</Button>
      <Button size="small" variant="ghost" iconOnly leadingIcon={RiDeleteBinLine} aria-label={'删除' + name}
        disabled={locked || !!inUse.length} onClick={() => { setDeleteError(''); setDeleting(true); }} />
    </div>
    {!!inUse.length && <div className="mc-buttons">
      <span className="mc-note">{inUse.join('、')}正在使用，停用或删除前请先调整策略。</span>
      <Button variant="ghost" size="small" onClick={() => center.onPage('policy')}>调整策略</Button>
    </div>}
    {error && <Failure error={error} refresh={center.refresh} />}
    {deleting && <AlertDialog isOpen onOpenChange={setDeleting} title={'删除「' + name + '」？'}
      description={model ? '删除后，该模型将从目录移除。' : '将同时删除服务商的密钥和全部模型。此操作无法撤销。'}
      confirmLabel="确认删除" pendingLabel="删除中…" cancelLabel="取消" onConfirm={remove}>
      {deleteError && <Failure error={deleteError} refresh={center.refresh} />}
    </AlertDialog>}
  </>;
}
