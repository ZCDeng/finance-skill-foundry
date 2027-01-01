import { useState } from 'react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { useAction } from '@/web/api.js';
import { configured, optionalNumber, routeKeys, routes, type Center, type Choice, type Route } from './catalogue.js';
import { Failure } from './Controls.js';
import { useModelTarget } from './guidance.js';

function choiceKey(choice?: Choice | null) {
  return choice ? JSON.stringify([choice.provider, choice.model]) : '';
}

export function PolicyForm({ center }: { center: Center }) {
  const { config, save } = center;
  const { pending, perform, error, notice } = useAction();
  const [edited, setEdited] = useState(false);
  const target = useModelTarget('policy', config, edited ? '调用策略有未保存的更改，请核对后重新检查。' : undefined);
  const [titles, setTitles] = useState<Partial<Record<Route, string>>>({});
  const options = config.providers.filter(provider => provider.enabled !== false).flatMap(provider =>
    provider.models.filter(model => model.enabled !== false).map(model => ({
      choice: { provider: provider.id, model: model.modelId },
      text: provider.label + ' / ' + model.label + (model.label === model.modelId ? '' : ' · ' + model.modelId),
    })));
  const submit = (data: FormData) => perform(async () => {
    const pick = (key: keyof typeof routes) => {
      const value = data.get(key);
      if (!value) return null;
      const option = options.find(item => choiceKey(item.choice) === value);
      if (!option) throw new Error('请更换或清除不可用的模型。');
      return option.choice;
    };
    const monthlyCostLimit = optionalNumber(data, 'monthlyCostLimit');
    if (monthlyCostLimit !== null && monthlyCostLimit <= 0) throw new Error('月度费用上限须大于 0，留空表示不限。');
    await save({ action: 'savePolicy', selected: pick('selected'), policy: {
      analysis: pick('analysis'), draft: pick('draft'), fallback: pick('fallback'),
      monthlyTokenLimit: optionalNumber(data, 'monthlyTokenLimit'), monthlyCostLimit,
    } });
    setEdited(false);
  }, '调用策略已保存');
  return <form className="wa-stack" onChange={() => setEdited(true)} onSubmit={event => {
    event.preventDefault();
    void submit(new FormData(event.currentTarget));
  }}>
    <section className="wa-card wa-stack">
      <h2>模型分配</h2>
      <p>对话中手动指定的模型优先。未单独设置的用途沿用默认模型。</p>
      {!options.length && <div className="mc-buttons">
        <span className="mc-note">暂无可用模型，请先添加并启用模型。</span>
        <Button variant="secondary" size="small" onClick={() => center.onPage(config.providers.length ? 'models' : 'providers')}>
          {config.providers.length ? '前往模型目录' : '前往服务商管理'}
        </Button>
      </div>}
      <div className="mc-grid mc-policy">
        {routeKeys.map(key => {
          const current = configured(config, key);
          const active = options.find(option => choiceKey(option.choice) === choiceKey(current));
          return <label key={key}>{routes[key]}
            <NativeSelect name={key} disabled={pending} defaultValue={choiceKey(current)}
              data-guide-target={key === 'selected' ? target : undefined}
              title={titles[key] ?? active?.text ?? current?.model}
              onChange={event => setTitles({ ...titles, [key]: event.target.selectedOptions[0].text })}>
              <option value="">{key === 'selected' ? '未设置' : key === 'fallback' ? '不使用备用模型' : '跟随默认模型'}</option>
              {current && !active && <option value={choiceKey(current)}>不可用 · {current.model}</option>}
              {options.map(({ choice, text }) => <option key={choiceKey(choice)} value={choiceKey(choice)}>{text}</option>)}
            </NativeSelect>
          </label>;
        })}
      </div>
      <p className="mc-note">主模型遇到可重试的故障时，系统可改用备用模型。选择空项并保存即可清除原设置。</p>
    </section>
    <section className="wa-card wa-stack">
      <h2>月度额度</h2>
      <div className="mc-grid">
        <label>Token 上限<Input type="number" min={1} max={Number.MAX_SAFE_INTEGER} step={1}
          name="monthlyTokenLimit" defaultValue={config.policy.monthlyTokenLimit ?? ''} disabled={pending} placeholder="不限" /></label>
        <label>费用上限（元）<Input type="number" min={0} max={1e12} step="any"
          name="monthlyCostLimit" defaultValue={config.policy.monthlyCostLimit ?? ''} disabled={pending} placeholder="不限" /></label>
      </div>
      <p className="mc-note">按北京时间自然月统计，留空表示不限。设置上限后，工作空间内的调用依次结算，达到上限后停止后续调用。最后一次调用可能超出余额。</p>
      <p className="mc-note">设置费用上限前请补齐单价。当月有未计价的成功调用时，系统会暂停后续调用。</p>
    </section>
    {error && <Failure error={error} refresh={center.refresh} />}
    <div className="mc-end">
      {notice && !edited && <span className="mc-note" role="status">{notice}</span>}
      <Button type="submit" disabled={pending || !config.keyStoreReady}>{pending ? '保存中…' : '保存策略'}</Button>
    </div>
  </form>;
}
