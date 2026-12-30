import { useCallback, useEffect, useMemo, useState } from 'react';
import { RiAlertLine, RiCalculatorLine, RiDownload2Line, RiFileExcel2Line, RiRefreshLine, RiUpload2Line } from '@remixicon/react';
import { bridge, type BillingDetail, type DatasetSnapshot } from '../../bridge.js';
import { Button } from '../../components/ui/button.js';
import { Checkbox } from '../../components/ui/checkbox.js';
import { Input } from '../../components/ui/input.js';
import { NativeSelect } from '../../components/ui/native-select.js';
import { DateInput, FieldShell, SearchableSelect, TextField } from '../../components/FinancialControls.js';
import { DisclosureSummary } from '../../components/Disclosure.js';
import { Figure } from '../../components/Figure.js';
import { SectionIcon } from '../../components/SectionIcon.js';
import { formatAmount } from '../../lib/figures.js';
import { AskLink, HelpLink } from '../guide/GuideHub.js';
import { errorText, unwrap } from './shared.js';

/**
 * 第 5 步「合同到收款」控制区：项目对照表（含可复用模板）、收费汇总生成与计算设置。
 * 结果本身由 RunPanel 分流到 ContractToCashView 绘制。
 */

export type MasterMapProject = {
  code: string;
  name: string;
  city?: string;
  format?: string;
  note?: string;
};

export type MasterMapCandidate = {
  project_code: string;
  project_name: string;
  score: number;
};

export type MasterMapItem = {
  source: 'contract' | 'billing' | 'income' | 'budget';
  source_level?: string;
  system_name?: string;
  key: string;
  display_name?: string;
  project_code?: string | null;
  treatment: 'map' | 'exclude' | 'unmatched' | 'needs_allocation' | 'conflict';
  reason?: string;
  amount?: string | null;
  status?: string;
  candidates?: MasterMapCandidate[];
  learned_from_task?: string;
  effective_from?: string;
  effective_to?: string;
};

export type MasterMapTemplate = {
  id: string;
  name: string;
  scope: string;
  disabled: boolean;
  has_settings?: boolean;
  settings?: Record<string, unknown>;
  version_count: number;
  latest?: { version: number; created_at?: string; project_count?: number; mapping_count?: number } | null;
};

export type MasterMapSourceSummary = {
  source: string;
  label: string;
  key_column?: string;
  out_of_scope?: boolean;
  key_count: number;
  mapped_count?: number;
  pending_count?: number;
  candidate_count?: number;
  conflict_count?: number;
  needs_allocation_count?: number;
  unmatched_count?: number;
  unmatched_amount?: string;
};

export type MasterMapState = {
  status: 'none' | 'proposed' | 'confirmed';
  current_version: {
    id: string;
    version: number;
    status: string;
    content_hash: string;
    template_id?: string | null;
    template_name?: string;
    template_version?: number | null;
  } | null;
  confirmed_version: { id: string; version: number; content_hash: string } | null;
  snapshot_dataset_id: string | null;
  standard_projects: MasterMapProject[];
  template: MasterMapTemplate | null;
  templates: MasterMapTemplate[];
  by_source: MasterMapSourceSummary[];
  counts: {
    total: number;
    mapped: number;
    pending: number;
    candidate: number;
    conflict: number;
    needs_allocation: number;
    unmatched: number;
    excluded: number;
    absent: number;
    project_count: number;
    unmatched_amount: string;
  };
  filter: string;
  offset: number;
  limit: number;
  total: number;
  has_more: boolean;
  items: MasterMapItem[];
};

export type BillingRollupRecord = {
  id: string;
  dataset_id: string;
  as_of: string;
  year_start: string;
  fee_items: string[];
  row_count: number;
  totals: { billed_net: string; collected_as_of: string; uncollected: string; projects: number; bill_count: number };
  staleness?: { stale: boolean; reasons: { code: string; message: string }[] };
};

const PAGE_SIZE = 100;
const FILTER_CHIPS: { key: string; label: string }[] = [
  { key: 'pending', label: '待你选' },
  { key: 'candidate', label: '有候选' },
  { key: 'conflict', label: '冲突' },
  { key: 'unmatched', label: '未匹配' },
  { key: 'absent', label: '本期没出现' },
  { key: 'all', label: '全部' },
];

const SOURCE_LABELS: Record<string, string> = {
  contract: '合同',
  billing: '收费',
  income: '收入',
  budget: '预算',
};

function statusLabel(item: MasterMapItem): { text: string; danger?: boolean } {
  if (item.treatment === 'conflict') return { text: '冲突', danger: true };
  if (item.treatment === 'needs_allocation') return { text: '需要分摊', danger: true };
  if (item.treatment === 'exclude') return { text: '不纳入' };
  switch (item.status) {
    case 'from_template': return { text: '来自模板' };
    case 'exact': return { text: '名称一致' };
    case 'normalized': return { text: '去掉前缀后缀后一致' };
    case 'candidate': return { text: '有候选，待你选' };
    case 'absent_this_period': return { text: '本期没出现' };
    default: return { text: item.treatment === 'map' ? '已对应' : '未匹配' };
  }
}

function defaultPeriod(taskPeriod?: string | null): { start: string; end: string } {
  const m = /^(\d{4})-(\d{2})/.exec(taskPeriod ?? '');
  if (!m) return { start: '2026-01-01', end: '2026-08-31' };
  const year = Number(m[1]);
  const month = Number(m[2]);
  const lastDay = new Date(year, month, 0).getDate();
  return { start: `${year}-01-01`, end: `${m[1]}-${m[2]}-${String(lastDay).padStart(2, '0')}` };
}

function itemKey(item: Pick<MasterMapItem, 'source' | 'key'>): string {
  return `${item.source}\u0000${item.key}`;
}

export function ContractToCashPanel({
  taskId,
  period,
  datasets,
  readOnly = false,
  refreshKey = 0,
  onCalculated,
}: {
  taskId: string;
  period?: string | null;
  datasets: DatasetSnapshot[];
  readOnly?: boolean;
  refreshKey?: number;
  onCalculated(): void | Promise<void>;
}) {
  const [mapState, setMapState] = useState<MasterMapState | null>(null);
  const [filter, setFilter] = useState<string>('pending');
  const [search, setSearch] = useState<string>('');
  const [offset, setOffset] = useState<number>(0);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>('');
  const [templateName, setTemplateName] = useState<string>('');
  const [templateScope, setTemplateScope] = useState<string>('');
  const [renameName, setRenameName] = useState<string>('');
  const [renameScope, setRenameScope] = useState<string>('');
  const [checkedKeys, setCheckedKeys] = useState<Set<string>>(new Set());
  const [edits, setEdits] = useState<Record<string, { treatment: 'map' | 'exclude' | 'unmatched'; project_code: string; reason: string }>>({});
  const [busy, setBusy] = useState<string>('');
  const [notice, setNotice] = useState<string>('');
  const [error, setError] = useState<string>('');

  // Billing details & rollups
  const [billingDetails, setBillingDetails] = useState<BillingDetail[]>([]);
  const [rollups, setRollups] = useState<BillingRollupRecord[]>([]);
  const [feeItemsText, setFeeItemsText] = useState<string>('住宅物业服务费、商办物业服务费');

  // Calculation settings
  const initialWindow = useMemo(() => defaultPeriod(period), [period]);
  const [settingsOpen, setSettingsOpen] = useState<boolean>(true);
  const [contractDatasetId, setContractDatasetId] = useState<string>('');
  const [billedMode, setBilledMode] = useState<'same' | 'rollup' | 'dataset'>('same');
  const [billedDatasetId, setBilledDatasetId] = useState<string>('');
  const [periodStart, setPeriodStart] = useState<string>(initialWindow.start);
  const [periodEnd, setPeriodEnd] = useState<string>(initialWindow.end);
  const [asOf, setAsOf] = useState<string>(initialWindow.end);
  const [outputUnit, setOutputUnit] = useState<'元' | '万元'>('万元');
  const [vacancyMode, setVacancyMode] = useState<'charge' | 'none' | 'ratio'>('charge');
  const [taxRate, setTaxRate] = useState<string>('');
  const [projectCol, setProjectCol] = useState<string>('项目名称');
  const [startCol, setStartCol] = useState<string>('合同起始日');
  const [endCol, setEndCol] = useState<string>('合同到期日');
  const [areaCol, setAreaCol] = useState<string>('在管建筑面积（㎡）');
  const [priceCol, setPriceCol] = useState<string>('物业费单价（元/㎡/月）');
  const [annualCol, setAnnualCol] = useState<string>('年化饱和收入（万元）');
  const [billedCol, setBilledCol] = useState<string>('本年账单含税（万元）');
  const [collectedCol, setCollectedCol] = useState<string>('本年实收（万元）');
  const [incomeCol, setIncomeCol] = useState<string>('本年确认收入（万元）');
  const [hasSavedSettings, setHasSavedSettings] = useState<boolean>(false);

  const tableDatasets = useMemo(
    () => datasets.filter((d) => {
      const meta = (d as unknown as { metadata?: { kind?: string } }).metadata;
      return meta?.kind !== 'master_map' && meta?.kind !== 'billing_rollup';
    }),
    [datasets],
  );

  const selectedLedger = tableDatasets.find((d) => d.id === contractDatasetId);
  const templateColumns = selectedLedger?.metadata?.kind === 'contract_ledger'
    ? selectedLedger.metadata.contract_columns as Record<string, string> : undefined;
  useEffect(() => {
    if (!contractDatasetId && tableDatasets.length) {
      const guess = tableDatasets.filter((d) => d.metadata?.kind === 'contract_ledger').at(-1)
        ?? tableDatasets.find((d) => /合同/.test(d.name)) ?? tableDatasets[0];
      if (guess) setContractDatasetId(guess.id);
    }
  }, [contractDatasetId, tableDatasets]);

  const loadState = useCallback(async (opts?: { filter?: string; search?: string; offset?: number; templateId?: string }) => {
    const api = bridge();
    if (!api?.financeCall) return;
    try {
      const spec: Record<string, unknown> = {
        filter: opts?.filter ?? filter,
        search: opts?.search ?? search,
        offset: opts?.offset ?? offset,
        limit: PAGE_SIZE,
      };
      const tpl = opts?.templateId ?? selectedTemplateId;
      if (tpl) spec.template_id = tpl;
      const res = unwrap(await api.financeCall(taskId, 'master-map-state', spec)) as unknown as MasterMapState;
      setMapState(res);
      if (!tpl && res.template?.id) {
        setSelectedTemplateId(res.template.id);
        setRenameName(res.template.name);
        setRenameScope(res.template.scope);
      }
      const saved = res.template?.settings as Record<string, unknown> | undefined;
      if (saved && Object.keys(saved).length > 0 && !hasSavedSettings) {
        setHasSavedSettings(true);
        setSettingsOpen(false);
        if (saved.output_unit === '元' || saved.output_unit === '万元') setOutputUnit(saved.output_unit);
        if (typeof saved.tax_rate === 'string') setTaxRate(saved.tax_rate);
        if (Array.isArray(saved.contract_fee_items) && saved.contract_fee_items.length) {
          setFeeItemsText(saved.contract_fee_items.join('、'));
        }
      }
    } catch (err) {
      setError(errorText(err));
    }
  }, [filter, hasSavedSettings, offset, search, selectedTemplateId, taskId]);

  const loadBilling = useCallback(async () => {
    const api = bridge();
    if (!api?.billingCall) return;
    try {
      const [details, list] = await Promise.all([
        api.billingCall(taskId, 'detail-list').then((a) => (a.ok ? (a.value as BillingDetail[]) : [])),
        api.billingCall(taskId, 'collection-rollup-list', { check: true }).then((a) => (a.ok ? (a.value as BillingRollupRecord[]) : [])),
      ]);
      setBillingDetails(details);
      setRollups(list);
    } catch {
      // Billing panel is optional in tasks without billing details.
    }
  }, [taskId]);

  useEffect(() => {
    void loadState();
    void loadBilling();
  }, [loadState, loadBilling, refreshKey]);

  const singleTableMode = billedMode === 'same';
  const confirmedReceivable = useMemo(() => billingDetails.find((d) => d.kind === 'receivable' && d.confirmation), [billingDetails]);
  const confirmedReceipt = useMemo(() => billingDetails.find((d) => d.kind === 'receipt' && d.confirmation), [billingDetails]);
  const confirmedProperty = useMemo(() => billingDetails.find((d) => d.kind === 'property' && d.confirmation), [billingDetails]);

  const projectOptions = useMemo(() => {
    const base = (mapState?.standard_projects ?? []).map((p) => ({
      value: p.code,
      label: `${p.code} · ${p.name}`,
      meta: p.city || undefined,
    }));
    return [...base, { value: '__EXCLUDE__', label: '不纳入（须填原因）' }];
  }, [mapState?.standard_projects]);

  const runAction = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setError('');
    setNotice('');
    try {
      await fn();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy('');
    }
  };

  const applyLocalEdit = (item: MasterMapItem, choice: string, reasonText?: string) => {
    const key = itemKey(item);
    setEdits((prev) => {
      if (choice === '__EXCLUDE__') {
        return { ...prev, [key]: { treatment: 'exclude', project_code: '', reason: reasonText ?? prev[key]?.reason ?? '' } };
      }
      if (!choice) {
        return { ...prev, [key]: { treatment: 'unmatched', project_code: '', reason: '' } };
      }
      return { ...prev, [key]: { treatment: 'map', project_code: choice, reason: '' } };
    });
  };

  const pageItems = mapState?.items ?? [];
  const selectedWithCandidate = useMemo(
    () => pageItems.filter((item) => checkedKeys.has(itemKey(item)) && (item.candidates?.length ?? 0) > 0),
    [checkedKeys, pageItems],
  );

  const acceptSelectedCandidates = () => {
    setEdits((prev) => {
      const next = { ...prev };
      for (const item of selectedWithCandidate) {
        const top = item.candidates?.[0];
        if (top) next[itemKey(item)] = { treatment: 'map', project_code: top.project_code, reason: '' };
      }
      return next;
    });
    setNotice(`已预选 ${selectedWithCandidate.length} 条首选候选，点「确认对照表」后生效。`);
  };

  const confirmMap = () => runAction('确认对照表', async () => {
    const api = bridge();
    if (!api?.financeCall) throw new Error('此版本暂不支持项目对照表。');
    if (!mapState?.current_version) throw new Error('还没有对照表提议，请先导入 Excel 或让助手整理。');

    let versionId = mapState.current_version.id;
    let contentHash = mapState.current_version.content_hash;

    if (Object.keys(edits).length > 0) {
      // Save local adjustments as a fresh proposal version before confirming.
      const full = unwrap(await api.financeCall(taskId, 'master-map-state', { filter: 'all', offset: 0, limit: 500 })) as unknown as MasterMapState;
      const merged = full.items.map((item) => {
        const edit = edits[itemKey(item)];
        if (!edit) return item;
        if (edit.treatment === 'exclude' && !edit.reason.trim()) {
          throw new Error(`「${item.key}」选择「不纳入」时必须填写原因。`);
        }
        return { ...item, treatment: edit.treatment, project_code: edit.project_code || null, reason: edit.reason };
      });
      const proposed = unwrap(await api.financeCall(taskId, 'master-map-propose', {
        standard_projects: full.standard_projects,
        mappings: merged,
        ...(selectedTemplateId ? { template_id: selectedTemplateId } : {}),
        note: '经理在界面调整项目对照',
      })) as { id: string; content_hash: string };
      versionId = proposed.id;
      contentHash = proposed.content_hash;
    }

    const spec: Record<string, unknown> = { version_id: versionId, content_hash: contentHash };
    if (selectedTemplateId) spec.template_id = selectedTemplateId;
    else if (templateName.trim()) {
      spec.template_name = templateName.trim();
      if (templateScope.trim()) spec.template_scope = templateScope.trim();
    }
    unwrap(await api.financeCall(taskId, 'master-map-confirm', spec));
    setEdits({});
    setCheckedKeys(new Set());
    setNotice('项目对照表已确认，快照已登记并可用于合同到收款计算。');
    await loadState({ filter: 'all', offset: 0 });
  });

  const importExcel = () => runAction('导入 Excel', async () => {
    const api = bridge();
    if (!api?.masterMapImport) throw new Error('此版本暂不支持导入项目对照表。');
    const res = unwrap(await api.masterMapImport(taskId, selectedTemplateId ? { template_id: selectedTemplateId } : {}));
    if ('cancelled' in res && res.cancelled) return;
    setEdits({});
    setNotice('已导入 Excel 生成对照表提议，请核对后点「确认对照表」。');
    await loadState({ filter: 'all', offset: 0 });
  });

  const exportExcel = () => runAction('导出 Excel', async () => {
    const api = bridge();
    if (!api?.masterMapExport) throw new Error('此版本暂不支持导出项目对照表。');
    const res = unwrap(await api.masterMapExport(taskId, {
      version_id: mapState?.current_version?.id,
      name: mapState?.template?.name ? `项目对照表_${mapState.template.name}` : '项目对照表',
    }));
    if ('cancelled' in res && res.cancelled) return;
    setNotice('项目对照表已导出为 Excel。');
  });

  const generateBillingRollup = () => runAction('生成收费汇总', async () => {
    const api = bridge();
    if (!api?.billingCall) throw new Error('此版本暂不支持收费汇总。');
    if (!confirmedReceivable || !confirmedReceipt) throw new Error('请先在上方「收费明细与收缴率」导入并确认应收明细和实收明细的列。');
    const feeItems = feeItemsText.split(/[,，、;\n]+/).map((s) => s.trim()).filter(Boolean);
    if (!feeItems.length) throw new Error('请填写至少一项基础物业费收费项目白名单。');
    const res = unwrap(await api.billingCall(taskId, 'collection-rollup', {
      receivable: confirmedReceivable.id,
      receipt: confirmedReceipt.id,
      ...(confirmedProperty ? { property: confirmedProperty.id } : {}),
      as_of: asOf,
      contract_fee_items: feeItems,
    })) as { rollup: BillingRollupRecord; reused?: boolean };
    setBilledMode('rollup');
    setNotice(res.reused ? '相同参数的收费汇总已存在，直接沿用。' : `收费汇总已生成：覆盖 ${res.rollup.totals.projects} 个项目、${res.rollup.row_count} 行（项目 × 账期），已与当期收缴率核对一致。`);
    await loadBilling();
    await onCalculated();
  });

  const runContractToCash = () => runAction('计算合同到收款', async () => {
    const api = bridge();
    if (!api?.financeCall) throw new Error('此版本暂不支持合同到收款计算。');
    if (!contractDatasetId) throw new Error('请先选择合同台账资料。');
    const win = { start: periodStart, end: periodEnd };
    const measures: Record<string, unknown> = {};
    if (billedMode === 'same' && !templateColumns) {
      if (billedCol.trim()) measures.billed = { alias: 'contracts', amount_column: billedCol.trim(), unit: outputUnit, tax_included: true, cumulative: win };
      if (collectedCol.trim()) measures.collected = { alias: 'contracts', amount_column: collectedCol.trim(), unit: outputUnit, cumulative: win };
      if (incomeCol.trim()) measures.income = { alias: 'contracts', amount_column: incomeCol.trim(), unit: outputUnit, tax_included: false, cumulative: win };
    } else if (billedMode === 'rollup') {
      const latest = rollups.at(-1);
      if (!latest) throw new Error('请先点「生成收费汇总」，再运行合同到收款。');
      measures.billed = { source_kind: 'billing_rollup', dataset_id: latest.dataset_id };
      measures.collected = { source_kind: 'billing_rollup', dataset_id: latest.dataset_id };
    } else if (billedMode === 'dataset' && billedDatasetId) {
      measures.billed = { dataset_id: billedDatasetId, key_column: projectCol.trim() || '项目', amount_column: billedCol.trim(), unit: outputUnit, tax_included: true, cumulative: win };
    }

    const confirmedRules = ['proration', 'vacancy', 'tolerance', ...(taxRate.trim() ? ['tax_rate'] : [])];
    const spec: Record<string, unknown> = {
      period: win,
      as_of: asOf,
      output_unit: outputUnit,
      contracts: {
        dataset_id: contractDatasetId,
        columns: templateColumns ?? {
          project: projectCol.trim(),
          start: startCol.trim(),
          end: endCol.trim(),
          ...(areaCol.trim() ? { area: areaCol.trim() } : {}),
          ...(priceCol.trim() ? { price: priceCol.trim() } : {}),
          ...(annualCol.trim() ? { annual_amount: annualCol.trim(), annual_amount_unit: outputUnit } : {}),
        },
      },
      measures,
      proration: 'daily',
      vacancy: { mode: vacancyMode },
      ...(taxRate.trim() ? { tax_rate: taxRate.trim() } : {}),
      confirmed_rules: confirmedRules,
      ...(selectedTemplateId ? { save_settings_to_template_id: selectedTemplateId, contract_fee_items: feeItemsText.split(/[,，、;\n]+/).map((s) => s.trim()).filter(Boolean) } : {}),
    };
    const res = unwrap(await api.financeCall(taskId, 'contract-to-cash-run', spec)) as { execution_status: string; error?: string; project_count: number; unmatched_amount?: string };
    if (res.execution_status !== 'succeeded') throw new Error(res.error || '合同到收款计算失败');
    setHasSavedSettings(true);
    setSettingsOpen(false);
    setNotice(`合同到收款已算好：共 ${res.project_count} 个项目，未匹配金额 ${res.unmatched_amount ?? '0'} ${outputUnit}。`);
    await onCalculated();
  });

  const mapStatusText = singleTableMode
    ? templateColumns ? '仅计算合同应计费，不需要项目对照表' : '不需要（四类金额都在合同台账同一行）'
    : !mapState || mapState.status === 'none'
      ? '没有'
      : mapState.status === 'confirmed'
        ? `已确认第 ${mapState.confirmed_version?.version ?? mapState.current_version?.version ?? 1} 版`
        : `待确认（第 ${mapState.current_version?.version ?? 1} 版）`;

  const counts = mapState?.counts;
  const activeTemplate = mapState?.template;
  const totalPages = Math.max(1, Math.ceil((mapState?.total ?? 0) / PAGE_SIZE));
  const currentPage = Math.floor(offset / PAGE_SIZE);

  return <section className="analysis-c2c" aria-label="合同到收款">
    <div className="analysis-section-heading">
      <div>
        <span className="fnd-with-help">
          <h3><SectionIcon icon={RiFileExcel2Line} segment="operations" />合同到收款</h3>
          <HelpLink article="contract-to-cash" label="合同到收款与项目对照表" />
        </span>
        <p className="analysis-note">按项目核对合同应计费、账单、已收、确认收入和预算；各表项目名称不一致时先确认项目对照表。</p>
      </div>
      {!readOnly ? <AskLink ask="contract-to-cash" label="让助手整理并计算" disabled={Boolean(busy)} /> : null}
    </div>

    {error ? <p className="analysis-error" role="alert">{error}</p> : null}
    {notice ? <p className="analysis-note" role="status">{notice}</p> : null}

    {/* 块 1：项目对照表 */}
    <section className="analysis-c2c-card" aria-label="项目对照表">
      <div className="analysis-c2c-head">
        <div>
          <h4>项目对照表</h4>
          <p className="analysis-note">状态：{mapStatusText}</p>
        </div>
        {!singleTableMode && mapState ? <div className="analysis-c2c-chips">
          <NativeSelect aria-label="选择项目对照表模板" value={selectedTemplateId} disabled={Boolean(busy) || readOnly}
            onChange={(e) => {
              const next = e.target.value;
              setSelectedTemplateId(next);
              const found = mapState.templates.find((t) => t.id === next);
              if (found) { setRenameName(found.name); setRenameScope(found.scope); }
              void loadState({ templateId: next, offset: 0 });
            }}>
            <option value="">不套用模板</option>
            {mapState.templates.map((t) => (
              <option key={t.id} value={t.id}>
                {`套用：「${t.name}」第 ${t.latest?.version ?? 0} 版${t.disabled ? '（已停用）' : ''}`}
              </option>
            ))}
          </NativeSelect>
        </div> : null}
      </div>

      {!singleTableMode && activeTemplate ? <details className="analysis-details">
        <DisclosureSummary>模板：「{activeTemplate.name}」第 {activeTemplate.latest?.version ?? 0} 版（{activeTemplate.scope || '未填适用范围'}）</DisclosureSummary>
        <div className="analysis-c2c-form">
          <TextField label="模板名称" value={renameName} onChange={setRenameName} disabled={readOnly || Boolean(busy)} />
          <TextField label="适用范围" value={renameScope} onChange={setRenameScope} disabled={readOnly || Boolean(busy)} placeholder="如 华宸物业·海口" />
          {!readOnly ? <div className="analysis-actions">
            <Button variant="outline" size="sm" type="button" disabled={Boolean(busy) || !renameName.trim()}
              onClick={() => void runAction('模板改名', async () => {
                unwrap(await bridge()!.financeCall!(taskId, 'master-map-template-rename', { template_id: activeTemplate.id, name: renameName.trim(), scope: renameScope.trim() }));
                setNotice('模板已改名。');
                await loadState();
              })}>保存名称</Button>
            <Button variant="outline" size="sm" type="button" disabled={Boolean(busy)}
              onClick={() => void runAction('停用模板', async () => {
                unwrap(await bridge()!.financeCall!(taskId, 'master-map-template-disable', { template_id: activeTemplate.id, disabled: !activeTemplate.disabled }));
                setNotice(activeTemplate.disabled ? '模板已重新启用。' : '模板已停用，历史任务不受影响。');
                await loadState();
              })}>{activeTemplate.disabled ? '重新启用' : '停用模板'}</Button>
            <Button variant="outline" size="sm" type="button" disabled={Boolean(busy)}
              onClick={() => void runAction('删除模板', async () => {
                unwrap(await bridge()!.financeCall!(taskId, 'master-map-template-delete', { template_id: activeTemplate.id }));
                setSelectedTemplateId('');
                setNotice('模板已删除。');
                await loadState({ templateId: '' });
              })}>删除模板</Button>
          </div> : null}
        </div>
      </details> : null}

      {!singleTableMode && mapState?.by_source?.length ? <ul className="analysis-c2c-sources" aria-label="各来源匹配概况">
        {mapState.by_source.map((src) => <li key={src.source}>
          <strong>{src.label}</strong>
          {src.key_column ? <span>key 列：{src.key_column}</span> : null}
          <span>{src.key_count} 个 key</span>
          {!src.out_of_scope ? <>
            <span>已对应 {src.mapped_count ?? 0}</span>
            <span>待你选 {src.pending_count ?? 0}</span>
            <span className={(src.conflict_count ?? 0) > 0 ? 'analysis-c2c-conflict' : undefined}>冲突 {src.conflict_count ?? 0}</span>
            <span>未匹配金额 <Figure text={formatAmount(src.unmatched_amount ?? '0')} /></span>
          </> : <span>范围外（仅显示数量）</span>}
        </li>)}
      </ul> : null}

      {!singleTableMode && counts && counts.pending > 500 ? <p className="analysis-step-flag" role="note">
        <RiAlertLine size={14} aria-hidden />
        待处理共 {counts.pending} 条，建议用「导出 Excel → 线下填好 → 导入 Excel」批量完成。
      </p> : null}

      {!singleTableMode && mapState && mapState.status !== 'none' ? <>
        <div className="analysis-c2c-head">
          <div className="analysis-c2c-chips" role="group" aria-label="按状态筛选">
            {FILTER_CHIPS.map((chip) => (
              <Button key={chip.key} variant={filter === chip.key ? 'default' : 'outline'} size="sm" type="button"
                onClick={() => { setFilter(chip.key); setOffset(0); void loadState({ filter: chip.key, offset: 0 }); }}>
                {chip.label}
              </Button>
            ))}
          </div>
          <Input className="analysis-c2c-search" aria-label="搜索项目或来源 key" value={search} placeholder="搜索 key 或项目名"
            onChange={(e) => { setSearch(e.target.value); setOffset(0); void loadState({ search: e.target.value, offset: 0 }); }} />
        </div>

        {pageItems.length ? <>
          {!readOnly ? <div className="analysis-actions">
            <Button variant="outline" size="sm" type="button" disabled={selectedWithCandidate.length === 0}
              onClick={acceptSelectedCandidates}>
              接受所选的首选候选（{selectedWithCandidate.length} 条）
            </Button>
          </div> : null}
          <div className="fnd-table-scroll fnd-scroll-fade">
            <table className="analysis-table">
              <thead>
                <tr>
                  <th>
                    <Checkbox aria-label="全选本页"
                      checked={pageItems.length > 0 && pageItems.every((it) => checkedKeys.has(itemKey(it)))}
                      onCheckedChange={(checked) => {
                        setCheckedKeys(checked ? new Set(pageItems.map(itemKey)) : new Set());
                      }} />
                  </th>
                  <th>来源</th>
                  <th>来源 key</th>
                  <th>显示名</th>
                  <th className="num">金额</th>
                  <th>状态</th>
                  <th>标准项目 / 处理方式</th>
                </tr>
              </thead>
              <tbody>
                {pageItems.map((item) => {
                  const key = itemKey(item);
                  const edit = edits[key];
                  const st = statusLabel(item);
                  const currentVal = edit
                    ? (edit.treatment === 'exclude' ? '__EXCLUDE__' : edit.project_code)
                    : (item.treatment === 'exclude' ? '__EXCLUDE__' : (item.project_code ?? ''));
                  const reasonVal = edit ? edit.reason : (item.reason ?? '');
                  return <tr key={key}>
                    <td>
                      <Checkbox aria-label={`选择 ${item.key}`} checked={checkedKeys.has(key)}
                        onCheckedChange={(checked) => {
                          setCheckedKeys((prev) => {
                            const next = new Set(prev);
                            if (checked) next.add(key); else next.delete(key);
                            return next;
                          });
                        }} />
                    </td>
                    <td>{SOURCE_LABELS[item.source] ?? item.source}</td>
                    <td>{item.key}</td>
                    <td>{item.display_name || '—'}</td>
                    <td className="num">{item.amount != null ? <Figure text={formatAmount(item.amount)} /> : '—'}</td>
                    <td className={st.danger ? 'analysis-c2c-conflict' : undefined}>{st.text}</td>
                    <td>
                      <SearchableSelect label="" ariaLabel={`${item.key} 对应标准项目`} compact disabled={readOnly || Boolean(busy)}
                        value={currentVal} options={projectOptions} clearable placeholder={item.candidates?.[0] ? `候选：${item.candidates[0].project_name}` : '选择标准项目'}
                        onChange={(val) => applyLocalEdit(item, val)} />
                      {currentVal === '__EXCLUDE__' ? <Input aria-label={`${item.key} 不纳入原因`} value={reasonVal} disabled={readOnly}
                        placeholder="必填：不纳入原因" onChange={(e) => applyLocalEdit(item, '__EXCLUDE__', e.target.value)} /> : null}
                    </td>
                  </tr>;
                })}
              </tbody>
            </table>
          </div>
          {totalPages > 1 ? <div className="analysis-c2c-pager">
            <Button variant="outline" size="sm" type="button" disabled={currentPage === 0}
              onClick={() => { const next = Math.max(0, offset - PAGE_SIZE); setOffset(next); void loadState({ offset: next }); }}>上一页</Button>
            <span className="analysis-note">第 {currentPage + 1} / {totalPages} 页（共 {mapState.total} 条）</span>
            <Button variant="outline" size="sm" type="button" disabled={!mapState.has_more}
              onClick={() => { const next = offset + PAGE_SIZE; setOffset(next); void loadState({ offset: next }); }}>下一页</Button>
          </div> : null}
        </> : <p className="analysis-note">当前筛选条件下没有记录。</p>}
      </> : null}

      {!singleTableMode && !readOnly ? <>
        {!selectedTemplateId && mapState && mapState.status !== 'none' ? <div className="analysis-c2c-form">
          <TextField label="保存为模板名称（可选，下月复用）" value={templateName} onChange={setTemplateName} placeholder="如 华宸物业·海口" />
          <TextField label="适用范围" value={templateScope} onChange={setTemplateScope} placeholder="如 海口城市公司" />
        </div> : null}
        {counts ? <p className="analysis-note">
          还有 {counts.pending} 个没对应，确认后计为未匹配（合计 <Figure text={formatAmount(counts.unmatched_amount)} /> 元）。
        </p> : null}
        <div className="analysis-actions">
          <Button type="button" disabled={Boolean(busy) || !mapState?.current_version} onClick={() => void confirmMap()}>
            {busy === '确认对照表' ? '确认中…' : '确认对照表'}
          </Button>
          <Button variant="outline" type="button" disabled={Boolean(busy)} onClick={() => void importExcel()}>
            <RiUpload2Line size={14} aria-hidden />导入 Excel
          </Button>
          <Button variant="outline" type="button" disabled={Boolean(busy)} onClick={() => void exportExcel()}>
            <RiDownload2Line size={14} aria-hidden />导出 Excel
          </Button>
          <AskLink ask="master-map-organize" label="让助手整理" disabled={Boolean(busy)} />
        </div>
      </> : null}
    </section>

    {/* 块 2：计算设置与收费汇总 */}
    <section className="analysis-c2c-card" aria-label="计算设置与收费汇总">
      <div className="analysis-c2c-head">
        <div>
          <h4>计算设置与收费汇总</h4>
          {hasSavedSettings && !settingsOpen ? <p className="analysis-note">
            期间 {periodStart} 至 {periodEnd} · 统计日 {asOf} · 账单来源：{billedMode === 'same' ? templateColumns ? '仅计算合同应计费' : '合同台账同表' : billedMode === 'rollup' ? '已登记收费汇总' : '其他资料'} · 单位：{outputUnit}
          </p> : null}
        </div>
        <div className="analysis-actions">
          {hasSavedSettings && !settingsOpen && !readOnly ? <>
            <Button type="button" disabled={Boolean(busy)} onClick={() => void runContractToCash()}>
              <RiRefreshLine size={14} aria-hidden />{busy === '计算合同到收款' ? '计算中…' : '按这个设置重算'}
            </Button>
            <Button variant="outline" size="sm" type="button" onClick={() => setSettingsOpen(true)}>修改设置</Button>
          </> : null}
        </div>
      </div>

      {settingsOpen ? <>
        <div className="analysis-c2c-form">
          <FieldShell label="合同台账资料">
            <NativeSelect aria-label="合同台账资料" value={contractDatasetId} onChange={(e) => setContractDatasetId(e.target.value)} disabled={readOnly}>
              <option value="">选择合同台账</option>
              {tableDatasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </NativeSelect>
          </FieldShell>
          <FieldShell label="账单与已收来源">
            <NativeSelect aria-label="账单与已收来源" value={billedMode} onChange={(e) => setBilledMode(e.target.value as 'same' | 'rollup' | 'dataset')} disabled={readOnly}>
              <option value="same">{templateColumns ? '仅计算合同应计费' : '同合同台账（不需要对照表）'}</option>
              <option value="rollup">收费明细汇总（经理按白名单生成）</option>
              <option value="dataset">其他资料表</option>
            </NativeSelect>
          </FieldShell>
          {billedMode === 'dataset' ? <FieldShell label="账单资料表">
            <NativeSelect aria-label="账单资料表" value={billedDatasetId} onChange={(e) => setBilledDatasetId(e.target.value)} disabled={readOnly}>
              <option value="">选择账单资料</option>
              {tableDatasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </NativeSelect>
          </FieldShell> : null}
          <DateInput label="期间起" value={periodStart} onChange={setPeriodStart} disabled={readOnly} />
          <DateInput label="期间止" value={periodEnd} onChange={setPeriodEnd} disabled={readOnly} />
          <DateInput label="统计日" value={asOf} onChange={setAsOf} disabled={readOnly} />
          <FieldShell label="输出单位">
            <NativeSelect aria-label="输出单位" value={outputUnit} onChange={(e) => setOutputUnit(e.target.value as '元' | '万元')} disabled={readOnly}>
              <option value="万元">万元</option>
              <option value="元">元</option>
            </NativeSelect>
          </FieldShell>
          <FieldShell label="空置口径">
            <NativeSelect aria-label="空置口径" value={vacancyMode} onChange={(e) => setVacancyMode(e.target.value as 'charge' | 'none' | 'ratio')} disabled={readOnly}>
              <option value="charge">照收（空置在减免体现）</option>
              <option value="none">不收（应计扣空置）</option>
              <option value="ratio">按比例</option>
            </NativeSelect>
          </FieldShell>
          <TextField label="税率（可选，留空不比较收入）" value={taxRate} onChange={setTaxRate} placeholder="如 0.06" disabled={readOnly} />
        </div>

        {templateColumns && <p className="analysis-note">已按 T3 合同台账匹配列，年化合同额按{String(selectedLedger?.metadata.unit)}读取。台账中的账单、实收、收入和应收余额仅供核对。可另选收费汇总或其他资料。</p>}
        <details className="analysis-details">
          <DisclosureSummary>列对应设置（支持原表头名）</DisclosureSummary>
          <div className="analysis-c2c-form">
            {templateColumns ? <p>{Object.values(templateColumns).join('、')}</p> : <>
            <TextField label="项目列" value={projectCol} onChange={setProjectCol} disabled={readOnly} />
            <TextField label="合同起始日列" value={startCol} onChange={setStartCol} disabled={readOnly} />
            <TextField label="合同到期日列" value={endCol} onChange={setEndCol} disabled={readOnly} />
            <TextField label="面积列" value={areaCol} onChange={setAreaCol} disabled={readOnly} />
            <TextField label="单价列" value={priceCol} onChange={setPriceCol} disabled={readOnly} />
            <TextField label="年化合同额列" value={annualCol} onChange={setAnnualCol} disabled={readOnly} />
            </>}
            {templateColumns && billedMode === 'dataset' && <TextField label="账单项目列" value={projectCol} onChange={setProjectCol} disabled={readOnly} />}
            {billedMode === 'dataset' || (!templateColumns && billedMode === 'same') ? <>
              <TextField label="账单金额列" value={billedCol} onChange={setBilledCol} disabled={readOnly} />
              {billedMode === 'same' && <>
              <TextField label="已收金额列" value={collectedCol} onChange={setCollectedCol} disabled={readOnly} />
              <TextField label="确认收入列" value={incomeCol} onChange={setIncomeCol} disabled={readOnly} />
              </>}
            </> : null}
          </div>
        </details>

        {billedMode === 'rollup' || confirmedReceivable ? <div className="analysis-c2c-rollup-row">
          <TextField label="收费项目白名单（只放基础物业费，顿号或逗号分隔）" value={feeItemsText} onChange={setFeeItemsText} disabled={readOnly} />
          {!readOnly ? <Button variant="outline" type="button" disabled={Boolean(busy) || !confirmedReceivable || !confirmedReceipt}
            onClick={() => void generateBillingRollup()}>
            {busy === '生成收费汇总' ? '生成中…' : '生成收费汇总'}
          </Button> : null}
        </div> : null}

        {rollups.length ? <p className="analysis-note">
          已登记收费汇总：{rollups.length} 份；最新截至 {rollups.at(-1)!.as_of}（{rollups.at(-1)!.totals.projects} 个项目，账单净额 <Figure text={formatAmount(rollups.at(-1)!.totals.billed_net)} /> 元
          {rollups.at(-1)!.staleness?.stale ? ' · 已过期，请重新生成' : ''}）。
        </p> : null}

        {!readOnly ? <div className="analysis-actions">
          <Button type="button" disabled={Boolean(busy) || !contractDatasetId} onClick={() => void runContractToCash()}>
            <RiCalculatorLine size={14} aria-hidden />{busy === '计算合同到收款' ? '计算中…' : '开始计算合同到收款'}
          </Button>
          <AskLink ask="contract-to-cash" label="让助手提议设置" disabled={Boolean(busy)} />
        </div> : null}
      </> : null}
    </section>
  </section>;
}
