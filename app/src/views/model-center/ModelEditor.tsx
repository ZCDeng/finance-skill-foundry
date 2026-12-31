import { useState } from 'react';
import { Checkbox } from '@/components/boardui/base/checkbox/checkbox.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Editor } from './Controls.js';
import { effortTypes, modelFields, optionalNumber, type Center, type Model, type Provider } from './catalogue.js';

export const efforts = { low: '低', medium: '中', high: '高' };

export function ModelEditor({ center, provider, entry, close }: {
  center: Center; provider: Provider; entry: Model | string; close: () => void;
}) {
  const model = typeof entry === 'string' ? undefined : entry;
  const [id, setId] = useState(typeof entry === 'string' ? entry : entry.modelId);
  const [thinking, setThinking] = useState(model?.supportsThinking ?? false);
  const supportsEffort = effortTypes.has(provider.type);
  const save = async (data: FormData) => {
    const modelId = id.trim();
    if (!modelId) throw new Error('请填写模型 ID。');
    if (!model && provider.models.some(item => item.modelId === modelId)) {
      throw new Error('该模型已在目录中，请直接编辑。');
    }
    const capabilities = String(data.get('capabilities')).split(/[,，、]/).map(label => label.trim()).filter(Boolean);
    const effort = data.get('effort');
    await center.save({ action: 'saveModel', providerId: provider.id, model: modelFields(provider, {
      modelId, label: String(data.get('label')).trim() || modelId,
      enabled: model?.enabled !== false, contextWindow: Number(data.get('contextWindow')),
      supportsThinking: thinking, capabilities: [...new Set(capabilities)],
      reasoningEffort: effort === 'low' || effort === 'medium' || effort === 'high' ? effort : null,
      inputPrice: optionalNumber(data, 'inputPrice'), outputPrice: optionalNumber(data, 'outputPrice'),
    }) });
  };
  return <Editor title={(model ? '编辑模型' : '添加模型') + ' · ' + provider.label} submit="保存模型"
    save={save} refresh={center.refresh} close={close}>
    <div className="mc-grid">
      <label>模型 ID<Input value={id} onChange={event => setId(event.target.value)}
        placeholder="服务商提供的模型标识" required maxLength={256} readOnly={!!model} spellCheck={false} /></label>
      <label>显示名称<Input name="label" defaultValue={model?.label} maxLength={128}
        placeholder={id.trim() || '默认使用模型 ID'} /></label>
    </div>
    <div className="mc-grid">
      <label>上下文窗口（Token）<Input name="contextWindow" type="number" min={1} max={2147483647}
        step={1} required defaultValue={model?.contextWindow} placeholder="按模型规格填写" /></label>
      {supportsEffort && <label>推理强度<NativeSelect name="effort" defaultValue={model?.reasoningEffort ?? ''}>
        <option value="">模型默认</option>
        {Object.entries(efforts).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </NativeSelect></label>}
    </div>
    <div className="mc-field">
      <Checkbox isSelected={thinking} onChange={setThinking}>支持深度思考</Checkbox>
      <p className="mc-note">{supportsEffort ? '推理强度与深度思考以具体模型支持为准。' : '请根据具体模型能力勾选。'}</p>
    </div>
    <label>能力标签<Input name="capabilities" placeholder="用逗号分隔，如文本，视觉，工具调用"
      defaultValue={model?.capabilities.join('，')} /></label>
    <div className="mc-field">
      <div className="mc-grid">
        <label>输入单价<Input type="number" name="inputPrice" min={0} max={1e12} step="any"
          defaultValue={model?.inputPrice ?? ''} placeholder="未设置" /></label>
        <label>输出单价<Input type="number" name="outputPrice" min={0} max={1e12} step="any"
          defaultValue={model?.outputPrice ?? ''} placeholder="未设置" /></label>
      </div>
      <p className="mc-note">单位为元 / 百万 Token。留空表示价格未知，免费模型请填 0。</p>
    </div>
  </Editor>;
}
