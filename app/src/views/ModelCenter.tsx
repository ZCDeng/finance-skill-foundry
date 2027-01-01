import { useState } from 'react';
import { webSession } from '@/lib/webBridge.js';
import { request, useRead, type Session } from '@/web/api.js';
import { basePath, pages, type Catalogue, type Center, type Page } from './model-center/catalogue.js';
import { Failure, Loading } from './model-center/Controls.js';
import { useModelTarget } from './model-center/guidance.js';
import { Providers } from './model-center/Providers.js';
import { Models } from './model-center/Models.js';
import { PolicyForm } from './model-center/Policy.js';
import { Usage } from './model-center/Usage.js';
import './model-center/model-center.css';

type Props = { page: Page; onPage: (page: Page) => void };

export default function ModelCenter(props: Props) {
  const [version, setVersion] = useState(0);
  const refresh = () => setVersion(value => value + 1);
  const { data, error } = useRead('model-center-' + version, async () => {
    const session = await webSession();
    if (session.user.role !== 'admin' || session.user.organizations?.length) throw new Error('需要组织管理员权限。');
    return { session, initial: await request<Catalogue>(basePath) };
  });
  useModelTarget(props.page, undefined, error && '无法读取模型配置，请核对管理权限后重试。');
  if (error) return <Failure error={error} refresh={refresh} />;
  if (!data) return <Loading>正在读取模型配置…</Loading>;
  return <Content {...props} {...data} refresh={refresh} />;
}

function Content({ page, onPage, initial, session, refresh }: Props & {
  initial: Catalogue; session: Session; refresh: () => void;
}) {
  const [config, setConfig] = useState(initial);
  const [providerId, setProviderId] = useState(initial.selected?.provider);
  const { revision, providers } = config;
  const provider = providers.find(item => item.id === providerId) ?? providers[0];
  const center: Center = {
    config, onPage, refresh,
    async save(change) {
      const next = await request<Catalogue>(basePath, session, { revision, ...change });
      setConfig(next);
      window.dispatchEvent(new Event('fnd:model-changed'));
      if (change.action === 'saveProvider' && !change.provider.id) {
        setProviderId(next.providers.find(p => !providers.some(old => old.id === p.id))?.id);
      }
    },
    discover: providerId => request(basePath + '/discover', session, { providerId, revision }),
    test: (providerId, modelId) => request<{ok:true;latencyMs:number}>(basePath + '/test', session, { providerId, modelId, revision })
      .finally(() => window.dispatchEvent(new Event('fnd:model-changed'))),
  };
  return <div className="mc-center">
    <nav className="wa-tabs" aria-label="模型管理">
      {(Object.keys(pages) as Page[]).map(id => <button key={id} type="button"
        aria-current={id === page ? 'page' : undefined} onClick={() => onPage(id)}>{pages[id]}</button>)}
    </nav>
    <div className="wa-stack">
      {!config.keyStoreReady && page !== 'usage' && <Failure
        error="模型密钥存储未就绪，暂时无法保存。请联系部署管理员配置密钥存储。" refresh={refresh} />}
      {page === 'providers' && <Providers center={center} showModels={id => {
        setProviderId(id);
        onPage('models');
      }} />}
      {page === 'models' && <Models center={center} provider={provider} onProvider={setProviderId} />}
      {page === 'policy' && <PolicyForm center={center} />}
      {page === 'usage' && <Usage config={config} />}
    </div>
  </div>;
}
