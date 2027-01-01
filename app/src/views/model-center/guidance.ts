import { useEffect } from 'react';
import { useGuidance } from '@/web/guidance/contract.js';
import { modelPages } from '@/web/menu.js';
import type { Catalogue, Page } from './catalogue.js';

function problem(page: Page, { providers, selected, keyStoreReady }: Catalogue) {
  if (page === 'usage') return;
  if (!selected) {
    if (page === 'models') return '尚未指定默认模型，请先核对调用策略。';
    if (page === 'providers' && !providers.length && !keyStoreReady) return '密钥存储未就绪，请联系部署管理员后再接入服务商。';
    if (page === 'providers' && providers.length > 1) return '有多个服务商且未指定默认模型，请在列表中手动核对。';
    return;
  }
  const matches = providers.filter(provider => provider.id === selected.provider);
  if (matches.length !== 1) return '无法唯一定位默认模型的服务商，请刷新模型配置。';
  const models = matches[0].models.filter(model => model.modelId === selected.model);
  if (models.length !== 1) return '无法唯一定位默认模型，请刷新模型目录。';
  if (page === 'models' && (matches[0].enabled === false || models[0].enabled === false)) {
    return '默认模型或服务商已停用，请重新核对调用策略。';
  }
}

export function useModelTarget(page: Page, config?: Catalogue, error?: string) {
  const { step, reject } = useGuidance() ?? {};
  const id = step?.kind === 'admin' && step.page === modelPages[page] ? step.id : undefined;
  let reason = error;
  if (id && config && step) {
    reason = !config.revision || step.params.revision !== config.revision || Object.keys(step.params).length !== 1
      ? '模型配置已变更，请刷新后重新检查。'
      : error || problem(page, config);
  }
  useEffect(() => {
    if (id && reason) reject?.(id, reason);
  }, [id, reason, reject]);
  return config && !reason ? id : undefined;
}
