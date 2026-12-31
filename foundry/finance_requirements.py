"""Versioned task obligations, independent of the draft's chosen executions."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from foundry.analysis import _new, _safe_text, _hash
from foundry.contract_to_cash import C2C_ENGINE_AMOUNTS
from foundry.errors import FoundryError
from foundry.locking import exclusive

ITEM_ID = re.compile(r'^[A-Za-z0-9_\-]{1,80}$')
COMPARISON_COMMON_SCOPE_KEYS = {
    'tenant_id', 'ledger', 'ledger_id', 'organization', 'organization_id', 'currency', 'unit'
}
SCOPE_CONTROL_KEYS = {
    'actual', 'actual_scope', 'baseline', 'baseline_scope', 'budget', 'budget_scope',
    'source', 'source_scope', 'comparison_scope',
    'baseline_period', 'comparison_period', 'period_baseline', 'baseline_scenario',
}
METRIC_LABELS = {
    'profit': (
        'profit', 'management_profit', 'operating_profit', 'gross_profit', 'net_profit',
        'operating_profit_ex_other_income', '利润', '管理利润', '管理利润合计', '营业利润', '毛利', '净利润',
    ),
    'revenue': ('revenue', 'operating_revenue', '收入', '营业收入'),
    'cost': ('cost', 'operating_cost', '营业成本', '成本'),
    'expense': ('expense', 'period_expense', 'total_expense', '费用', '期间费用', '总费用'),
    'ratio': ('ratio', 'rate', 'achievement_ratio', 'attainment_rate', '达成率', '比率'),
    'other_income': ('other_income', 'other_gains', 'other_income_and_gains_4items', '其他收益', '其他损益'),
}
RATIO_SCENARIOS = {
    'achievement_ratio', 'achievement_ratio_estimate',
    'attainment_rate', 'attainment_ratio',
    'completion_rate',
    'actual_budget_ratio', 'actual_to_budget',
    'budget_phase_ratio',
    'ratio',
}
PRICE_QUANTITY_METHODS = {'quantity_then_price', 'base_weights_with_interaction', 'volume_mix_price'}
VOLUME_MIX_PRICE_COLUMNS = ('total_variance', 'volume_contribution', 'mix_contribution', 'price_contribution')
PRICE_QUANTITY_REQUIRED_COLUMNS = (
    'total_variance', 'quantity_contribution', 'price_contribution', 'interaction'
)
RESULT_SET_METRICS = {'control_totals'}
INTENT_DIMENSION_KEYS = {'dimension', 'scenario_compare'}
# The P&L lines whose amounts need engine closure or a source recipe (decision 1); the finance engine's plain
# output of these lines does not count (run_metric management_pnl rows never close, and run_metric account_total
# answers only an item named after a ledger account, see _native_account_item).
CLOSED_EVIDENCE_METRICS = {'profit', 'revenue', 'cost', 'expense'}
# Amounts that only engine closure or a source recipe answer: the four P&L lines and the price-quantity
# bridge (price_quantity, price_volume …), which only the finance engine's explain_variance bridge closes.
# Engine or aggregate output of these names is not their answer.
CLOSURE_OR_RECIPE_AMOUNTS = CLOSED_EVIDENCE_METRICS | {'price_quantity'}
# The amount gate is inverted: every item is an amount unless it is a known non-amount (below). The item
# metric is free text, so these stems and tokens only pick the P&L class used in guidance (利润总额 → profit,
# NetProfit → profit); a name they miss is still gated, as the plain class 'amount'.
AMOUNT_LABEL_STEMS = (
    ('profit', ('利润', '毛利', '净利', '净收益', '盈利', '亏损')),
    ('revenue', ('收入', '营收', '营业额', '销售额')),
    ('cost', ('成本',)),
    # 管理费/销售费/财务费/研发费 are the same expense lines written without 用.
    ('expense', ('费用', '管理费', '销售费', '财务费', '研发费')),
)
AMOUNT_LABEL_TOKENS = {
    'profit': 'profit', 'profits': 'profit', 'ebit': 'profit', 'ebitda': 'profit', 'earnings': 'profit',
    'revenue': 'revenue', 'revenues': 'revenue', 'sales': 'revenue',
    'cost': 'cost', 'costs': 'cost', 'cogs': 'cost',
    'expense': 'expense', 'expenses': 'expense', 'opex': 'expense',
}
AMOUNT_LABEL_TOKEN_PAIRS = {
    ('net', 'income'): 'profit', ('operating', 'income'): 'profit',
    ('gross', 'income'): 'profit', ('pretax', 'income'): 'profit',
}
# Known non-amounts, the only items the gate exempts: ratios (decision 4 keeps their phase-1 script rule),
# counts and physical quantities. They are recognised by the head of the name (its last word), so 汇率损益
# or business_units_revenue stay amounts; an unrecognised name is never exempt.
NON_AMOUNT_METRICS = frozenset({'ratio'})
RATIO_LABEL_SUFFIXES = ('率', '占比', '比例', '比重', '比率', '倍数', '%', '％')
QUANTITY_LABEL_SUFFIXES = ('数量', '销量', '销售量', '件数', '台数', '人数', '户数', '次数', '个数', '天数', '面积')
RATIO_HEAD_TOKENS = frozenset({'ratio', 'ratios', 'rate', 'rates', 'pct', 'percent', 'percentage'})
QUANTITY_HEAD_TOKENS = frozenset({
    'volume', 'volumes', 'quantity', 'quantities', 'qty', 'units', 'count', 'counts', 'headcount',
    'days', 'area', 'sqm',
})
# A count, quantity or area head exempts a name only when nothing else in it names an amount: price_quantity,
# sales_price_volume and 价量 are price-volume bridges, revenue_by_area and 收入按面积 split an amount by area.
# Only `sales` right before the head is a qualifier of the quantity (sales_volume, sales_units).
AMOUNT_MARKER_WORDS = frozenset({'price', 'prices', 'pricing', 'amount', 'amounts', 'value', 'values'})
AMOUNT_MARKER_STEMS = ('价', '金额')
QUANTITY_QUALIFIERS = frozenset({'sales'})

# Amounts outside the four P&L lines that a finance-engine run states itself (see NATIVE_METRICS).
ENGINE_OUTPUT_AMOUNTS = {
    'open_amount': {'tool': 'finance_scenario_run', 'scenario_kind': 'receivables_aging', 'column': 'open_amount'},
    'closing_cash': {'tool': 'finance_scenario_run', 'scenario_kind': 'cash_13_weeks', 'column': 'closing_cash'},
    **{column: {'tool': 'finance_scenario_run', 'scenario_kind': 'contract_to_cash', 'column': column}
       for column in C2C_ENGINE_AMOUNTS},
    **{column: {'tool': 'explain_variance', 'column': column} for column in (
        'amount_change', 'total_variance', 'quantity_contribution', 'price_contribution', 'interaction', 'residual')},
}
PROFIT_BRIDGE_REQUIRED_LINES = ('revenue', 'cost', 'expense', 'profit')
VARIANCE_RESULT_DOMAIN = 'foundry.finance.variance.v1'
CONTROL_TOTAL_COMPARISON_GRAIN_KEYS = (
    'ledger', 'ledger_id', 'organization', 'organization_id', 'period', 'currency', 'unit',
    'management_account', 'account_id', 'account_code',
)
# Hierarchy levels say how far to drill, not which result row answers; a row cannot carry them. Only the
# drilldown key PR #17 told writers to stamp on rows is one (decision 1): a key named level, breakdown,
# group_by, hierarchy or granularity may be a real row column (a 职级 column), and filters rows as on main.
HIERARCHY_DIMENSION_KEYS = frozenset({'drilldown', 'drill_down'})
# The scope card's 粒度 (scope.granularity) describes the analysis; neither it nor a drilldown level filters rows.
SCOPE_NON_FILTER_KEYS = HIERARCHY_DIMENSION_KEYS | {'granularity'}
# Book identity a run without finance_scope proves by its bound snapshot hashes, not by row text.
LEDGER_IDENTITY_KEYS = frozenset({'ledger', 'ledger_id', 'tenant_id'})
# A ratio has no money unit or currency; the shared scope's unit/currency only constrain amounts.
AMOUNT_ONLY_SCOPE_KEYS = frozenset({'unit', 'currency'})
GRAIN_KEYS = ('organization', 'period', 'scenario')
GRAIN_LISTS = (('organization', 'organizations'), ('period', 'periods'), ('scenario', 'scenarios'))
GRAIN_BASIS_KINDS = ('estimate', 'unavailable')
# Evidence classes that answer an amount; an estimate only ever reaches `estimated`.
SOURCE_EVIDENCE_BASES = frozenset({'engine_closed', 'source_value', 'source_calculation'})
# Location statuses that count for a grain; a grain is only as good as every value the draft cites for it.
COUNTED_STATUSES = frozenset({'answered', 'estimated'})
# Blockers only the manager can clear; everything else stays a repairable gap. Which data a requirement is
# bound to is the manager's call, so bindings the engine reads no rows from are hers to change.
MANAGER_BLOCKERS = frozenset({'structure_pending_confirmation', 'bindings_without_engine_rows'})


def _canonical_metric_name(metric):
    from foundry.finance_requirement_support import canonical_metric
    return canonical_metric(metric)


def _canonical_method_name(method):
    from foundry.finance_requirement_support import canonical_method
    return canonical_method(method)


def _assess_requirement_support(analysis, spec):
    from foundry.finance_requirement_support import assess_requirement_support
    return assess_requirement_support(analysis, spec)


def requirements_readable(record, allowed):
    """Whether a reader with snapshot ceiling ``allowed`` (None: the manager) may read this requirements version."""
    if allowed is None:
        return True
    bindings = record.get('bindings')
    bindings = {} if bindings is None else bindings
    # Bindings map aliases to snapshot ids; a version holding anything else (an empty list included) no session reads.
    return (isinstance(bindings, dict) and all(isinstance(value, str) for value in bindings.values())
            and set(bindings.values()) <= set(allowed))


def latest_requirements(analysis, allowed=None):
    """The task's current requirements version; for a session (``allowed``, its snapshot ceiling) the newest one it
    may read, as analysis_requirements_list names its current one."""
    records = [record for record in analysis._list('requirements') if requirements_readable(record, allowed)]
    return records[-1] if records else None


def save_requirements(analysis, spec, *, _context_scopes=None, _allowed=None):
    """`_context_scopes` are the scopes of the finance context the caller loaded for spec['context_id']
    (finance_service); a spec cannot supply them."""
    prepared = prepare_requirements(analysis, spec, _context_scopes=_context_scopes, _allowed=_allowed)
    question, scope, bindings = prepared['question'], prepared['scope'], prepared['bindings']
    normalized, selection = prepared['items'], prepared['selection']
    # Read before taking the task lock: scanning workbook text is slow and only ever warns.
    warnings = [*prepared['warnings'], *_organization_warnings(analysis, normalized, bindings)]
    with exclusive(analysis.task.lock_path, timeout=10):
        parent, removed, reason = _version_change(analysis, spec, normalized)
        assessed_spec = {**spec, 'question': question, 'scope': scope, 'items': normalized, 'bindings': bindings}
        from foundry.finance_professional import validate_requirement_identity, valid_rule_identity
        identity = validate_requirement_identity(analysis, assessed_spec, allowed=_allowed)
        from foundry.finance_requirement_semantics import requirement_semantics
        semantics = requirement_semantics(analysis, {**assessed_spec, 'removed_item_ids': removed})
        if identity and not valid_rule_identity((semantics.get('semantic_basis') or {}).get('professional_identity')):
            raise FoundryError('professional_identity_invalid: source or context identity became unavailable; '
                               'restore the complete required_bindings before registering requirements')
        record = _new(analysis.task, **semantics, question=question, scope=scope, bindings=bindings, context_id=spec.get("context_id"),
                      items=normalized, parent_id=(parent or {}).get('id'),
                      removed_item_ids=removed, change_reason=reason, selection=selection,
                      support=_assess_requirement_support(analysis, assessed_spec),
                      **({'authoring_warnings': warnings} if warnings else {}),
                      content_hash=_hash({'question': question, 'scope': scope, 'items': normalized, 'bindings': bindings}))
        return analysis._write_locked(analysis._object_path('requirements', record['id']), record)


def _validate_template_metric_identity(item_id, metric, dimensions):
    from foundry.finance_driver_templates import OUTPUT_SEMANTICS, TEMPLATE_ID

    # A closed template pin constrains its output identity; it cannot rename an
    # obligation. Generic metric pins and unsupported obligations remain valid.
    if (dimensions.get('template_id') != TEMPLATE_ID or 'metric_key' not in dimensions
            or dimensions['metric_key'] == metric):
        return
    pin = dimensions['metric_key']
    canonical = pin if isinstance(pin, str) and pin in OUTPUT_SEMANTICS else metric
    hint = (f"if the intended output is {canonical!r}, set metric and dimensions.metric_key both to {canonical!r}; "
            if canonical in OUTPUT_SEMANTICS else '')
    raise FoundryError(
        f"requirement {item_id!r}: template {TEMPLATE_ID!r} metric={metric!r} conflicts with "
        f"dimensions.metric_key={pin!r}; {hint}canonical output identities: {', '.join(OUTPUT_SEMANTICS)}. "
        "Use the same exact output identity in both fields; use label for descriptive wording."
    )


def prepare_requirements(analysis, spec, *, _context_scopes=None, _allowed=None):
    """Validate and normalize a requirements spec without writing anything; raises what save would refuse.

    circle-select calls it before writing its child context, so a refused save leaves nothing behind.
    The version checks run again under the task lock when the record is written.
    """
    if not isinstance(spec, dict):
        raise FoundryError('analysis requirements must be an object')
    question = _safe_text(spec.get('question'), 'requirements question', required=True, maximum=10000)
    scope = spec.get('scope', {})
    items = spec.get('items')
    bindings = spec.get('bindings', {})
    selection = _selection(spec.get('selection'))
    if not isinstance(scope, dict) or not isinstance(bindings, dict):
        raise FoundryError('requirements scope and bindings must be objects')
    _validate_purpose_scope(analysis, scope, bindings)
    if not isinstance(items, list) or len(items) > 100:
        raise FoundryError('requirements items must be an array of at most 100 items')
    normalized = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not ITEM_ID.fullmatch(item['id']):
            raise FoundryError('requirement item requires a stable id')
        if item['id'] in seen:
            raise FoundryError('requirement item ids must be unique')
        seen.add(item['id'])
        metric = _safe_text(item.get('metric'), 'requirement metric', required=True, maximum=200)
        dimensions = item.get('dimensions', {})
        periods = item.get('periods', [])
        organizations = item.get('organizations', [])
        scenarios = item.get('scenarios', [])
        if not isinstance(dimensions, dict) or not isinstance(item.get('requires_drilldown', False), bool):
            raise FoundryError('invalid requirement dimensions or drilldown flag')
        _validate_template_metric_identity(item['id'], metric, dimensions)
        if isinstance(dimensions.get('period'), (list, tuple, set, frozenset, dict)):
            raise FoundryError('requirement dimensions.period must be a scalar; use periods for a set')
        if periods in (None, ''):
            periods = []
        if (
            not isinstance(periods, list)
            or len(periods) > 120
            or any(not isinstance(period, str) or not period.strip() for period in periods)
        ):
            raise FoundryError('requirement periods must be an array of non-empty strings')
        periods = list(dict.fromkeys(period.strip() for period in periods))
        if periods and scope.get('period') not in (None, '') and periods != [scope['period']]:
            raise FoundryError('requirement periods conflict with scope.period; set common period only when every item shares it')
        if organizations in (None, ''):
            organizations = []
        if (
            not isinstance(organizations, list)
            or len(organizations) > 100
            or any(not isinstance(organization, str) or not organization.strip() for organization in organizations)
        ):
            raise FoundryError('requirement organizations must be an array of non-empty strings')
        organizations = list(dict.fromkeys(organization.strip() for organization in organizations))
        if organizations and scope.get('organization') not in (None, ''):
            if organizations != [scope['organization']]:
                raise FoundryError('requirement organizations conflict with scope.organization; set common organization only when every item shares it')
        if scenarios in (None, ''):
            scenarios = []
        if (
            not isinstance(scenarios, list)
            or len(scenarios) > 100
            or any(not isinstance(scenario, str) or not scenario.strip() for scenario in scenarios)
        ):
            raise FoundryError('requirement scenarios must be an array of non-empty strings')
        scenarios = list(dict.fromkeys(scenario.strip() for scenario in scenarios))
        if scenarios and scope.get('scenario') not in (None, ''):
            if scenarios != [scope['scenario']]:
                raise FoundryError('requirement scenarios conflict with scope.scenario; set common scenario only when every item shares it')
        from foundry.finance_requirement_support import canonical_dimensions
        normalized_item = {'id': item['id'], 'metric': metric,
                           'label': _safe_text(item.get('label', metric), 'requirement label', maximum=500),
                           'dimensions': canonical_dimensions(dimensions),
                           'requires_drilldown': item.get('requires_drilldown', False)}
        if periods:
            normalized_item['periods'] = periods
        if organizations:
            normalized_item['organizations'] = organizations
        if scenarios:
            normalized_item['scenarios'] = scenarios
        grain_basis = _grain_basis(item.get('grain_basis'), normalized_item)
        if grain_basis:
            normalized_item['grain_basis'] = grain_basis
        normalized.append(normalized_item)
    parent = _parent_record(analysis, spec.get('parent_id'), _allowed)
    normalized, carried_over = _drop_carried_over_hierarchy(parent, normalized)
    hierarchy = {item['id']: _hierarchy_dimensions(item) for item in normalized if _hierarchy_dimensions(item)}
    if hierarchy:
        _reject_hierarchy_dimensions(normalized, hierarchy)
    scope, scope_dropped = _scope_hierarchy(analysis, spec.get('parent_id'), scope, _context_scopes, _allowed)
    _version_change(analysis, spec, normalized)
    from foundry.finance_professional import validate_requirement_identity
    validate_requirement_identity(analysis, {**spec, 'items': normalized, 'bindings': bindings}, allowed=_allowed)
    return {'question': question, 'scope': scope, 'items': normalized, 'bindings': bindings,
            'selection': selection, 'warnings': [*carried_over, *scope_dropped]}


def _validate_purpose_scope(analysis, scope, bindings):
    """A reporting use is question text; a real source ``purpose`` stays a filter.

    Refusing the ambiguous registration is deliberate: removing a key here could
    silently expand the requested population. Existing records are not rewritten.
    """
    def contains_purpose(value):
        return isinstance(value, dict) and ('purpose' in value or any(
            contains_purpose(child) for child in value.values() if isinstance(child, dict)))

    if not contains_purpose(scope):
        return
    for dataset_id in bindings.values():
        try:
            dataset = analysis.read_dataset(dataset_id)
            if any(isinstance(column, dict) and column.get('name') == 'purpose'
                   for column in dataset.get('schema', [])):
                return
        except (FoundryError, OSError, ValueError, KeyError, TypeError):
            continue
    raise FoundryError(
        'requirements scope.purpose has no verified bound source field; put reporting purpose in question, '
        'or bind a source declaring the real purpose dimension. Keep all original requirements and sources; '
        'save a valid requirements version before calculations or diagnostics.'
    )


def _version_change(analysis, spec, items):
    """The parent this save must name and the item ids it removes; save calls it again under the task lock."""
    parent = latest_requirements(analysis)
    if parent and spec.get('parent_id') != parent['id']:
        raise FoundryError('requirements update must reference the latest version')
    if not parent and spec.get('parent_id'):
        raise FoundryError('requirements parent does not exist')
    newly_removed = {item['id'] for item in (parent or {}).get('items', [])} - {item['id'] for item in items}
    removed = sorted(set((parent or {}).get('removed_item_ids', [])) | newly_removed)
    reason = _safe_text(spec.get('change_reason', ''), 'requirements change reason', maximum=2000)
    if newly_removed and not reason.strip():
        raise FoundryError('removing requirements requires a change reason')
    return parent, removed, reason


def _hierarchy_dimensions(item):
    dimensions = item.get('dimensions') if isinstance(item.get('dimensions'), dict) else {}
    return {key: value for key, value in dimensions.items() if str(key).strip().lower() in HIERARCHY_DIMENSION_KEYS}


def _without_hierarchy(item):
    keys = _hierarchy_dimensions(item)
    return {**item, 'dimensions': {key: value for key, value in item.get('dimensions', {}).items() if key not in keys}}


def _parent_record(analysis, parent_id, allowed=None):
    """A version a session (``allowed``) may not read is read as a missing one: it neither shows nor changes what
    the session saves."""
    if not parent_id:
        return None
    try:
        record = analysis._get('requirements', parent_id)
    except FoundryError:
        return None  # the version check under the task lock reports a missing parent
    return record if requirements_readable(record, allowed) else None


def _version_record(analysis, version_id, versions=None):
    """The requirements version ``version_id`` names, or None for one that does not read. ``versions`` (id to record,
    None for one that does not read), when given, is shared by the reads of one listing, so each is read once."""
    if not version_id:
        return None
    if versions is not None and version_id in versions:
        return versions[version_id]
    try:
        record = analysis._get('requirements', version_id)
    except FoundryError:
        record = None
    if versions is not None:
        versions[version_id] = record
    return record


def _readable_lineage(analysis, record, allowed, versions=None):
    """The versions before ``record`` a reader whose snapshot ceiling is ``allowed`` may read, parent first, and
    whether its lineage holds one it may not read. A session passes over such a version as one never saved: a save
    there would have named the newest version it may read (_version_change), so the version after it reads as that
    one's child. A missing version ends the walk and counts as one it may not read. ``versions`` as for
    _version_record."""
    chain, seen, hidden = [], {record.get('id')}, False
    parent_id = record.get('parent_id')
    while parent_id and parent_id not in seen:
        seen.add(parent_id)
        parent = _version_record(analysis, parent_id, versions)
        if parent is None:
            return chain, True
        if requirements_readable(parent, allowed):
            chain.append(parent)
        else:
            hidden = True
        parent_id = parent.get('parent_id')
    return chain, hidden


def _drop_carried_over_hierarchy(parent, items):
    """Drop a hierarchy level an item carries over unchanged from its parent record ``parent`` (saved before phase 1;
    None for none), and record every legacy level the new version no longer has.

    The scope card carries items over unchanged and cannot edit them; circle-select and a resubmitted
    refusal's suggested_items arrive already without the level. Either way the dropped level is recorded
    as an authoring warning on the new version. Levels are compared one key at a time, so a sibling the panel
    pruned (a null value) or the writer removed does not turn the untouched one into a new level. A key the
    writer adds or changes is still refused, and only it is named.
    """
    previous = {item.get('id'): item for item in (parent or {}).get('items') or [] if isinstance(item, dict)}
    if not any(_hierarchy_dimensions(item) for item in previous.values()):
        return items, []
    kept, warnings = [], []
    for item in items:
        keys = _hierarchy_dimensions(item)
        legacy = _hierarchy_dimensions(previous.get(item['id']) or {})
        carried = {key for key, value in keys.items() if key in legacy and legacy[key] == value}
        if legacy and (carried or not keys):
            dropped = {key: value for key, value in legacy.items() if value not in (None, '')}
            if dropped:
                named = '、'.join(f'{key}={value}' for key, value in dropped.items())
                warnings.append({'code': 'hierarchy_dimension_dropped', 'requirement_item_id': item['id'],
                                 'keys': dropped,
                                 'message': f'旧版要求的维度 {named} 是下钻层级，不是结果行字段，新版已去掉；'
                                            '如需按下钻对象逐一作答，请把它们列入 organizations 或另立要求项。'})
            item = {**item, 'dimensions': {key: value for key, value in item.get('dimensions', {}).items()
                                           if key not in carried}}
        kept.append(item)
    return kept, warnings


def _dropped_hierarchy(analysis, latest, allowed=None, versions=None):
    """{item id: levels} an earlier version of this requirement held for an item the latest version still
    lists without them. For a session (``allowed``), a version it may not read is passed over as one never saved
    and a missing one ends the walk (_readable_lineage). ``versions`` as for _version_record.

    A save refuses every newly written level, so any level an earlier version held is a legacy one (PR #17),
    and a version without it asks for less than the user did: like a removed item, the original requirement
    stays incomplete, whichever save (the manager's scope card or panel, 改口径, the assistant's resubmitted
    suggested_items) dropped it.
    """
    current = {item['id']: _hierarchy_dimensions(item) for item in latest.get('items') or [] if isinstance(item, dict)}
    dropped = {}
    for record in _readable_lineage(analysis, latest, allowed, versions)[0]:
        for item in record.get('items') or []:
            if not isinstance(item, dict) or item.get('id') not in current:
                continue
            for key, value in _hierarchy_dimensions(item).items():
                if value not in (None, '') and current[item['id']].get(key) != value:
                    dropped.setdefault(item['id'], {}).setdefault(key, value)
    return dropped


# The scope card's 粒度 (scope.granularity) describes the analysis and is kept; it never filters rows
# (_item_scope, _row_scope). A drilldown key in scope is a drilldown moved out of dimensions.
SCOPE_REFUSED_HIERARCHY_KEYS = HIERARCHY_DIMENSION_KEYS


def _scope_levels(values):
    return {key: value for key, value in (values or {}).items()
            if str(key).strip().lower() in SCOPE_REFUSED_HIERARCHY_KEYS} if isinstance(values, dict) else {}


def _earlier_scope_levels(analysis, parent_id, allowed=None):
    """Every (key, value) hierarchy level held by the parent version or any version before it. For a session
    (``allowed``), a parent it may not read reads as a missing one, and a version before it that it may not read is
    passed over as one never saved (_readable_lineage).

    A client that loaded a legacy record (the scope card loads once) may resend a level that an earlier save
    already dropped; that is the same legacy level, not a newly written one.
    """
    import json

    held = set()
    parent = _parent_record(analysis, parent_id, allowed)
    for record in [parent, *_readable_lineage(analysis, parent, allowed)[0]] if parent else []:
        held.update((key, json.dumps(value, sort_keys=True, ensure_ascii=False, default=str))
                    for key, value in _scope_levels(record.get('scope')).items())
    return held


def _level_key(key, value):
    import json

    return key, json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _scope_hierarchy(analysis, parent_id, scope, context_scopes=None, allowed=None):
    """Refuse a hierarchy level newly written into scope, as for dimensions; drop and record one carried
    over from the parent version, resent after an earlier version dropped it, or seeded from the finance
    context the requirement is saved with (RequirementsPanel seeds its scope from the context's scope and
    has no field for the level; finance_context_save accepts any key)."""
    import json

    written = _scope_levels(scope)
    legacy = _scope_levels((_parent_record(analysis, parent_id, allowed) or {}).get('scope'))
    earlier = _earlier_scope_levels(analysis, parent_id, allowed) if written else set()
    held = {_level_key(key, value) for context_scope in context_scopes or () for key, value in _scope_levels(context_scope).items()}
    from_context = {key: value for key, value in written.items()
                    if _level_key(key, value) in held and _level_key(key, value) not in earlier}
    new = {key: value for key, value in written.items()
           if _level_key(key, value) not in earlier and key not in from_context}
    if new:
        suggested = {key: value for key, value in scope.items() if key not in written}
        named = ', '.join(f'{key}={value}' for key, value in new.items())
        error = FoundryError(
            f'requirement scope holds hierarchy levels, not result-row filters ({named}). List each drilldown '
            'target in organizations or save it as its own item; use requires_drilldown for per-cell source '
            'tracing. suggested_scope=' + json.dumps(suggested, ensure_ascii=False)
        )
        error.details = {'code': 'requirement_scope_not_row_filter', 'keys': sorted(new), 'suggested_scope': suggested}
        raise error
    dropped = {key: value for key, value in {**legacy, **written}.items() if key not in from_context}
    warnings = []
    if dropped:
        warnings.append(_scope_dropped_warning(dropped))
    if from_context:
        named = '、'.join(f'{key}={value}' for key, value in from_context.items())
        warnings.append({'code': 'hierarchy_scope_dropped', 'keys': from_context, 'source': 'finance_context',
                         'message': f'财务口径范围里的 {named} 是下钻层级，不是结果行字段，要求范围不带它；'
                                    '如需按下钻对象逐一作答，请把它们列入 organizations 或另立要求项。'})
    if not warnings:
        return scope, []
    return {key: value for key, value in scope.items() if key not in written}, warnings


def _scope_dropped_warning(dropped):
    """The authoring warning for the legacy scope levels a version dropped (carried over or resent from an earlier
    version)."""
    named = '、'.join(f'{key}={value}' for key, value in dropped.items())
    return {'code': 'hierarchy_scope_dropped', 'keys': dropped,
            'message': f'旧版要求范围里的 {named} 是下钻层级，不是结果行字段，新版已去掉；'
                       '如需按下钻对象逐一作答，请把它们列入 organizations 或另立要求项。'}


def _lineage_in_view(analysis, record, allowed, versions=None):
    """What requirements version ``record`` took from the versions before it, as a session whose snapshot ceiling is
    ``allowed`` reads it; None when its lineage holds no version the session may not read, so it reads as stored.
    ``versions`` as for _version_record.

    The session reads the version as saved after only the versions it may read (_readable_lineage), and each field
    read from the others narrows: parent_id is the nearest version it may read, or none. The first version it may read
    removed nothing, and each after it removed what its parent removed and the items it dropped, as _version_change
    recorded them (never more than stored); semantic_basis carries the same ids, and where it holds fewer, the
    semantic fingerprint is its hash, as the stored one is the stored basis's (requirement_semantics). Authoring
    warnings read as a save naming that parent would have recorded them. A hierarchy_dimension_dropped warning stands
    only when the stored parent is one it may read (_drop_carried_over_hierarchy read the parent's items); past one it
    may not read, the version records the levels the parent it reads held in its items. A hierarchy_scope_dropped
    warning keeps the levels a version it may read held (_earlier_scope_levels), and past such a parent the levels the
    parent it reads held in its scope (_scope_hierarchy). A level dropped because the finance context held it stands.
    """
    chain, hidden = _readable_lineage(analysis, record, allowed, versions)
    if not hidden:
        return None
    removed = set()
    for parent, child in zip(reversed(chain), [*reversed(chain[:-1]), record]):
        newly = ({item.get('id') for item in parent.get('items') or [] if isinstance(item, dict)}
                 - {item.get('id') for item in child.get('items') or [] if isinstance(item, dict)})
        removed = (removed | newly) & set(child.get('removed_item_ids') or [])
    kept = [item_id for item_id in record.get('removed_item_ids') or [] if item_id in removed]
    earlier = {_level_key(key, value) for version in chain
               for key, value in _scope_levels(version.get('scope')).items()}
    named = bool(chain) and chain[0].get('id') == record.get('parent_id')
    stored = record.get('authoring_warnings') or []
    carried, legacy = [], {}
    if chain and not named:
        # The save compared the version with its stored parent; one naming the parent the session reads would have
        # dropped and recorded the levels that one held. A version whose items or scope still hold a level was saved
        # before saves dropped them and recorded none; a scope key the finance context held has its own warning.
        items = [item for item in record.get('items') or []
                 if isinstance(item, dict) and isinstance(item.get('id'), str)]
        if not any(_hierarchy_dimensions(item) for item in items):
            carried = [dict(sorted(warning.items()))  # as stored (_bytes sorts keys)
                       for warning in _drop_carried_over_hierarchy(chain[0], items)[1]]
        if not _scope_levels(record.get('scope')):
            context = {key for warning in stored if isinstance(warning, dict)
                       and warning.get('source') == 'finance_context' for key in warning.get('keys') or {}}
            legacy = {key: value for key, value in _scope_levels(chain[0].get('scope')).items() if key not in context}
    warnings = []
    for warning in stored:
        code = warning.get('code') if isinstance(warning, dict) else None
        if code == 'hierarchy_dimension_dropped' and not named:
            continue
        if code == 'hierarchy_scope_dropped' and warning.get('source') != 'finance_context':
            # The parent's levels, then those the save wrote (_scope_hierarchy).
            levels = {**legacy, **{key: value for key, value in (warning.get('keys') or {}).items()
                                   if _level_key(key, value) in earlier}}
            legacy = {}
            if not levels:
                continue
            if levels != warning.get('keys'):
                warning = {**_scope_dropped_warning(levels), 'keys': dict(sorted(levels.items()))}  # as stored
        warnings.append(warning)
    warnings = [*carried, *([_scope_dropped_warning(legacy)] if legacy else []), *warnings]
    lineage = {'parent_id': chain[0].get('id') if chain else None, 'removed_item_ids': kept,
               'authoring_warnings': warnings}
    basis = record.get('semantic_basis')
    if isinstance(basis, dict) and 'removed_item_ids' in basis:
        narrowed = {**basis, 'removed_item_ids': sorted(kept)}
        lineage['semantic_basis'] = narrowed
        # A basis that no longer hashes to the fingerprint beside it would tell that a hidden version removed an item.
        if narrowed != basis and record.get('semantic_fingerprint') == _hash(basis):
            lineage['semantic_fingerprint'] = _hash(narrowed)
    return lineage


def _removed_in_view(analysis, record, allowed, versions=None):
    """The item ids requirements version ``record`` and the versions before it removed, as a reader whose snapshot
    ceiling is ``allowed`` reads them (_lineage_in_view); None is the manager, who reads them as stored."""
    lineage = None if allowed is None else _lineage_in_view(analysis, record, allowed, versions)
    return record.get('removed_item_ids') if lineage is None else lineage['removed_item_ids']


def semantics_in_view(analysis, record, allowed, *, versions=None):
    """Requirements version ``record`` as a reader whose snapshot ceiling is ``allowed`` reads what its semantic
    fingerprint covers (requirements_version_view), or ``record`` itself when it reads the stored fingerprint (always,
    for the manager): verified_requirement_fingerprint of what this returns is the fingerprint the reader reads.
    ``versions`` as for _version_record.

    Only a version whose removed ids hold an item only a version the reader may not read held reads with another
    fingerprint (_lineage_in_view), so telling which reads no file.
    """
    lineage = None if allowed is None or not record else _lineage_in_view(analysis, record, allowed, versions)
    if lineage is None or 'semantic_fingerprint' not in lineage:
        return record
    return {key: lineage.get(key, value) for key, value in record.items()}


def _reject_hierarchy_dimensions(items, hierarchy):
    """A hierarchy level is not a result-row filter: stamping it on rows proved nothing (PR #17).

    The refusal carries the same items without those keys, which can be resubmitted unchanged; the
    drilldown targets themselves belong in organizations or in their own item.
    """
    import json

    suggested = [_without_hierarchy(item) for item in items]
    named = '; '.join(f'{item_id}: ' + ', '.join(f'{key}={value}' for key, value in keys.items())
                      for item_id, keys in hierarchy.items())
    error = FoundryError(
        'requirement dimensions hold hierarchy levels, not result-row filters (' + named + '). '
        'List each drilldown target in organizations or save it as its own item; use requires_drilldown '
        'for per-cell source tracing. suggested_items=' + json.dumps(suggested, ensure_ascii=False)
    )
    error.details = {'code': 'requirement_dimension_not_row_filter',
                     'items': [{'requirement_item_id': item_id, 'keys': sorted(keys)} for item_id, keys in hierarchy.items()],
                     'suggested_items': suggested}
    raise error


def _grain_basis(value, item):
    """Declared non-source grains: `estimate` (with method) or `unavailable` (with reason).

    Only a declared estimate grain can reach `estimated`; nothing declared here answers a grain.
    """
    if value in (None, '', []):
        return []
    if not isinstance(value, list) or len(value) > 100:
        raise FoundryError('requirement grain_basis must be an array of at most 100 declarations')
    declarations = []
    for entry in value:
        if not isinstance(entry, dict):
            raise FoundryError('requirement grain_basis entries must be objects')
        basis = entry.get('basis')
        if basis not in GRAIN_BASIS_KINDS:
            raise FoundryError('requirement grain_basis basis must be estimate or unavailable')
        declaration = {'basis': basis}
        for key, field in GRAIN_LISTS:
            members = entry.get(field)
            if members in (None, []):
                continue
            if (not isinstance(members, list) or any(not isinstance(member, str) or not member.strip() for member in members)):
                raise FoundryError(f'requirement grain_basis {field} must be an array of non-empty strings')
            members = list(dict.fromkeys(member.strip() for member in members))
            if not item.get(field) or not set(members) <= set(item[field]):
                raise FoundryError(f'requirement grain_basis {field} must be a subset of the item {field}')
            declaration[field] = members
        if basis == 'estimate':
            declaration['method'] = _safe_text(entry.get('method'), 'grain_basis estimate method', required=True, maximum=1000)
            reproducible = entry.get('factor_reproducible', True)
            if not isinstance(reproducible, bool):
                raise FoundryError('requirement grain_basis factor_reproducible must be a boolean')
            if not reproducible:
                declaration['factor_reproducible'] = False
                declaration['reason'] = _safe_text(entry.get('reason'), 'grain_basis reason', required=True, maximum=1000)
        else:
            declaration['reason'] = _safe_text(entry.get('reason'), 'grain_basis reason', required=True, maximum=1000)
        declarations.append(declaration)
    grains = _requested_grains(item) or {(None, None, None): []}
    for grain in grains:
        kinds = {(entry['basis'], entry.get('factor_reproducible', True)) for entry in declarations if _declaration_covers(entry, grain)}
        if len(kinds) > 1:
            raise FoundryError('requirement grain_basis declarations conflict for the same grain')
    return declarations


def _declaration_covers(entry, grain):
    return all(not entry.get(field) or value in entry[field] for (_, field), value in zip(GRAIN_LISTS, grain))


def _declared_basis(item, grain):
    return next((entry for entry in item.get('grain_basis') or [] if _declaration_covers(entry, grain)), None)


def _organization_warnings(analysis, items, bindings):
    """Organizations absent from every bound workbook's text cells: a warning, never a refusal."""
    organizations = list(dict.fromkeys(org for item in items for org in item.get('organizations', [])))
    if not organizations or not isinstance(bindings, dict):
        return []
    texts = []
    for dataset_id in dict.fromkeys(bindings.values()):
        try:
            texts.extend(_workbook_texts(analysis, dataset_id))
        except (FoundryError, OSError, ValueError, KeyError, TypeError):
            return []
    if not texts:
        return []
    return [{'code': 'organization_not_found_in_sources', 'organization': org,
             'message': f'绑定资料的文本单元格中没有找到“{org}”；请核对组织名称是否与资料一致。'}
            for org in organizations if not any(org in text for text in texts)]


def _workbook_texts(analysis, dataset_id):
    import io
    from openpyxl import load_workbook

    dataset = analysis.read_dataset(dataset_id)
    if dataset.get('kind') != 'workbook':
        return []
    path = analysis._inside(analysis.root / 'datasets' / dataset_id / dataset['source_file'])
    book = load_workbook(filename=io.BytesIO(path.read_bytes()), read_only=True, data_only=True)
    try:
        return [value.strip() for sheet in book.worksheets for row in sheet.iter_rows(values_only=True)
                for value in row if isinstance(value, str) and value.strip()]
    finally:
        book.close()


SELECTION_KEYS = ('kind', 'draft_id', 'binding_id', 'block_id', 'range')


def _selection(value):
    """The circled table or workbook range a revision came from; never a path."""
    if value is None:
        return None
    if not isinstance(value, dict) or not value:
        raise FoundryError('requirements selection must be an object')
    extra = set(value) - set(SELECTION_KEYS)
    if extra:
        raise FoundryError('requirements selection only records kind, draft_id, binding_id, block_id, range')
    return {key: _safe_text(value[key], f'selection {key}', required=True, maximum=200) for key in SELECTION_KEYS if key in value}


def requirements_version_view(analysis, record, allowed, *, versions=None, drafts=None):
    """A requirements version as a reader whose snapshot ceiling is ``allowed`` reads it; None is the manager, who
    reads it as stored. ``versions`` as for _version_record, ``drafts`` as for _selection_in_view.

    A session reads a version as if every version it may not read had never been saved: what the version took from
    the versions before it (parent_id, removed ids and the semantic basis and fingerprint over them, authoring
    warnings) reads as _lineage_in_view reads it, and a selection naming a draft or workbook binding it may not read
    reads as none (_selection_in_view). The integrity hash covers the stored record, so no version a session reads
    carries it: a view that differs from the record would otherwise tell itself apart. The rest stands as saved. A run
    or receipt that captured the stored fingerprint reads to a session with the one it reads (semantics_in_view;
    AnalysisStore.run_in_view, completions_in_view).
    """
    if allowed is None or not record:
        return record
    lineage = _lineage_in_view(analysis, record, allowed, versions) or {}
    view = {key: lineage.get(key, value) for key, value in record.items()
            if key != '_integrity_hash' and not (key == 'authoring_warnings' and lineage.get(key) == [])}
    # A save that recorded no warning stored no authoring_warnings.
    if lineage.get('authoring_warnings') and 'authoring_warnings' not in view:
        view = dict(sorted({**view, 'authoring_warnings': lineage['authoring_warnings']}.items()))
    return _selection_in_view(analysis, view, allowed, drafts)


def _selection_in_view(analysis, view, allowed, drafts=None):
    """``view``, a session's view of a requirements version, with the selection the session reads.

    A circle-select revision records the table or workbook range it came from. Its question and items come from its
    parent version and its scope and bindings from its finance context; the selection only names where the click was.
    A session that may not read the draft whose table was circled (AnalysisStore.draft_readable) or the workbook
    binding reads the version as saved with no selection, as a revision whose parent it may not read reads as saved
    with no parent (draft_in_view); one it may not read and an unknown or malformed id read alike. ``drafts``, when
    given, is shared by the versions of one listing: what each record named read as, and the drafts' snapshots
    (AnalysisStore.draft_snapshots).
    """
    from foundry.finance_files import FinanceFiles

    selection = view.get('selection')
    if selection is None:
        return view
    # _selection has only ever stored an object; anything else names nothing a session may be shown.
    if not isinstance(selection, dict):
        return {**view, 'selection': None}
    drafts = {} if drafts is None else drafts
    for kind, record_id in (('draft', selection.get('draft_id')), ('binding', selection.get('binding_id'))):
        if record_id is None:
            continue
        if not isinstance(record_id, str):
            return {**view, 'selection': None}
        if (kind, record_id) not in drafts:
            try:
                if kind == 'draft':
                    drafts[kind, record_id] = analysis.draft_readable(
                        analysis.get_draft(record_id), allowed, cache=drafts.setdefault(('snapshots',), {}))
                else:
                    FinanceFiles(analysis.task, snapshot_ids=allowed)._binding(record_id)
                    drafts[kind, record_id] = True
            except FoundryError:
                drafts[kind, record_id] = False
        if not drafts[kind, record_id]:
            return {**view, 'selection': None}
    return view


def _same_number(left, right):
    try:
        return Decimal(str(left)).is_finite() and Decimal(str(left)) == Decimal(str(right))
    except (InvalidOperation, ValueError):
        return left == right and left is not None


def _bindings_match(required, run_bindings):
    if not required:
        return True
    if not isinstance(required, dict) or not isinstance(run_bindings, dict):
        return False
    if len(required) == 1:
        key, value = next(iter(required.items()))
        return run_bindings.get(key) == value or value in set(run_bindings.values())
    return all(run_bindings.get(key) == value for key, value in required.items())


def _bound_files(bindings):
    return {value for value in (bindings or {}).values() if isinstance(value, str)} if isinstance(bindings, dict) else set()


def _within_files(files, bindings):
    """A run that reads no file outside ``files``: the requirement's files and the files of the runs a draft cites.
    Only such a run, or a run the draft cites, is counted for a requirement; one that also read other files is
    neither named nor counted, so the check reads the same for every reader that may read the draft, and names
    nothing outside what that reader may read. Which evidence paths are open (_evidence_environment) names no run
    or context, and is read from every one on the requirement's files."""
    return bool(files) and isinstance(bindings, dict) and set(bindings.values()) <= files


def _has_finance_scope(run):
    scopes = run.get('finance_scope')
    return isinstance(scopes, dict) and bool(scopes)


# The finance normaliser (run_metric, explain_variance other than the price-quantity bridge) converts each bound
# input's amounts to its context policy's target_unit; scenario runs and the bridge read source rows unconverted.
UNIT_CONVERTING_OPERATIONS = frozenset({'metric', 'variance'})


def _unit_converting_run(analysis, run):
    """Whether the finance normaliser wrote this run's amounts, so its context's policies.<alias>.target_unit
    converted them (run_metric, explain_variance other than the price-quantity bridge)."""
    if not run.get('analysis_id'):
        return False
    try:
        revision = analysis.get_analysis(run['analysis_id'])
    except FoundryError:
        return False
    spec = revision.get('finance_spec') if isinstance(revision.get('finance_spec'), dict) else {}
    return (revision.get('finance_context_id') == run.get('finance_context_id')
            and revision.get('operation') in UNIT_CONVERTING_OPERATIONS
            and not (revision.get('operation') == 'variance' and spec.get('kind') == 'price_quantity'))


def _engine_output_units(run, context):
    """{alias: unit} for the bound inputs whose amounts the engine wrote in another unit than the one their
    finance_scope states (the source table's own unit), because the context set policies.<alias>.target_unit."""
    policies = (context or {}).get('policies') if isinstance((context or {}).get('policies'), dict) else {}
    scopes = run.get('finance_scope') if isinstance(run.get('finance_scope'), dict) else {}
    units = {}
    for alias, scope in scopes.items():
        policy = policies.get(alias) if isinstance(policies.get(alias), dict) else {}
        target = str(policy.get('target_unit') or '').strip()
        if target and isinstance(scope, dict) and scope.get('unit') not in (None, '', target):
            units[alias] = target
    return units


def _with_engine_output_units(analysis, runs):
    """Mark each finance run the normaliser wrote (_unit_converting) and, where its context converted an
    input's amounts, the unit the engine wrote them in; _finance_scopes reads it wherever a run's scope is
    compared with the requirement, and only a converting run is offered target_unit (_unit_conversion)."""
    finance = [run for run in runs.values() if run.get('engine') == 'finance' and run.get('finance_context_id')
               and _has_finance_scope(run)]
    if not finance:
        return runs
    try:
        from foundry.finance_service import FinanceStore

        contexts = {context.get('id'): context for context in FinanceStore(analysis.task)._list('contexts')}
    except (FoundryError, OSError, ValueError, KeyError, TypeError):
        return runs
    marked = dict(runs)
    for run in finance:
        if not _unit_converting_run(analysis, run):
            continue
        units = _engine_output_units(run, contexts.get(run['finance_context_id']))
        marked[run['id']] = {**run, '_unit_converting': True, **({'_engine_output_units': units} if units else {})}
    return marked


def _finance_scopes(run):
    """A finance run's finance_scope with each converted input's unit read as the unit the engine wrote.

    finance_scope records the scopes the context states for its inputs, so a table in 元 converted with
    policies.<alias>.target_unit=万元 still states 元 there; its rows and amounts are in 万元.
    """
    scopes = run.get('finance_scope') if isinstance(run.get('finance_scope'), dict) else {}
    units = run.get('_engine_output_units') or {}
    if not units:
        return scopes
    return {alias: ({**scope, 'unit': units[alias]} if alias in units and isinstance(scope, dict) else scope)
            for alias, scope in scopes.items()}


def _item_scope(item, scope):
    """The requirement scope that applies to this item. A hierarchy level (scope.granularity from the scope
    card's 粒度) describes the analysis and never filters rows; a known non-amount (a ratio, a count, a
    quantity) carries no money unit or currency."""
    scope = _scope_without(scope if isinstance(scope, dict) else {}, SCOPE_NON_FILTER_KEYS)
    if not _known_non_amount(item):
        return scope
    return _scope_without(scope, AMOUNT_ONLY_SCOPE_KEYS)


def _row_scope(scope):
    """The requirement scope rows and run scopes are compared with: hierarchy levels are not row filters."""
    return _scope_without(scope if isinstance(scope, dict) else {}, SCOPE_NON_FILTER_KEYS)


def _scope_without(scope, keys):
    return {
        key: (_scope_without(value, keys) if isinstance(value, dict) else value)
        for key, value in scope.items() if key not in keys
    }


def _requirement_sources(latest):
    basis = latest.get('semantic_basis') if isinstance(latest, dict) else None
    sources = basis.get('sources') if isinstance(basis, dict) else None
    return sources if isinstance(sources, dict) and sources else {}


def _ledger_identity_proven(run, latest):
    """A run without finance_scope proves its books only by running on the requirement's own snapshots.

    Without a recorded semantic basis there is nothing to compare hashes with, so the identity is
    unproven; row text (a copied ledger name) never stands in for it.
    """
    return bool(
        _requirement_sources(latest)
        and _bindings_match(latest.get('bindings', {}), run.get('bindings', {}))
        and _run_inputs_match_requirement(run, latest)
    )


def _scope_identity_keys(scope):
    expected = _comparison_scopes(scope)
    return {key for side in expected.values() for key in side if key in LEDGER_IDENTITY_KEYS}


def _requirement_scope_matches(run, row, item, latest):
    scope = _item_scope(item, latest.get('scope') or {})
    if _has_finance_scope(run) or not _scope_identity_keys(scope):
        return _scope_matches(run, row, scope)
    if not _ledger_identity_proven(run, latest):
        return False
    return _scope_matches(run, row, _scope_without(scope, LEDGER_IDENTITY_KEYS))


def _scope_matches(run, row, scope):
    if not scope:
        return True
    expected = _comparison_scopes(scope)
    scopes = _finance_scopes(run) if isinstance(run.get('finance_scope'), dict) else (run.get('finance_scope') or {})
    if isinstance(scopes, dict):
        actual_scope = row.get('actual_scope') if isinstance(row.get('actual_scope'), dict) else scopes.get('actual')
        # baseline/budget name the comparison's baseline side only beside an actual side; alone they are binding
        # aliases like any other (Huachen binds {'budget': …, 'close': …}; issue #28).
        paired = isinstance(scopes.get('actual'), dict)
        baseline_scope = (
            row.get('baseline_scope') if isinstance(row.get('baseline_scope'), dict)
            else scopes.get('baseline') if paired and isinstance(scopes.get('baseline'), dict)
            else scopes.get('budget') if paired
            else None
        )
        source_scope = (
            row.get('source_scope') if isinstance(row.get('source_scope'), dict)
            else scopes.get('source')
        )
        if isinstance(actual_scope, dict) or isinstance(baseline_scope, dict):
            actual_candidate = _merge_scope_with_row(actual_scope, row, expected['actual'])
            baseline_candidate = _merge_scope_with_row(baseline_scope, row, expected['baseline'])
            baseline_matches = (
                _scope_dict_matches(baseline_candidate, expected['baseline'])
                if expected['baseline'] or isinstance(baseline_scope, dict)
                else True
            )
            matched = (
                _scope_dict_matches(actual_candidate, expected['actual'])
                and baseline_matches
            )
            if matched:
                # A side scope that already matches stays matched. A native price/quantity
                # proof may still reject a positive contradiction (wrong currency, hash, or
                # a corroborating alias). A missing hash on an older row does not.
                proof = _native_price_quantity_scope_proof(run, row, expected, scope.get('scenario'))
                if proof is not None and _native_proof_rejects_generic_match(proof):
                    return False
                return True
            proof = _native_price_quantity_scope_proof(run, row, expected, scope.get('scenario'))
            if proof is not None:
                return proof['proven']
            return False
        if isinstance(source_scope, dict):
            return _scope_dict_matches(_merge_scope_with_row(source_scope, row, expected['source']), expected['source'])
        bound_scopes = [scope for scope in scopes.values() if isinstance(scope, dict)]
        if bound_scopes:
            generic = _bound_scopes_match(bound_scopes, expected, row, comparison=_comparison_run(run))
            proof = _native_price_quantity_scope_proof(run, row, expected, scope.get('scenario'))
            if generic:
                if proof is not None and _native_proof_rejects_generic_match(proof):
                    return False
                return True
            if proof is not None:
                return proof['proven']
            return False
    return _scope_dict_matches(row, expected['actual']) or (
        isinstance(scopes, dict) and _scope_dict_matches(scopes, expected['source'])
    )


def _comparison_scopes(scope):
    flat = {
        key: value for key, value in scope.items()
        if key not in SCOPE_CONTROL_KEYS and not isinstance(value, dict)
    }
    actual = _clean_scope(scope.get('actual') or scope.get('actual_scope') or {
        key: value for key, value in flat.items() if key != 'scenario'
    })
    baseline = _clean_scope(scope.get('baseline') or scope.get('baseline_scope') or scope.get('budget') or scope.get('budget_scope') or scope.get('comparison_scope') or {
        key: value for key, value in flat.items()
        if key in COMPARISON_COMMON_SCOPE_KEYS
    })
    baseline_period = scope.get('baseline_period', scope.get('comparison_period', scope.get('period_baseline')))
    if baseline_period is not None and 'period' not in baseline:
        baseline = {**baseline, 'period': baseline_period}
    baseline_scenario = scope.get('baseline_scenario')
    if baseline_scenario is not None and 'scenario' not in baseline:
        baseline = {**baseline, 'scenario': baseline_scenario}
    source = _clean_scope(scope.get('source') or scope.get('source_scope') or {
        key: value for key, value in flat.items() if key != 'scenario'
    })
    return {'actual': actual, 'baseline': baseline, 'source': source}


def _clean_scope(scope):
    if not isinstance(scope, dict):
        return {}
    return {
        key: value for key, value in scope.items()
        if value not in (None, '')
    }


def _scope_dict_matches(candidate, scope):
    return isinstance(candidate, dict) and all(candidate.get(k) == value for k, value in scope.items())


def _merge_scope_with_row(scope, row, expected):
    if not isinstance(scope, dict):
        return scope
    merged = dict(scope)
    for key in expected:
        row_value = row.get(key)
        if row_value in (None, ''):
            continue
        if key in merged and merged[key] != row_value:
            return {}
        merged.setdefault(key, row_value)
    return merged


def _comparison_run(run):
    return (run.get('result') or {}).get('domain') == VARIANCE_RESULT_DOMAIN


def _bound_scopes_match(candidates, expected, row=None, *, comparison=False):
    """A finance_scope keyed by binding alias matches when every bound input lies in the requirement scope.

    A cash_13_weeks run on receipts and payments, or a receivables_aging run on invoices and activity,
    derives its rows from all of its inputs; its output is in the requirement scope only when each of them
    is. An input in another scope (or a row stating another value) leaves the output's scope unproven.
    A comparison (explain_variance) run with several inputs named other than actual/baseline stays
    ambiguous: nothing says which input is which side.
    """
    if not candidates or (comparison and len(candidates) != 1):
        return False
    return all(_bound_scope_matches(candidate, expected, row) for candidate in candidates)


_PQ_SCOPE_FIELDS = ('ledger', 'organization', 'period', 'currency', 'unit')
_PQ_PROOF_REJECTIONS = frozenset({
    'source_hash_mismatch', 'scope_field_mismatch', 'row_field_mismatch',
    'corroborating_scope_conflict', 'dataset_alias_ambiguous',
})


def _native_proof_rejects_generic_match(proof):
    """A contradiction beats an older single-alias match. A hash the run never stored does not."""
    return any(conflict.get('reason') in _PQ_PROOF_REJECTIONS for conflict in proof.get('conflicts') or [])


def _native_price_quantity_scope_proof(run, row, expected, flat_scenario=None):
    """Scope proof for a native price/quantity comparison, or None when this row is not one.

    Every participating input must itself state each field the requirement
    states, and a stated scenario must be one the run compared. Row text does not
    stand in for an input's scope. Source rows carry no side, so this proof cannot
    settle a field the sides state differently or only one side states: those stay
    unproven and the side-aware generic match decides. A corroborating alias that
    did not enter the bridge stays bound. It does not
    become a second comparison side, and it is not deleted. A generic comparison
    with several unnamed aliases still falls through to `_bound_scopes_match`.
    """
    if not isinstance(run, dict) or not isinstance(row, dict):
        return None
    if not _comparison_run(run) or _run_method(run) not in PRICE_QUANTITY_METHODS:
        return None
    bindings = run.get('bindings') if isinstance(run.get('bindings'), dict) else {}
    scopes = _finance_scopes(run)
    hashes = run.get('source_hashes') if isinstance(run.get('source_hashes'), dict) else {}
    sources = row.get('source_rows')
    conflicts = []
    participating = []
    by_dataset = {}
    for alias, dataset_id in bindings.items():
        if isinstance(alias, str) and isinstance(dataset_id, str):
            by_dataset.setdefault(dataset_id, []).append(alias)
    if not isinstance(sources, list) or not sources or any(
            not isinstance(source, dict) or not isinstance(source.get('dataset_id'), str) or not source.get('dataset_id')
            for source in sources):
        conflicts.append({'field': 'source_rows', 'role': 'participating', 'reason': 'participating_source_unproven'})
    else:
        for source in sources:
            aliases = by_dataset.get(source['dataset_id'], [])
            if len(aliases) != 1:
                conflicts.append({
                    'field': 'dataset_id', 'dataset_id': source['dataset_id'], 'role': 'participating',
                    'reason': 'source_not_bound' if not aliases else 'dataset_alias_ambiguous',
                })
                continue
            alias = aliases[0]
            participating.append(alias)
            recorded = hashes.get(alias)
            if not isinstance(recorded, str) or not recorded:
                conflicts.append({
                    'alias': alias, 'field': 'source_hash', 'dataset_id': source['dataset_id'],
                    'role': 'participating', 'reason': 'source_hash_missing',
                })
            elif isinstance(source.get('source_hash'), str) and source['source_hash'] != recorded:
                conflicts.append({
                    'alias': alias, 'field': 'source_hash', 'dataset_id': source['dataset_id'],
                    'expected': recorded, 'observed': source['source_hash'],
                    'role': 'participating', 'reason': 'source_hash_mismatch',
                })
    participating = list(dict.fromkeys(participating))
    corroborating = [alias for alias in bindings if alias not in participating]
    comparison = (run.get('result') or {}).get('comparison')
    if not isinstance(comparison, dict) or not comparison.get('actual_scenario') or not comparison.get('baseline_scenario'):
        conflicts.append({'field': 'comparison', 'role': 'participating', 'reason': 'comparison_unproven'})
    else:
        for side in ('actual', 'baseline'):
            stated = (expected.get(side) or {}).get('scenario')
            if stated not in (None, '') and comparison.get(f'{side}_scenario') != stated:
                conflicts.append({
                    'field': f'{side}_scenario', 'expected': stated, 'observed': comparison.get(f'{side}_scenario'),
                    'role': 'participating', 'reason': 'comparison_scenario_unproven',
                })
        if flat_scenario not in (None, '') and flat_scenario not in (
                comparison.get('actual_scenario'), comparison.get('baseline_scenario')):
            conflicts.append({
                'field': 'scenario', 'expected': flat_scenario,
                'role': 'participating', 'reason': 'comparison_scenario_unproven',
            })
    if _run_method(run) != 'volume_mix_price':
        product = row.get('product')
        if not isinstance(product, (str, int)) or isinstance(product, bool) or (isinstance(product, str) and not product.strip()):
            conflicts.append({'field': 'product', 'role': 'participating', 'reason': 'product_grain_missing'})
    expected_fields = {}
    one_sided = set()
    actual_fields, baseline_fields = expected.get('actual') or {}, expected.get('baseline') or {}
    source_fields = expected.get('source') or {}
    for field in {**actual_fields, **baseline_fields, **source_fields}:
        if field == 'scenario':
            continue
        stated = [fields[field] for fields in (actual_fields, baseline_fields, source_fields) if field in fields]
        if any(value != stated[0] for value in stated):
            conflicts.append({'field': field, 'expected': stated, 'role': 'participating',
                              'reason': 'comparison_side_unproven'})
            continue
        expected_fields[field] = stated[0]
        if (field in actual_fields) != (field in baseline_fields):
            one_sided.add(field)
    for alias in participating:
        bound = scopes.get(alias)
        if not isinstance(bound, dict):
            conflicts.append({'alias': alias, 'field': 'scope', 'role': 'participating', 'reason': 'scope_missing'})
            continue
        for field, value in expected_fields.items():
            observed = bound.get(field)
            if observed != value:
                # The other side of a one-sided field may legitimately differ, and a silent input is no contradiction.
                unproven = observed in (None, '') or field in one_sided
                conflicts.append({
                    'alias': alias, 'field': field, 'expected': value, 'observed': observed,
                    'role': 'participating', 'reason': 'scope_field_unproven' if unproven else 'scope_field_mismatch',
                })
    for field, value in expected_fields.items():
        if row.get(field) not in (None, '') and row.get(field) != value:
            conflicts.append({
                'field': field, 'expected': value, 'observed': row.get(field),
                'role': 'row', 'reason': 'row_field_mismatch',
            })
    for alias in corroborating:
        bound = scopes.get(alias)
        if not isinstance(bound, dict):
            continue
        for other in participating:
            other_scope = scopes.get(other) if isinstance(scopes.get(other), dict) else {}
            for field in _PQ_SCOPE_FIELDS:
                left, right = bound.get(field), other_scope.get(field)
                if left not in (None, '') and right not in (None, '') and left != right:
                    conflicts.append({
                        'alias': alias, 'field': field, 'expected': right, 'observed': left,
                        'role': 'corroborating', 'participating_alias': other,
                        'reason': 'corroborating_scope_conflict',
                    })
    return {
        'proven': not conflicts,
        'conflicts': conflicts,
        'participating_aliases': participating,
        'corroborating_aliases': corroborating,
    }


def _bound_scope_matches(bound, expected, row=None):
    candidate = _merge_scope_with_row(bound, row or {}, expected['actual'])
    if not _scope_dict_matches(candidate, expected['actual']):
        return False
    baseline_scope = expected['baseline']
    if baseline_scope and not _scope_dict_matches(bound, baseline_scope):
        return False
    source_scope = expected['source']
    return not source_scope or _scope_dict_matches(candidate, source_scope)


def _row_period(run, row):
    if row.get('period') not in (None, ''):
        return row['period']
    scopes = (run.get('finance_scope') or {})
    if not isinstance(scopes, dict):
        return None
    for side in ('actual', 'source'):
        scope = scopes.get(side)
        if isinstance(scope, dict) and scope.get('period') not in (None, ''):
            return scope['period']
    return None


def _period_matches(item, run, row):
    periods = item.get('periods', [])
    return not periods or _row_period(run, row) in periods


def _row_organization(run, row):
    if row.get('organization') not in (None, ''):
        return row['organization']
    scopes = (run.get('finance_scope') or {})
    if not isinstance(scopes, dict):
        return None
    for side in ('actual', 'source'):
        scope = scopes.get(side)
        if isinstance(scope, dict) and scope.get('organization') not in (None, ''):
            return scope['organization']
    return None


def _organization_matches(item, run, row):
    organizations = item.get('organizations', [])
    return not organizations or _row_organization(run, row) in organizations


def _row_scenario(_run, row):
    return row.get('scenario') if row.get('scenario') not in (None, '') else None


def _scenario_matches(item, run, row):
    scenarios = item.get('scenarios', [])
    return not scenarios or _row_scenario(run, row) in scenarios


def _requested_grain_matches(item, run, row):
    return (
        _period_matches(item, run, row)
        and _organization_matches(item, run, row)
        and _scenario_matches(item, run, row)
    )


def _requested_grains(item):
    if not item.get('periods') and not item.get('organizations') and not item.get('scenarios'):
        return None
    return {
        (organization, period, scenario): []
        for organization in (item.get('organizations') or [None])
        for period in (item.get('periods') or [None])
        for scenario in (item.get('scenarios') or [None])
    }


def _row_grain(item, run, row):
    return (
        _row_organization(run, row) if item.get('organizations') else None,
        _row_period(run, row) if item.get('periods') else None,
        _row_scenario(run, row) if item.get('scenarios') else None,
    )


def _matches(item, row, column, run=None):
    if not _dimensions_match(item, row, run or {}):
        return False
    return _metric_matches(item, row, column)


def _receivables_population_filtered(item, latest, run, row):
    """An explicitly complete receivables obligation cannot be answered by a subset."""
    if _canonical_metric_name(item.get('metric')) != 'open_amount' or run.get('engine') != 'finance':
        return False
    label = str(item.get('label') or '')
    text = label if re.search(r'应收|receivable', label, re.I) else str(latest.get('question') or '')
    full = re.search(r'(?:完整|全部|全量)应收|应收(?:账款)?总额|\b(?:all|full|total gross) receivables\b', text, re.I)
    if not full or re.search(r'(?:无需|不要求|不需要)\s*$', text[:full.start()]):
        return False
    filtered = ((run.get('result') or {}).get('evidence') or {}).get('status_filter') or {}
    keys = ('ledger', 'organization', 'currency', 'unit')
    scope = tuple(row.get(key) for key in keys)
    for excluded in filtered.get('excluded_open_amount_by_scope', []):
        excluded_scope = excluded.get('scope') or excluded
        if tuple(excluded_scope.get(key) for key in keys) != scope:
            continue
        try:
            amount = Decimal(str(excluded.get('open_amount')))
            if amount.is_finite() and amount != 0:
                return True
        except (InvalidOperation, ValueError, TypeError):
            continue
    return False


def _metric_matches(item, row, column):
    """The metric half of _matches: does this cell state the item's metric, whatever its other fields."""
    metric = _canonical_metric_name(item['metric'])
    aliases = METRIC_LABELS.get(metric, (metric,))
    if column == metric or column in {f'{alias}_{suffix}' for alias in aliases for suffix in ('variance','difference','contribution','change','impact')}:
        return True
    amount_columns = {
        'contribution','profit_impact','amount_change','variance','difference','value','amount','open_amount',
    }
    if column not in amount_columns:
        return False
    if _metric_key_ratio_pin_matches(item, row, metric):
        return True
    if _metric_key_matches(row.get('metric_key'), metric, aliases):
        return True
    labels = [str(row.get(key, '')).lower() for key in ('metric', 'line', 'contribution_line', 'management_account')]
    return any(alias.lower() in labels for alias in aliases)


def _metric_key_ratio_pin_matches(item, row, metric):
    if metric != 'ratio':
        return False
    dimensions = item.get('dimensions', {})
    if not isinstance(dimensions, dict) or dimensions.get('metric_key') in (None, ''):
        return False
    # A pinned long-form ratio may state its measure by unit without inventing
    # an achievement scenario. Money, points and unitless rows are not ratios.
    from foundry.result_semantics import FRACTION_UNITS, PERCENT_UNITS
    if str(row.get('unit') or row.get('单位') or '').strip().lower() in FRACTION_UNITS | PERCENT_UNITS:
        return True
    scenario = row.get('scenario')
    return isinstance(scenario, str) and scenario.strip().lower() in RATIO_SCENARIOS


def _metric_key_matches(value, metric, aliases):
    if not isinstance(value, str):
        return False
    raw = value.strip()
    if not raw:
        return False
    canonical = _canonical_metric_name(raw)
    candidates = {metric}
    candidates.update(str(alias).strip() for alias in aliases if str(alias).strip())
    candidates.update(_canonical_metric_name(alias) for alias in list(candidates))
    return canonical in candidates or raw.lower() in {str(candidate).lower() for candidate in candidates}


def _run_method(run):
    return _canonical_method_name(run.get('result', {}).get('method') or run.get('method'))


def _dimensions_match(item, row, run=None):
    dimensions = item.get('dimensions', {})
    if not isinstance(dimensions, dict):
        return False
    # Older records may still hold a hierarchy level; a row stamped with it proves nothing.
    if _hierarchy_dimensions(item):
        return False
    method = _canonical_method_name(dimensions.get('method'))
    if method is not None and _run_method(run or {}) != method:
        return False
    for key, value in dimensions.items():
        if key in {'method', *INTENT_DIMENSION_KEYS}:
            continue
        if key == 'scenario_id' and (run or {}).get('engine') == 'finance':
            if ((run or {}).get('result') or {}).get('scenario_id') != value:
                return False
            continue
        if row.get(key) != value and not _verified_aging_label_matches(key, value, row, run or {}):
            return False
    if 'scenario_compare' in dimensions and not _scenario_compare_matches(dimensions['scenario_compare'], row, run or {}):
        return False
    if 'dimension' in dimensions and not _dimension_intent_matches(dimensions['dimension'], row, run or {}):
        return False
    return True


def _verified_aging_label_matches(key, value, row, run):
    """Only server-recomputed aging metadata may bridge a display label to its id."""
    if key != 'bucket' or row.get('bucket_label') != value:
        return False
    from foundry.finance_native_drafts import verified_aging_audit_metadata

    proof = run.get('_verified_aging_labels')
    return bool(verified_aging_audit_metadata(proof)
                and proof['run_id'] == run.get('id') and proof['output_hash'] == run.get('output_hash')
                and row in proof['summary_rows'])


def _with_verified_aging_labels(analysis, runs, latest, allowed):
    labels = {item.get('dimensions', {}).get('bucket') for item in latest.get('items', [])
              if isinstance(item.get('dimensions', {}).get('bucket'), str)}
    if not labels:
        return runs
    from foundry.finance_native_drafts import prepare_aging_audit_metadata, verified_aging_audit_metadata

    marked = dict(runs)
    for run_id, run in runs.items():
        rows = (run.get('result') or {}).get('rows') or []
        if not any(row.get('bucket') != row.get('bucket_label') and row.get('bucket_label') in labels
                   for row in rows if isinstance(row, dict)):
            continue
        proof = prepare_aging_audit_metadata(analysis, [run], allowed=allowed)
        if verified_aging_audit_metadata(proof):
            marked[run_id] = {**run, '_verified_aging_labels': proof}
    return marked


def _scenario_compare_matches(value, row, run):
    if value != 'actual_vs_budget':
        return False
    result = run.get('result', {}) if isinstance(run, dict) else {}
    if result.get('metric_id') == 'control_totals':
        return _control_totals_actual_budget_pairs_complete(
            [(index, item) for index, item in enumerate(result.get('rows', [])) if isinstance(item, dict)]
        )
    scopes = (run.get('finance_scope') or {}) if isinstance(run, dict) else {}
    actual_scope = row.get('actual_scope') if isinstance(row.get('actual_scope'), dict) else scopes.get('actual')
    baseline_scope = row.get('baseline_scope') if isinstance(row.get('baseline_scope'), dict) else scopes.get('baseline') or scopes.get('budget')
    actual_scenario = actual_scope.get('scenario') if isinstance(actual_scope, dict) else row.get('actual_scenario')
    baseline_scenario = baseline_scope.get('scenario') if isinstance(baseline_scope, dict) else row.get('baseline_scenario')
    return actual_scenario == 'actual' and baseline_scenario == 'budget'


def _dimension_intent_matches(value, row, run):
    if value != 'management_account':
        return False
    if row.get('management_account') is not None:
        return True
    if _run_method(run) == 'revenue_minus_cost_minus_expense' and row.get('metric') in set(METRIC_LABELS):
        return True
    return False


def _run_finance_metric(analysis, run):
    if run.get('engine') != 'finance':
        return None
    result = run.get('result', {})
    if not isinstance(result, dict) or result.get('metric_id') not in {'account_total', 'control_totals'}:
        return None
    analysis_id = run.get('analysis_id')
    if not analysis_id:
        return None
    try:
        revision = analysis.get_analysis(analysis_id)
    except FoundryError:
        return None
    if (
        revision.get('engine') != 'finance'
        or revision.get('operation') != 'metric'
        or revision.get('finance_context_id') != run.get('finance_context_id')
        or revision.get('bindings') != run.get('bindings')
    ):
        return None
    spec = revision.get('finance_spec', {})
    if not isinstance(spec, dict):
        return None
    metric = spec.get('metric')
    if not isinstance(metric, dict) or metric.get('kind') != result.get('metric_id'):
        return None
    return metric


def _prepared_evidence(analysis, runs):
    from foundry.finance_explanations import prepare_explanation
    from foundry.finance_professional import cell_evidence_eligibility

    prepared = prepare_explanation(analysis, list(runs.values())) if runs else {'evidence_groups': []}
    member_map = {}
    group_map = {}
    closure_reasons = {}
    aggregate_counts = {}
    snapshot_meta = {}
    for group in prepared.get('evidence_groups', []):
        if not isinstance(group, dict):
            continue
        group_key = (group.get('run_id'), group.get('row'))
        if group_key[0] is not None and group_key[1] is not None:
            group_map[group_key] = group
        run = runs.get(group.get('run_id')) or {}
        engine = run.get('engine')
        closure_status = (group.get('closure') or {}).get('status')
        closure_reason = None
        if engine == 'finance' and closure_status == 'passed':
            if group.get('run_id') not in closure_reasons:
                closure_reasons[group.get('run_id')] = _closure_not_counted_reason(analysis, runs[group['run_id']])
            closure_reason = closure_reasons[group.get('run_id')]
        for member in group.get('members', []):
            if not isinstance(member, dict):
                continue
            fact_id = member.get('fact_id')
            if not fact_id:
                continue
            source_row = (run.get('result') or {}).get('rows', [])[member.get('row', 0)]
            qualified = engine == 'finance' and cell_evidence_eligibility(
                run, source_row, member.get('column'), analysis=analysis,
                _snapshot_meta=snapshot_meta)['counts_as_amount_evidence']
            professional = bool((run.get('result') or {}).get('source_binding_status') or
                                (run.get('result') or {}).get('method') == 'volume_mix_price')
            aggregate = {}
            if engine == 'structured_aggregate':
                # Which aggregation the cited measure column is (sum, count, min …), and for a min or max how many
                # source rows with a value it spans (_aggregate_statistic_of_money); detail rows are read once.
                aggregate['aggregate_measure'] = _aggregate_measure(run, member.get('column'))
                if aggregate['aggregate_measure'] in {'min', 'max'}:
                    if group.get('run_id') not in aggregate_counts:
                        aggregate_counts[group.get('run_id')] = _aggregate_value_counts(run)
                    aggregate['aggregate_rows'] = _aggregate_row_count(
                        run, member.get('row'), member.get('column'), aggregate_counts[group.get('run_id')])
            member_map[(group.get('run_id'), member.get('row'), member.get('column'))] = {
                'group_id': group.get('id'),
                'group_type': group.get('group_type'),
                'group_status': group.get('status'),
                'closure_status': closure_status,
                # Only the finance engine's own closure is evidence; a script that builds a
                # bridge-shaped table which adds up (999/-1/-1/997) is shown, never counted.
                'engine_closed': engine == 'finance' and closure_status == 'passed' and not closure_reason and (not professional or qualified),
                # A finance closure over scaled lines or of a scenario with itself (_closure_not_counted_reason).
                **({'closure_not_counted_reason': closure_reason} if closure_reason else {}),
                'engine_output': engine == 'finance',
                'engine_sources_verified': qualified,
                'template_id': source_row.get('template_id'),
                'template_metric': source_row.get('metric_key'),
                'amount_basis': source_row.get('amount_basis'),
                'collection_manual_inputs': (source_row.get('manual_inputs') or [])
                    if engine == 'finance' and (run.get('result') or {}).get('scenario_kind') == 'collection_health' else [],
                'c2c_estimated': bool(member.get('c2c_estimated')) or (
                    engine == 'finance'
                    and (run.get('result') or {}).get('scenario_kind') == 'contract_to_cash'
                    and member.get('column') in (source_row.get('c2c_estimated_columns') or ())
                ),
                # contract_to_cash's recognised income column never answers on engine_output alone;
                # only a passing source recipe counts, and formal P&L revenue keeps its own rule.
                'c2c_recipe_only': (
                    engine == 'finance'
                    and (run.get('result') or {}).get('scenario_kind') == 'contract_to_cash'
                    and member.get('column') == 'c2c_recognized_income_amount'
                ),
                # A server-side declarative aggregate of a bound snapshot (no user code): not a script, and
                # drilldown_fact verifies its rows. It answers amounts outside the four P&L lines.
                'aggregate_output': engine == 'structured_aggregate',
                **aggregate,
                'member_state': member.get('state'),
                # An explain_variance line comparing an account only one side books (缺项).
                **({'comparison_status': 'partial'} if member.get('comparison_status') == 'partial' else {}),
                'fact_id': fact_id,
            }
    return {'members': member_map, 'groups': group_map}


def _recipe_support(analysis, spec, latest, report=None):
    """Recipe results the server computed in this call, keyed by the run cell each recipe claims.

    The report comes only from evaluate_evidence_recipes on spec['evidence_recipes'] here, or from an
    internal caller that just ran it (the private `_recipe_report`); an `evidence_report` supplied by a
    caller or stored on an old draft is never read. A result counts only if it passed and every source
    (including a factor's) is a snapshot bound to the requirement; whether the claim cell is cited is
    decided by the caller, which only looks up cited cells.
    """
    if report is None:
        from foundry.financial_evidence import evaluate_evidence_recipes
        try:
            report = evaluate_evidence_recipes(analysis, spec.get('evidence_recipes') or [])
        except FoundryError:
            # A malformed batch is reported by the draft's own recipe check; here it proves nothing.
            report = {'results': []}
    bound = _bound_source_hashes(analysis, latest)
    support = {}
    for result in report.get('results') or []:
        claim = result.get('claim') if isinstance(result, dict) else None
        if not isinstance(claim, dict):
            continue
        entry = _recipe_entry(result, bound)
        key = (claim.get('run_id'), claim.get('row'), claim.get('column'))
        previous = support.get(key)
        if previous is None or _recipe_rank(entry) > _recipe_rank(previous):
            support[key] = {**entry, 'recipe_ids': [*(previous or {}).get('recipe_ids', []), *entry['recipe_ids']]}
        else:
            previous['recipe_ids'] = [*previous['recipe_ids'], *entry['recipe_ids']]
    return support


def _bound_source_hashes(analysis, latest):
    """dataset_id → source_hash for the requirement's bound snapshots (the recorded basis when present)."""
    bound = {}
    sources = _requirement_sources(latest)
    for alias, dataset_id in (latest.get('bindings') or {}).items():
        if not isinstance(dataset_id, str):
            continue
        recorded = (sources.get(alias) or {}).get('source_hash') if isinstance(sources.get(alias), dict) else None
        if recorded is None:
            try:
                recorded = analysis.read_dataset(dataset_id).get('source_hash')
            except (FoundryError, OSError, ValueError, KeyError, TypeError):
                recorded = None
        bound[dataset_id] = recorded
    return bound


def _recipe_entry(result, bound):
    evidence_class = result.get('evidence_class')
    refs = [*(result.get('source_refs') or []), *((result.get('factor') or {}).get('source_refs') or [])]
    inside = bool(refs) and all(
        isinstance(ref, dict) and ref.get('dataset_id') in bound
        and bound[ref['dataset_id']] is not None and ref.get('source_hash') == bound[ref['dataset_id']]
        for ref in refs
    )
    rejected = None
    if result.get('status') != 'pass':
        rejected = 'recipe_failed_precision' if result.get('precision_hint') else 'recipe_failed'
    elif not inside:
        rejected = 'recipe_source_outside_bindings'
    elif evidence_class == 'coefficient_unbound':
        rejected = 'recipe_coefficient_unbound'
    return {
        'recipe_ids': [result.get('recipe_id')],
        'recipe_hash': result.get('recipe_hash'),
        'kind': result.get('kind'),
        'scale': result.get('scale'),
        'evidence_class': evidence_class,
        'counted': rejected is None and evidence_class is not None,
        'rejected_reason': rejected,
        'location': result.get('location'),
        **({'factor': {key: result['factor'][key] for key in ('recipe_id', 'recipe_hash', 'location')}}
           if isinstance(result.get('factor'), dict) else {}),
        **({'precision_hint': result['precision_hint']} if result.get('precision_hint') else {}),
    }


def _recipe_rank(entry):
    if not entry.get('counted'):
        return 0
    if entry.get('kind') == 'ratio':
        return 1
    if entry.get('evidence_class') == 'estimate':
        return 2
    return 3


def _price_quantity_requirement_matches(item, run, row, group):
    method = _canonical_method_name(item.get('dimensions', {}).get('method'))
    run_method = _run_method(run)
    metric = _canonical_metric_name(item.get('metric'))
    if metric == 'amount':
        if method not in PRICE_QUANTITY_METHODS:
            return False
    elif metric in {'revenue', 'price_quantity'}:
        if method is not None and method not in PRICE_QUANTITY_METHODS:
            return False
    else:
        return False
    if run_method not in PRICE_QUANTITY_METHODS:
        return False
    if method is not None and run_method != method:
        return False
    if run.get('engine') != 'finance':
        return False
    if not isinstance(group, dict) or group.get('group_type') != 'price_quantity_bridge':
        return False
    if group.get('status') != 'complete' or (group.get('closure') or {}).get('status') != 'passed':
        return False
    for key, value in item.get('dimensions', {}).items():
        if key == 'method':
            continue
        if run_method == 'volume_mix_price' and key in {'actual_scenario', 'baseline_scenario'}:
            # Native basket rows retain each comparison side in its scope. A flat
            # label cannot substitute for a missing scope or contradict that side.
            scope = row.get(key.replace('_scenario', '_scope'))
            if not isinstance(scope, dict) or scope.get('scenario') != value:
                return False
            if key in row and row[key] != value:
                return False
        elif key in {'actual_scenario', 'baseline_scenario'}:
            # Standard native bridges persist their comparison identity once at
            # result level. Any row-side identity must agree with that source.
            comparison = run.get('result', {}).get('comparison')
            if not isinstance(comparison, dict) or comparison.get(key) != value:
                return False
            if key in row and row[key] != value:
                return False
            side_scope = row.get(key.replace('_scenario', '_scope'))
            if side_scope is not None and (not isinstance(side_scope, dict)
                                          or side_scope.get('scenario') != value):
                return False
        elif row.get(key) != value:
            return False
    members = _price_quantity_required_members(group)
    if run_method == 'volume_mix_price':
        if row.get('applicability') != 'comparable' or any(not member.get('evidence_eligibility', {}).get('counts_as_amount_evidence') for member in members):
            return False
        # A q*p bridge answers its decomposition, not an independent P&L line.
        if metric != 'price_quantity' and row.get('amount_basis') == 'quantity_times_price':
            return False
    return {member.get('column') for member in members} == set(_price_quantity_columns(group))


def _price_quantity_columns(group):
    return VOLUME_MIX_PRICE_COLUMNS if any(m.get('column') == 'mix_contribution' for m in group.get('members', [])) else PRICE_QUANTITY_REQUIRED_COLUMNS


def _price_quantity_required_members(group):
    if not isinstance(group, dict):
        return []
    members = [
        member for member in group.get('members', [])
        if isinstance(member, dict) and member.get('column') in _price_quantity_columns(group)
    ]
    complete = []
    for column in _price_quantity_columns(group):
        matches = [member for member in members if member.get('column') == column]
        if len(matches) != 1 or matches[0].get('fact_id') is None:
            return []
        complete.append(matches[0])
    return complete


def _account_total_requirement_matches(analysis, item, run, row, column):
    """A finance run_metric account_total cell of exactly the item's metric (cited, about this item).

    It is the account's native total only for a ledger-account item (_native_account_item) and only when
    the run's filters keep the whole account (_account_total_filters_cover).
    """
    if column != 'amount':
        return False
    metric = _run_finance_metric(analysis, run)
    if not metric or metric.get('kind') != 'account_total':
        return False
    accounts = metric.get('accounts')
    if not isinstance(accounts, list) or len(accounts) != 1:
        return False
    if str(accounts[0]) != item.get('metric'):
        return False
    return not any(row.get(k) != value for k, value in item.get('dimensions', {}).items())


def _native_account_item(item):
    """An item whose metric names a ledger account, which the engine's own account_total answers.

    The named metrics (METRIC_LABELS keys) are not, and neither is any name _pnl_class reads as one of the four
    P&L lines by its key or alias in any case (营业收入, Revenue, 净利润, 期间费用; issue #27): decision 1 answers
    those lines only by closure or a source recipe, and the guidance never offers account_total for them
    (_ledger_account_item, _result_set_kind, _account_amount_claim_requires_native_total use this test). A
    ledger account named like a line (主营业务成本, 管理费用) is the ledger's own name and stays an account.
    """
    from .finance_driver_templates import OUTPUT_SEMANTICS, TEMPLATE_ID

    metric = item.get('metric')
    dimensions = item.get('dimensions')
    # A method obligation is not an account identity, even when the source
    # happens to use the same name. Grain lists do not change that obligation.
    if _price_volume_name(str(metric or '')) or (isinstance(dimensions, dict) and dimensions.get('method')):
        return False
    # A registered template output uses cell matching, even with an explicit grain.
    # This is dispatch only: the matching run still must prove its identity and eligibility.
    if (
        isinstance(metric, str) and metric in OUTPUT_SEMANTICS
        and isinstance(dimensions, dict)
        and dimensions.get('template_id') == TEMPLATE_ID
        and isinstance(dimensions.get('scenario_id'), str) and dimensions['scenario_id'].strip()
        and dimensions.get('metric_key', metric) == metric
    ):
        return False
    return _canonical_metric_name(metric) not in METRIC_LABELS and _named_metric(metric) not in CLOSED_EVIDENCE_METRICS


def _account_total_filters_cover(analysis, item, run, scope):
    """A filtered account total (one voucher, one product, one source row) is not the account's total: the
    run's filters may only restate the requirement's own organization, period, scenario or dimensions."""
    metric = _run_finance_metric(analysis, run)
    return bool(metric) and _metric_filters_cover_requirement(metric, item, scope)


def _account_amount_claim_requires_native_total(item, row, column):
    return (
        column == 'amount'
        and _native_account_item(item)
        and row.get('management_account') == item.get('metric')
    )


def _result_set_requirement_status(analysis, item, latest, runs, claimed, checks, evidence, environment):
    kind = _result_set_kind(item, environment)
    if not kind:
        return None
    bases, tried = [], []
    scope = _row_scope(latest['scope'])
    for run in runs.values():
        if not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
            continue
        metric = _run_finance_metric(analysis, run)
        if not metric or metric.get('kind') != kind:
            continue
        if kind == 'account_total' and not _account_total_metric_matches_item(metric, item):
            continue
        if not _metric_filters_cover_requirement(metric, item, scope):
            tried.append(_engine_run_gap(item, run, scope, 'metric_filters_differ'))
            continue
        narrower = _run_scope_narrower_fields(run, item, scope)
        if narrower:
            tried.append({**_engine_run_gap(item, run, scope, 'run_scope_narrower'), 'narrower_scope': narrower})
            continue
        rows = _result_set_required_rows(item, run, scope)
        if rows and _result_set_comparison_complete(kind, item, latest, run, rows):
            bases.append((run, rows))
        else:
            tried.append(_engine_run_gap(item, run, scope, 'actual_budget_pairs_incomplete' if rows
                                         else 'rows_do_not_cover_requirement'))
    if not bases:
        # Finance runs of this kind on exactly these bindings that still do not answer: say which and why, so
        # the same guidance is not repeated with no reason (review round 7).
        return {'locations': [], 'status': 'pending', **({'engine_runs': tried[-12:]} if tried else {})}
    max_rows = max(len(rows) for _, rows in bases)
    for run, rows in bases:
        if len(rows) != max_rows:
            continue
        locations = [
            {'run_id': run['id'], 'row': index, 'column': 'amount', 'output_hash': run.get('output_hash')}
            for index, _ in rows
        ]
        if not all((run['id'], location['row'], 'amount') in claimed for location in locations):
            continue
        if not all(_source_verified(location, checks) for location in locations):
            return {
                'locations': [
                    _result_set_location(location, evidence, 'pending')
                    for location in locations
                ],
                'status': 'pending',
            }
        return {
            'locations': [
                _result_set_location(location, evidence, 'answered')
                for location in locations
            ],
            'status': 'answered',
        }
    return {'locations': [], 'status': 'pending'}


UNMAPPED_ACCOUNT = '__unmapped__'


def _engine_run_gap(item, run, scope, reason):
    """Why a finance result-set run on the requirement's bindings does not answer the item."""
    rows = [row for row in (run.get('result') or {}).get('rows') or [] if isinstance(row, dict)]
    if not rows:
        return {'run_id': run['id'], 'rows': 0, 'reason': 'engine_run_empty'}
    # Every field the rows are compared on (_scope_matches): the item's grain keys and the whole requirement
    # scope (ledger, currency, unit …), not only organization/period/scenario.
    expected = _comparison_scopes(scope)['actual']
    listed = [key for key, field in GRAIN_LISTS if item.get(field)]
    keys = [*listed, *[key for key in expected if key not in listed]]
    blank = [key for key in keys if all(_run_row_value(run, row, key) in (None, '') for row in rows)]
    differing = {key: value for key, value in expected.items() if key not in listed and key not in blank
                 and any(_run_row_value(run, row, key) not in (None, '', value) for row in rows)}
    # Rows in another unit are converted (policies.<alias>.target_unit), never relabelled: stating the required
    # unit in scopes would label the source amounts with it unconverted, so it is not offered as a scope value.
    required = {key: expected[key] for key in [*blank, *differing] if key in expected
                and not (key == 'unit' and key in differing)}
    conversion = _unit_conversion(run, expected.get('unit')) if 'unit' in blank or 'unit' in differing else {}
    unmapped = sum(row.get('management_account') == UNMAPPED_ACCOUNT for row in rows)
    requested = _requested_grains(item) or {}
    present = {_row_grain(item, run, row) for row in rows}
    covered = {_row_grain(item, run, row) for row in rows if _scope_matches(run, row, scope)}
    # A grain with rows that are out of the requirement scope is not a grain without rows.
    missing = [_grain_record(item, grain) for grain in requested if grain not in present]
    unscoped = [_grain_record(item, grain) for grain in requested if grain in present and grain not in covered]
    return {'run_id': run['id'], 'rows': len(rows), 'reason': reason,
            **({'blank_fields': blank} if blank else {}),
            **({'differing_fields': differing} if differing else {}),
            **({'required_scope': required} if required else {}),
            **conversion,
            **({'unmapped_accounts': unmapped} if unmapped else {}),
            **({'missing_grains': missing[:12]} if missing else {}),
            **({'out_of_scope_grains': unscoped[:12]} if unscoped else {})}


def _unit_conversion(run, unit):
    """The target_unit a finance run's context must set, and on which aliases, for its amounts to be in `unit`:
    the aliases whose scope states another unit, else every bound alias. Only a run the normaliser wrote
    converts; a scenario run or the price-quantity bridge reads source amounts as they are."""
    if unit in (None, '') or not run.get('_unit_converting'):
        return {}
    scopes = _finance_scopes(run) if isinstance(run.get('finance_scope'), dict) else {}
    aliases = [alias for alias, scope in scopes.items() if isinstance(scope, dict)
               and scope.get('unit') not in (None, '', unit)] or sorted(scopes)
    return {'target_unit': unit, **({'target_unit_aliases': aliases} if aliases else {})}


def _unit_conversion_text(unit, aliases):
    paths = '、'.join(f'policies.{alias}.target_unit' for alias in aliases or ['<绑定别名>'])
    return (f'金额单位要按 {unit} 列示时：scopes 的 unit 只写表本身的金额单位，再用 finance_context_save 在 {paths} '
            f'写 {unit}，由财务引擎换算金额后重跑；只把 scopes 的 unit 改成 {unit} 不会换算金额，数会错。')


def _run_row_value(run, row, key):
    """What a finance run's row states for a field: the row's own value, else the one value its finance_scope
    (every bound input's scope) states."""
    if row.get(key) not in (None, ''):
        return row[key]
    scopes = _finance_scopes(run) if isinstance(run.get('finance_scope'), dict) else {}
    values = {str(value) for scope in scopes.values() if isinstance(scope, dict)
              for value in [scope.get(key)] if value not in (None, '')}
    if len(values) > 1:
        return sorted(values)  # inputs in different scopes: stated, but not one value
    return values.pop() if values else None


def _result_set_kind(item, environment=None):
    """Classify the shape; public routing also requires a verified source account.

    Without a source environment this is only a structural classification, used
    for explicit control-total filter semantics. Guidance and matching both
    supply the same environment before dispatching an inferred account total.
    """
    metric = _canonical_metric_name(item.get('metric'))
    if metric in RESULT_SET_METRICS:
        return metric
    if ((item.get('periods') or item.get('organizations')) and _native_account_item(item)
            and (environment is None or _ledger_account_item(item, environment))):
        return 'account_total'
    return None


def _account_total_metric_matches_item(metric, item):
    accounts = metric.get('accounts')
    return (
        isinstance(accounts, list)
        and len(accounts) == 1
        and str(accounts[0]) == item.get('metric')
    )


def _metric_filters_cover_requirement(metric, item, scope):
    filters = metric.get('filters') or {}
    if not isinstance(filters, dict):
        return False
    expected = _comparison_scopes(scope)
    dimensions = item.get('dimensions', {})
    for key, filtered in filters.items():
        if key == 'organization' and item.get('organizations'):
            required = item['organizations']
        elif key == 'period' and item.get('periods'):
            required = item['periods']
        elif key == 'scenario' and item.get('scenarios'):
            required = item['scenarios']
        elif key == 'management_account' and metric.get('kind') == 'account_total':
            required = item['metric']
        elif key in dimensions and key not in {'method', *INTENT_DIMENSION_KEYS}:
            required = dimensions[key]
        else:
            required = expected['actual'].get(key, expected['source'].get(key))
        if required is None:
            return False
        filtered_values = filtered if isinstance(filtered, (list, tuple, set, frozenset)) else [filtered]
        required_values = required if isinstance(required, (list, tuple, set, frozenset)) else [required]
        try:
            if set(filtered_values) != set(required_values):
                return False
        except TypeError:
            return False
    return True


def _run_scope_is_narrower_than_requirement(run, item, scope):
    return bool(_run_scope_narrower_fields(run, item, scope))


def _run_scope_narrower_fields(run, item, scope):
    """The values a finance run's bound scopes state that the requirement does not share (key: stated value).

    A converted input is read in the unit the engine wrote (_finance_scopes), not its source unit.
    """
    if not isinstance(run.get('finance_scope'), dict):
        return {}
    scopes = _finance_scopes(run)
    expected = _comparison_scopes(scope)
    periods = set(item.get('periods', []))
    scenarios = set(item.get('scenarios', []))
    narrower = {}
    for candidate in scopes.values():
        if not isinstance(candidate, dict):
            continue
        for key, value in candidate.items():
            if value in (None, '') or key in narrower:
                continue
            if key in expected['actual'] or key in expected['source']:
                expected_value = expected['actual'].get(key, expected['source'].get(key))
                if expected_value != value:
                    narrower[key] = value
                continue
            if key == 'organization' and item.get('organizations'):
                if set(item['organizations']) != {value}:
                    narrower[key] = value
                continue
            if key == 'scenario' and scenarios:
                if value not in scenarios:
                    narrower[key] = value
                continue
            if (
                key == 'scenario'
                and _result_set_kind(item) == 'control_totals'
                and not expected['actual'].get('scenario')
                and not expected['source'].get('scenario')
                and value in {'actual', 'budget'}
            ):
                continue
            if key in item.get('dimensions', {}):
                if item['dimensions'][key] != value:
                    narrower[key] = value
                continue
            if key == 'period' and periods:
                if periods != {value}:
                    narrower[key] = value
                continue
            narrower[key] = value
    return narrower


def _result_set_required_rows(item, run, scope):
    rows = []
    for index, row in enumerate(run.get('result', {}).get('rows', [])):
        if not _scope_matches(run, row, scope):
            continue
        if not _item_dimensions_match(item, row, run):
            continue
        if not _requested_grain_matches(item, run, row):
            continue
        rows.append((index, row))
    requested_grains = _requested_grains(item)
    if requested_grains is not None and {_row_grain(item, run, row) for _, row in rows} != set(requested_grains):
        return []
    return rows


def _item_dimensions_match(item, row, run=None):
    return _dimensions_match(item, row, run or {})


def _result_set_comparison_complete(kind, item, latest, run, rows):
    if kind != 'control_totals':
        return True
    bindings = latest.get('bindings', {})
    dimensions = item.get('dimensions', {}) if isinstance(item.get('dimensions'), dict) else {}
    needs_actual_budget = (
        {'actual', 'budget'}.issubset(set(bindings))
        or dimensions.get('scenario_compare') == 'actual_vs_budget'
    )
    if not needs_actual_budget:
        return True
    return _control_totals_actual_budget_pairs_complete(rows)


def _control_totals_actual_budget_pairs_complete(rows):
    scenarios_by_grain = {}
    for _, row in rows:
        if not isinstance(row, dict):
            return False
        scenario = row.get('scenario')
        if scenario not in {'actual', 'budget'}:
            return False
        grain = tuple((key, row.get(key)) for key in CONTROL_TOTAL_COMPARISON_GRAIN_KEYS if row.get(key) not in (None, ''))
        if not grain:
            return False
        scenarios_by_grain.setdefault(grain, set()).add(scenario)
    return bool(scenarios_by_grain) and all(scenarios == {'actual', 'budget'} for scenarios in scenarios_by_grain.values())


def _profit_bridge_group_required(item):
    dimensions = item.get('dimensions', {}) if isinstance(item.get('dimensions'), dict) else {}
    return (
        _canonical_metric_name(item.get('metric')) == 'profit'
        and _canonical_method_name(dimensions.get('method')) == 'revenue_minus_cost_minus_expense'
        and dimensions.get('dimension') == 'management_account'
        and dimensions.get('scenario_compare') == 'actual_vs_budget'
    )


def _variance_revision_spec(analysis, run):
    """The finance_spec an explain_variance run ran with ({} if it holds none), or None when the run is not a
    finance variance run whose revision matches it."""
    if run.get('engine') != 'finance':
        return None
    analysis_id = run.get('analysis_id')
    if not analysis_id:
        return None
    try:
        revision = analysis.get_analysis(analysis_id)
    except FoundryError:
        return None
    if (
        revision.get('engine') != 'finance'
        or revision.get('operation') != 'variance'
        or revision.get('finance_context_id') != run.get('finance_context_id')
        or revision.get('bindings') != run.get('bindings')
    ):
        return None
    spec = revision.get('finance_spec')
    return spec if isinstance(spec, dict) else {}


def _run_finance_variance_method(analysis, run):
    if _variance_revision_spec(analysis, run) is None:
        return None
    result = run.get('result', {})
    if not isinstance(result, dict):
        return None
    return _canonical_method_name(result.get('method'))


# The lines a profit bridge reads with account_signs (finance_metrics._management_pnl multiplies each undirected
# row of the line by its sign).
BRIDGE_SIGNED_LINES = ('revenue', 'cost', 'expense')


def _closure_not_counted_reason(analysis, run):
    """Why the closure of this finance run proves nothing about the requirement's lines, or None.

    account_signs state which way a ledger books a line (1 or -1); any other factor scales every undirected
    row of the line, and the scaled bridge still closes (issue #25), the way a recipe scale that is not a unit
    change proves only a multiplication (decision 1). A comparison of one scenario with itself on the same
    filters compares the rows with themselves and closes at 0 (issue #26).
    """
    if run.get('engine') != 'finance' or not _comparison_run(run):
        return None
    result = run.get('result') if isinstance(run.get('result'), dict) else {}
    spec = _variance_revision_spec(analysis, run)
    if spec is not None and _canonical_method_name(result.get('method')) == 'revenue_minus_cost_minus_expense':
        signs = spec.get('account_signs')
        if signs not in (None, {}) and (not isinstance(signs, dict) or not all(
                _unit_sign(value) for key, value in signs.items() if str(key) in BRIDGE_SIGNED_LINES)):
            return 'account_signs_not_unit'
    if _same_side_comparison(result):
        return 'comparison_same_side'
    return None


def _same_side_comparison(result):
    """Both sides select the same rows: one scenario, and the sides' scopes as the engine read them off the rows
    (ledger, organization, period, currency, unit) are the same on every bridge row, whatever filters restate
    them. A year-on-year bridge differs in its period. Rows without side scopes (the price-quantity bridge)
    compare the two sides' filters."""
    comparison = result.get('comparison') if isinstance(result.get('comparison'), dict) else {}
    scenario = comparison.get('actual_scenario')
    if scenario is None or scenario != comparison.get('baseline_scenario'):
        return False
    # A group the engine assumed zero on one side (missing_groups_as_zero) carries only its declared scope.
    rows = [row for row in result.get('rows') or [] if isinstance(row, dict) and row.get('comparison_status') == 'complete'
            and isinstance(row.get('actual_scope'), dict) and isinstance(row.get('baseline_scope'), dict)]
    if rows:
        return all(_without_filters(row['actual_scope']) == _without_filters(row['baseline_scope']) for row in rows)
    return _filter_sets(comparison.get('actual_filters')) == _filter_sets(comparison.get('baseline_filters'))


def _without_filters(scope):
    return {key: value for key, value in scope.items() if key != 'filters'}


def _filter_sets(filters):
    if not isinstance(filters, dict):
        return filters
    try:
        return {key: frozenset(value if isinstance(value, (list, tuple, set, frozenset)) else [value])
                for key, value in filters.items()}
    except TypeError:
        return filters


def _unit_sign(value):
    if isinstance(value, bool):
        return False
    try:
        return abs(Decimal(str(value))) == 1
    except (InvalidOperation, ValueError):
        return False


GRAIN_FIELD_LISTS = dict(GRAIN_LISTS)
# Fields that pick individual source rows (finance_model's source_row and TRACE_FIELDS): a comparison filtered on them
# is a bridge of those rows. A filter on any other field the requirement does not pin (posting_status, line_type,
# account_code) is how some ledgers select the period's own movement, and stays as on main.
ROW_IDENTITY_KEYS = frozenset({'source_row', 'doc_id', 'line_id'})


def _comparison_filters_cover(item, run, scope, row=None):
    """Whether an explain_variance run compares the rows the requirement asks for (issue #26).

    A filter on a field the requirement pins (the item's own dimensions, organizations, periods and scenarios,
    the scope's values for that side) must restate it; a scenario filter must include the side's own scenario.
    A filter picking individual source rows, documents or lines (ROW_IDENTITY_KEYS) makes the bridge a bridge of
    those rows: it still closes, but it is not the requirement's amount. On the baseline side a field the
    requirement pins only for the actual side (a flat scope's period) is the comparison's baseline, as the scope
    match reads it. A field the cited `row` states is one the bridge groups by: its filter picks groups, and the
    row is the whole of its own group, which the scope and grain match check. Filters on other fields are left
    as on main.
    """
    comparison = (run.get('result') or {}).get('comparison')
    if not isinstance(comparison, dict):
        return True
    expected = _comparison_scopes(scope)
    dimensions = item.get('dimensions') if isinstance(item.get('dimensions'), dict) else {}
    for side in ('actual', 'baseline'):
        filters = comparison.get(f'{side}_filters')
        if filters in (None, {}):
            continue
        if not isinstance(filters, dict):
            return False
        for key, filtered in filters.items():
            if isinstance(row, dict) and row.get(key) not in (None, ''):
                continue
            try:
                values = set(filtered if isinstance(filtered, (list, tuple, set, frozenset)) else [filtered])
            except TypeError:
                return False
            listed = item.get(GRAIN_FIELD_LISTS.get(key, '')) or []
            if key == 'scenario':
                if comparison.get(f'{side}_scenario') in values:
                    continue  # the side's rows already have its own scenario; a filter naming it takes none away
                return False
            if key in dimensions and key not in {'method', *INTENT_DIMENSION_KEYS}:
                required = dimensions[key]
            elif key in expected[side]:
                required = expected[side][key]
            elif listed and (side == 'actual' or key != 'period'):
                if not values <= set(listed):
                    return False
                continue
            elif side == 'baseline' and (listed or key in expected['actual'] or key in expected['source']):
                continue
            elif key in expected['source']:
                required = expected['source'][key]
            elif key in ROW_IDENTITY_KEYS:
                return False
            else:
                continue
            required_values = required if isinstance(required, (list, tuple, set, frozenset)) else [required]
            try:
                if values != set(required_values):
                    return False
            except TypeError:
                return False
    return True


def _with_comparison_filters(item, run, scope, location):
    """A cited cell of a comparison run whose filters take part of the rows: reported, never counted."""
    rows = (run.get('result') or {}).get('rows') or []
    row = rows[location['row']] if isinstance(location.get('row'), int) and 0 <= location['row'] < len(rows) else None
    if (location['status'] not in COUNTED_STATUSES or not _comparison_run(run)
            or _comparison_filters_cover(item, run, scope, row)):
        return location
    return {**location, 'status': 'pending',
            'evidence': {**location['evidence'], 'evidence_basis': None, 'not_counted_reason': 'comparison_filters_differ'}}


def _profit_bridge_candidate_locations(analysis, item, run, evidence, scope):
    by_line = _profit_bridge_native_group(analysis, item, run, evidence, scope)
    if by_line is None:
        return []
    return [by_line[line] for line in PROFIT_BRIDGE_REQUIRED_LINES]


def _profit_bridge_locations(analysis, item, run, claimed_by_row, evidence, scope):
    locations = _profit_bridge_candidate_locations(analysis, item, run, evidence, scope)
    if not locations:
        return []
    if any('contribution' not in claimed_by_row.get((run['id'], location['row']), set()) for location in locations):
        return []
    return locations


def _profit_bridge_native_group(analysis, item, run, evidence, scope):
    if not _profit_bridge_group_required(item):
        return None
    method = 'revenue_minus_cost_minus_expense'
    if _run_finance_variance_method(analysis, run) != method:
        return None
    rows = run.get('result', {}).get('rows', [])
    by_line = {}
    group_ids = set()
    for index, row in enumerate(rows):
        if not _scope_matches(run, row, scope) or not _dimensions_match(item, row, run):
            continue
        metric = row.get('metric')
        if metric not in PROFIT_BRIDGE_REQUIRED_LINES:
            continue
        member = evidence['members'].get((run['id'], index, 'contribution'))
        if not member or member.get('group_type') != 'profit_bridge':
            return None
        if member.get('group_status') != 'complete' or member.get('closure_status') != 'passed':
            return None
        group_ids.add(member.get('group_id'))
        by_line[metric] = {'run_id': run['id'], 'row': index, 'column': 'contribution', 'output_hash': run.get('output_hash')}
    if set(by_line) != set(PROFIT_BRIDGE_REQUIRED_LINES) or len(group_ids) != 1:
        return None
    return by_line


def _result_set_location(location, evidence, status):
    member = evidence['members'].get((location['run_id'], location['row'], location['column']))
    metadata = {}
    if member:
        metadata = {
            'fact_id': member.get('fact_id'),
            'group_id': member.get('group_id'),
            'group_type': member.get('group_type'),
            'group_status': member.get('group_status'),
            'closure_status': member.get('closure_status'),
            'member_state': member.get('member_state'),
        }
    return {**location, 'evidence': metadata, 'status': status}


def _closed_metric_key(item, scenario=None):
    """The amount class an item is gated as, or None for a known non-amount.

    Every item is an amount unless its metric is a ratio, a count or a physical quantity, or it asks only
    for ratio scenarios (achievement_ratio …); `scenario`, the cited row's scenario, exempts that one grain
    of an item that lists it. A count or quantity whose name also names an amount (price_volume,
    revenue_by_area) is an amount. A recognised P&L name gives its class (营业收入 → revenue, NetProfit →
    profit, price_volume → price_quantity); any other name, including one nothing here recognises, is the
    class 'amount' and is gated all the same.
    """
    if _known_non_amount(item, scenario):
        return None
    return _pnl_class(item.get('metric')) or 'amount'


def _known_non_amount(item, scenario=None):
    metric = item.get('metric')
    if _canonical_metric_name(metric) in NON_AMOUNT_METRICS or str(metric or '').strip().lower() in {
            str(alias).lower() for alias in METRIC_LABELS['ratio']}:
        return True
    scenarios = [str(value).strip().lower() for value in item.get('scenarios') or []]
    if scenarios and all(value in RATIO_SCENARIOS for value in scenarios):
        return True
    if scenarios and isinstance(scenario, str) and scenario.strip().lower() in RATIO_SCENARIOS:
        return True
    return _non_amount_label(str(metric or ''))


def _label_words(text):
    """Lowercase English words of a label, camelCase split (NetProfit → net, profit)."""
    return re.findall(r'[a-z]+', re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', text).lower())


def _non_amount_label(text):
    head = text.strip()
    while True:
        # A trailing （%） or (次) names the unit: a percentage is a ratio; otherwise read the name before it.
        match = re.search(r'\s*[（(]([^（）()]*)[)）]\s*$', head)
        if not match:
            break
        if '%' in match.group(1) or '％' in match.group(1):
            return True
        head = head[:match.start()]
    words = _label_words(head)
    english_head = words[-1] if words and not re.search(r'[\u4e00-\u9fff]\s*$', head) else None
    # Any ratio is exempt, whatever it is a ratio of (decision 4): 毛利率, revenue_growth_rate.
    if head.endswith(RATIO_LABEL_SUFFIXES) or english_head in RATIO_HEAD_TOKENS:
        return True
    if head.endswith(QUANTITY_LABEL_SUFFIXES) or english_head in QUANTITY_HEAD_TOKENS:
        return not _names_an_amount(head, words)
    return False


def _price_volume_name(text):
    """price_quantity, price_volume_mix, 价量分析 …: a price and a volume named together is the price-quantity bridge."""
    words = set(_label_words(text))
    if words & {'price', 'prices', 'pricing'} and words & {'volume', 'volumes', 'quantity', 'quantities', 'qty'}:
        return True
    return '价量' in text or '量价' in text


def _names_an_amount(text, words):
    """Whether a name with a count/quantity/area head also names an amount (price_volume, revenue_by_area)."""
    if len(words) >= 2 and words[-2] in QUANTITY_QUALIFIERS:
        words = [*words[:-2], words[-1]]  # sales_volume: `sales` qualifies the quantity
    if any(word in AMOUNT_LABEL_TOKENS or word in AMOUNT_MARKER_WORDS for word in words):
        return True
    if any(bigram in AMOUNT_LABEL_TOKEN_PAIRS for bigram in zip(words, words[1:])):
        return True
    return any(stem in text for _key, stems in AMOUNT_LABEL_STEMS for stem in stems) or any(
        stem in text for stem in AMOUNT_MARKER_STEMS)


def _named_metric(metric):
    """The METRIC_LABELS key a metric name is, by its key or one of its aliases in any case (营业收入 → revenue,
    Revenue → revenue, 其他收益 → other_income), else None."""
    canonical = _canonical_metric_name(metric)
    if canonical in METRIC_LABELS:
        return canonical
    lowered = str(metric or '').strip().lower()
    for key in sorted(CLOSED_EVIDENCE_METRICS):
        if lowered == key or lowered in {str(alias).lower() for alias in METRIC_LABELS.get(key, ())}:
            return key
    return next((key for key, aliases in METRIC_LABELS.items() if key not in CLOSED_EVIDENCE_METRICS
                 and (lowered == key or lowered in {str(alias).lower() for alias in aliases})), None)


def _pnl_class(metric):
    """revenue/profit/cost/expense when the name is recognisably one of those lines, price_quantity for a
    price-quantity bridge, else None."""
    canonical = _canonical_metric_name(metric)
    if canonical in CLOSED_EVIDENCE_METRICS:
        return canonical
    text = str(metric or '').strip()
    if canonical == 'price_quantity' or _price_volume_name(text):
        return 'price_quantity'
    named = _named_metric(metric)
    if named in CLOSED_EVIDENCE_METRICS:
        return named
    if named:
        return None  # other_income and its aliases are amounts of their own class
    for key, stems in AMOUNT_LABEL_STEMS:
        if any(stem in text for stem in stems):
            return key
    words = _label_words(text)
    pair = next((AMOUNT_LABEL_TOKEN_PAIRS[bigram] for bigram in zip(words, words[1:])
                 if bigram in AMOUNT_LABEL_TOKEN_PAIRS), None)
    return pair or next((AMOUNT_LABEL_TOKENS[word] for word in words if word in AMOUNT_LABEL_TOKENS), None)


def _location_evidence_status(item, location, member, recipe=None, *, native_total=False, scenario=None):
    """Status and server-derived evidence_basis of one cited cell.

    Every item except a known non-amount (see _closed_metric_key) is an amount. An amount counts only on
    engine closure (engine == 'finance'), on the finance engine's own unfiltered run_metric account_total of
    exactly the ledger account the item names (`native_total`; never for revenue/profit/cost/expense, see
    _native_account_item), on a passing, cited, in-binding direct/sum/diff recipe with a unit
    scale, or, for an amount outside revenue/profit/cost/expense and the price-quantity bridge, on the
    finance engine's own output of it or a server-side structured_aggregate of the bound snapshot.
    A factor recipe reaches `estimated` for every metric, never answered; script output, script-built
    closures, ratio recipes and free scales are not counted for amounts.
    """
    if not member and not recipe:
        return 'pending', {'evidence_basis': None, 'not_counted_reason': 'no_evidence_record'}
    metadata = {
        'fact_id': (member or {}).get('fact_id'),
        'group_id': (member or {}).get('group_id'),
        'group_type': (member or {}).get('group_type'),
        'group_status': (member or {}).get('group_status'),
        'closure_status': (member or {}).get('closure_status'),
        'member_state': (member or {}).get('member_state'),
        **_recipe_metadata(recipe),
    }
    member = member or {}
    if member.get('collection_manual_inputs'):
        return 'pending', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'unverified_manual_inputs'}
    if member.get('member_state') == 'missing':
        return 'missing_data', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'evidence_incomplete'}
    if member.get('member_state') == 'not_applicable':
        return 'not_applicable', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'method_not_applicable'}
    if member.get('comparison_status') == 'partial':
        # One side has no source rows for the account: its line, and the profit line built on it, compare
        # against nothing. Whatever backs the cell, it is not a complete comparison.
        return 'missing_data', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'comparison_partial'}
    if member.get('c2c_estimated'):
        # A contract_to_cash cell depending on a rule the manager has not confirmed (default or
        # assistant-chosen tax rate, vacancy share, proration, etc.) is an estimate, never answered.
        return 'estimated', {**metadata, 'evidence_basis': 'estimate'}
    amount = _closed_metric_key(item, scenario)
    if member.get('template_id'):
        # Registered forecasts answer only an explicitly requested model output.
        # They never become historical ledger facts through their P&L shape.
        if ((item.get('dimensions') or {}).get('template_id') != member['template_id']
                or item.get('metric') != member.get('template_metric') or not member.get('engine_sources_verified')):
            return 'not_applicable', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'template_evidence_not_qualified'}
        return 'answered', {**metadata, 'evidence_basis': 'source_calculation'}
    if member.get('amount_basis') == 'quantity_times_price' and item.get('metric') != 'price_quantity':
        return 'not_applicable', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'derived_revenue_not_ledger_amount'}
    source_recipe = bool(
        recipe and recipe.get('counted') and recipe['evidence_class'] in SOURCE_EVIDENCE_BASES
        and recipe.get('kind') != 'ratio' and amount is not None
    )
    # A plain result row has no closure rule: an empty sibling column (a column only another row carries is
    # stored as null on this one) says nothing about a cited cell of it, whatever backs the cell (a source
    # recipe, a factor estimate, a ratio's script value). Only rule-bearing groups (bridges, ratios) can void
    # a cell; the cell's own missing value was handled above.
    if member.get('group_type') != 'calculation_row' and member.get('group_status') in {
            'missing_data', 'scope_mismatch', 'unit_mismatch', 'closure_mismatch'}:
        return 'missing_data', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'evidence_incomplete'}
    # A bridge whose other line is partial still closes this line: partial cells were returned above.
    engine_closed = bool(member.get('engine_closed')) and member.get('group_status') in {'complete', 'partial'}
    estimate = bool(recipe and recipe.get('counted') and recipe['evidence_class'] == 'estimate')
    if amount is None:
        # Known non-amounts keep their current rule (script ratio values are a recorded phase-1 gap),
        # except that a cell the writer backed with a factor recipe is an estimate, never an answer.
        counted = recipe if (recipe or {}).get('counted') and recipe['evidence_class'] in SOURCE_EVIDENCE_BASES else None
        if estimate and not engine_closed:
            return 'estimated', {**metadata, 'evidence_basis': 'estimate'}
        if not member and not counted:
            return 'pending', {**metadata, 'evidence_basis': None, 'not_counted_reason': 'no_evidence_record'}
        basis = 'engine_closed' if engine_closed else counted['evidence_class'] if counted else _output_basis(member)
        return 'answered', {**metadata, 'evidence_basis': basis}
    if source_recipe:
        return 'answered', {**metadata, 'evidence_basis': recipe['evidence_class']}
    if engine_closed:
        return 'answered', {**metadata, 'evidence_basis': 'engine_closed'}
    if native_total and member.get('engine_output') and member.get('engine_sources_verified'):
        # The finance engine's own total of exactly this account (not a script's copy of it).
        return 'answered', {**metadata, 'evidence_basis': 'engine_output'}
    if amount not in CLOSURE_OR_RECIPE_AMOUNTS and _server_output(member) and not estimate and not member.get('c2c_recipe_only'):
        if _aggregate_statistic_of_money(item, member):
            return 'not_applicable', {**metadata, 'evidence_basis': 'aggregate_output',
                                      'not_counted_reason': 'aggregate_statistic_not_amount'}
        # Outside the four P&L lines the engine's own output of the amount (finance_scenario_run,
        # run_metric columns) or a server-side structured aggregate of the bound snapshot answers it;
        # only revenue/profit/cost/expense need closure or a recipe (decision 1).
        return 'answered', {**metadata, 'evidence_basis': _output_basis(member)}
    if estimate:
        return 'estimated', {**metadata, 'evidence_basis': 'estimate'}
    return 'not_applicable', {**metadata, 'evidence_basis': _uncounted_basis(member),
                              'not_counted_reason': _amount_not_counted_reason(member, recipe)}


def _aggregate_value_counts(run):
    """For each (result_key, measure) of a structured_aggregate run, how many included detail rows have a value
    for the measure, read once per run; None where the run keeps no detail rows."""
    details = (run.get('result') or {}).get('detail_rows')
    if not isinstance(details, list):
        return None
    counts = {}
    for detail in details:
        if not isinstance(detail, dict) or not detail.get('included', True):
            continue
        for measure, value in (detail.get('measure_values') or {}).items():
            if value not in (None, ''):
                key = (detail.get('result_key'), measure)
                counts[key] = counts.get(key, 0) + 1
    return counts


def _aggregate_row_count(run, row, column, counts):
    """How many source rows with a value for measure `column` the aggregate's output row `row` summarises (from
    `counts`, _aggregate_value_counts of the run), or its source rows where the run keeps no detail rows."""
    rows = (run.get('result') or {}).get('rows') or []
    output = rows[row] if isinstance(row, int) and not isinstance(row, bool) and 0 <= row < len(rows) else None
    if not isinstance(output, dict):
        return None
    if counts is not None and output.get('result_key') is not None:
        return counts.get((output['result_key'], column), 0)
    sources = output.get('source_rows')
    return len(sources) if isinstance(sources, list) else None


def _aggregate_measure(run, column):
    """The aggregation of a structured_aggregate measure column, or None for any other column."""
    plan = run.get('aggregate_plan') if isinstance(run.get('aggregate_plan'), dict) else {}
    measures = plan.get('measures') if isinstance(plan.get('measures'), list) else []
    return next((measure.get('aggregation') for measure in measures
                 if isinstance(measure, dict) and measure.get('name') == column), None)


# Issue #28: a structured_aggregate count, distinct count, minimum or maximum does not answer an item whose name
# asks for money, unless its name, bracketed unit or label asks for that statistic. The default is main's: only a
# name ending in an unambiguous money word is refused.
MONEY_HEAD_STEMS = ('余额', '金额', '总额', '净额', '发生额', '账款', '应收款', '应付款', '预付款', '预收款', '收入',
                    '收益', '损益', '成本', '费用', '利润', '现金', '资金')
MONEY_HEAD_WORDS = frozenset({
    'amount', 'amounts', 'balance', 'balances', 'revenue', 'revenues', 'income', 'gains', 'cost', 'costs', 'expense',
    'expenses', 'profit', 'profits', 'cash', 'receivable', 'receivables', 'payable', 'payables',
})
# Cues, anywhere in the metric or the item's label, that the item asks for a count or for one row's extreme. They
# are read broadly: a cue only ever leaves an item as on main.
COUNT_CUES = ('数', '笔', '次', '户', '个', '件', '张', '家', '条', '项', '量', '多少', '＃', '#')
COUNT_WORDS = frozenset({'count', 'counts', 'number', 'numbers', 'num', 'nums', 'cnt', 'qty', 'quantity', 'quantities',
                         'pcs', 'no', 'many', 'frequency', 'times', 'occurrences'})
EXTREME_CUES = ('最', '峰', '谷', '极', '顶', '底', '高点', '低点', '高位', '低位', '上限', '下限', '第一', '单笔')
EXTREME_WORDS = frozenset({'max', 'min', 'maximum', 'minimum', 'maximal', 'minimal', 'largest', 'smallest', 'highest',
                           'lowest', 'peak', 'top', 'most', 'least', 'greatest', 'biggest', 'cheapest', 'priciest',
                           'ceiling', 'floor', 'upper', 'lower', 'record', 'extreme', 'trough', 'bottom', 'high', 'low',
                           'first', 'single'})
BRACKETED_TAIL = re.compile(r'\s*[（(【\[]([^（）()【】\[\]]*)[)）】\]]\s*$')


def _name_parts(name):
    """A name without its trailing bracketed units, and those units (应收账款余额（笔）→ 应收账款余额, ['笔'])."""
    text = str(name or '').strip()
    units = []
    while True:
        match = BRACKETED_TAIL.search(text)
        if not match:
            return text, units
        units.append(match.group(1).strip())
        text = text[:match.start()]


def _money_head(metric):
    """Whether a metric name asks for money: a named amount (METRIC_LABELS, other_income, 其他收益) or a name that
    ends, before any bracketed unit, in an unambiguous money word (应收账款余额, 应收金额, receivable_balance)."""
    text = str(metric or '').strip()
    lowered = text.lower()
    if any(lowered == key or lowered in {str(alias).lower() for alias in aliases}
           for key, aliases in METRIC_LABELS.items() if key not in NON_AMOUNT_METRICS):
        return True
    head, _units = _name_parts(text)
    if re.search(r'[\u4e00-\u9fff]\s*$', head):
        return head.rstrip().endswith(MONEY_HEAD_STEMS)
    words = _label_words(head)
    return bool(words) and words[-1] in MONEY_HEAD_WORDS


def _asks_for_statistic(name, aggregation):
    """Whether a name (or label) carries any cue that it asks for a count, or, for min/max, for an extreme."""
    text = str(name or '').strip()
    if not text:
        return False
    words = set(_label_words(text))
    if aggregation in {'min', 'max'}:
        return any(cue in text for cue in EXTREME_CUES) or bool(words & EXTREME_WORDS)
    return any(cue in text for cue in COUNT_CUES) or bool(words & COUNT_WORDS)


def _aggregate_statistic_of_money(item, member):
    """A structured_aggregate count, distinct count, minimum or maximum cited for an item whose name asks for
    money (应收账款余额, other_income, 应收金额 …) is a statistic of the snapshot's rows, not that amount (issue #28);
    only a sum states the amount itself. Where the metric or the item's label carries any cue for that statistic
    (应收金额笔数, 逾期应收款（笔）, number_of_receivables, 单笔最大应收金额), or the minimum or maximum is of one
    source row, it answers as on main.
    """
    aggregation = member.get('aggregate_measure')
    if not member.get('aggregate_output') or aggregation in (None, 'sum'):
        return False
    if any(_asks_for_statistic(item.get(field), aggregation) for field in ('metric', 'label')):
        return False
    if aggregation in {'min', 'max'} and member.get('aggregate_rows') == 1:
        return False  # the minimum or maximum of one row's value is that row's amount
    return _money_head(item.get('metric'))


def _server_output(member):
    return bool((member.get('engine_output') and member.get('engine_sources_verified')) or member.get('aggregate_output'))


def _output_basis(member):
    if member.get('engine_output'):
        return 'engine_output'
    return 'aggregate_output' if member.get('aggregate_output') else 'script_output'


def _uncounted_basis(member):
    if member.get('closure_status') == 'passed' and not member.get('engine_output'):
        return 'internal_only'
    return _output_basis(member) if member else None


def _amount_not_counted_reason(member, recipe):
    if recipe and recipe.get('rejected_reason'):
        return recipe['rejected_reason']
    if recipe and recipe.get('counted') and recipe.get('kind') == 'ratio':
        return 'ratio_recipe_cannot_prove_amount'
    if member.get('closure_not_counted_reason'):
        return member['closure_not_counted_reason']
    if member.get('engine_output'):
        return 'engine_output_without_closure'
    if member.get('aggregate_output'):
        return 'aggregate_output_without_closure'
    if member.get('closure_status') == 'passed':
        return 'script_closure_not_counted'
    return 'script_output_without_recipe'


def _recipe_metadata(recipe):
    if not recipe:
        return {}
    return {
        'recipe_ids': list(recipe['recipe_ids']),
        'recipe_hash': recipe['recipe_hash'],
        'recipe_kind': recipe.get('kind'),
        'recipe_scale': recipe.get('scale'),
        'recipe_location': recipe.get('location'),
        **({'factor': recipe['factor']} if recipe.get('factor') else {}),
        **({'precision_hint': recipe['precision_hint']} if recipe.get('precision_hint') else {}),
        # Which cells the assistant chose is not yet reviewed; the draft watermark stays.
        'mapping_review': 'unreviewed',
    }


def _cell_evidence_status(item, location, evidence, *, native_total=False, row=None):
    key = (location['run_id'], location['row'], location['column'])
    return _location_evidence_status(item, location, evidence['members'].get(key), (evidence.get('recipes') or {}).get(key),
                                     native_total=native_total, scenario=(row or {}).get('scenario'))


def _claim_fixup(item, run, row_index, row, column, evidence, reason='valid_candidate_not_claimed', *, native_total=False):
    location = {'run_id': run['id'], 'row': row_index, 'column': column, 'output_hash': run.get('output_hash')}
    status, metadata = _cell_evidence_status(item, location, evidence, native_total=native_total, row=row)
    fact_id = metadata.get('fact_id')
    if status != 'answered' or not fact_id:
        return None
    return {
        'code': 'add_calculation_claim',
        'requirement_item_id': item['id'],
        **location,
        'value': row.get(column),
        'fact_id': fact_id,
        'reason': reason,
    }


def _run_inputs_match_requirement(run, requirement):
    """The run read the requirement's recorded snapshots (same dataset, data and source hashes).

    Like _bindings_match, a requirement with a single binding accepts that snapshot under any run alias;
    with several bindings each snapshot must sit under the requirement's own alias.
    """
    basis = requirement.get('semantic_basis') if isinstance(requirement, dict) else None
    sources = basis.get('sources') if isinstance(basis, dict) else None
    if not sources:
        return True
    run_bindings = run.get('bindings') or {}
    single = len(requirement.get('bindings') or {}) == 1
    for alias, source in sources.items():
        aliases = [alias, *sorted(name for name, dataset_id in run_bindings.items()
                                  if single and name != alias and dataset_id == source.get('dataset_id'))]
        if not any(_run_alias_reads(run, name, source) for name in aliases):
            return False
    return True


def _run_alias_reads(run, alias, source):
    return ((run.get('bindings') or {}).get(alias) == source.get('dataset_id')
            and (run.get('input_hashes') or {}).get(alias) == source.get('data_hash')
            and (run.get('source_hashes') or {}).get(alias) == source.get('source_hash'))


# Fixups that trace a cell to its source: drilldown_fact for engine rows, a source recipe for script rows.
SOURCE_FIXUP_CODES = frozenset({'verify_source', 'add_source_recipe'})
# Runs whose rows drilldown_fact can record as verified (finance_service.drilldown_fact trusted_run).
DRILLDOWN_VERIFIABLE_ENGINES = frozenset({'finance', 'structured_aggregate'})


def _source_fixup(item, location, checks, run=None, *, required=False):
    """How to trace a cited cell to its source, when the item (or its result set) needs that.

    drilldown_fact only verifies finance-engine and verified-aggregate rows; on a script cell it returns
    'missing', so script cells are pointed at a passing source recipe instead, and only when the cell
    already counts (an uncounted cell's own fixups say what would count, which also traces it).
    """
    if not (item.get('requires_drilldown') or required) or _location_provenance(location, checks):
        return None
    fact_id = (location.get('evidence') or {}).get('fact_id')
    if not fact_id:
        return None
    base = {key: location[key] for key in ('run_id', 'row', 'column', 'output_hash')}
    if not required and location.get('status') not in {'answered', 'estimated'}:
        # Tracing a cell that does not count changes nothing (an aggregated revenue stays uncounted after
        # drilldown_fact); the item's own fixups say what would count. Result-set rows are always traced.
        return None
    if run is not None and run.get('engine') not in DRILLDOWN_VERIFIABLE_ENGINES:
        if location.get('status') != 'answered':
            return None
        return {
            'code': 'add_source_recipe',
            'requirement_item_id': item['id'],
            'location': base,
            'fact_id': fact_id,
            'recipe_kinds': ['direct', 'sum', 'diff', 'ratio'],
            'reason': 'script_cell_traced_by_recipe',
        }
    return {
        'code': 'verify_source',
        'requirement_item_id': item['id'],
        'location': base,
        'fact_id': fact_id,
        'reason': 'drilldown_required' if item.get('requires_drilldown') else 'result_set_requires_source_check',
    }


def _dedupe_fixups(fixups):
    seen = set()
    deduped = []
    for fixup in fixups:
        if not isinstance(fixup, dict):
            continue
        key = _hash(fixup)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(fixup)
    return deduped


def _result_set_candidate_fixups(analysis, item, latest, runs, checks, evidence, claimed, environment):
    kind = _result_set_kind(item, environment)
    if not kind:
        return []
    fixups = []
    for run in runs.values():
        if not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
            continue
        if not _run_inputs_match_requirement(run, latest):
            continue
        metric = _run_finance_metric(analysis, run)
        if not metric or metric.get('kind') != kind:
            continue
        if kind == 'account_total' and not _account_total_metric_matches_item(metric, item):
            continue
        if not _metric_filters_cover_requirement(metric, item, _row_scope(latest['scope'])):
            continue
        if _run_scope_is_narrower_than_requirement(run, item, _row_scope(latest['scope'])):
            continue
        rows = _result_set_required_rows(item, run, _row_scope(latest['scope']))
        if not rows:
            continue
        if run.get('result', {}).get('truncated'):
            fixups.append({
                'code': 'result_set_incomplete',
                'requirement_item_id': item['id'],
                'run_id': run['id'],
                'row_count': run.get('result', {}).get('row_count', len(run.get('result', {}).get('rows', []))),
                'reason': 'run_result_truncated',
            })
            continue
        row_fixups = []
        source_fixups = []
        for index, row in rows:
            if (run['id'], index, 'amount') in claimed:
                continue
            # The finance engine's own run_metric rows are what the result set counts (see
            # _result_set_requirement_status), whatever amount class the item's name has.
            claim = _claim_fixup(item, run, index, row, 'amount', evidence, native_total=True)
            if not claim:
                row_fixups = []
                break
            row_fixups.append(claim)
            location = _result_set_location(
                {'run_id': run['id'], 'row': index, 'column': 'amount', 'output_hash': run.get('output_hash')},
                evidence, 'answered'
            )
            # The result set only answers once every row is source-checked, requires_drilldown or not.
            source = _source_fixup(item, location, checks, run, required=True)
            if source:
                source_fixups.append(source)
        fixups.extend(row_fixups)
        fixups.extend(source_fixups)
    return fixups


def _native_scope_conflict(run, row, item, latest):
    """A named contradiction among several bound inputs. A single-input run keeps the plain not-in-scope path."""
    scope = _item_scope(item, latest.get('scope') or {})
    proof = _native_price_quantity_scope_proof(run, row, _comparison_scopes(scope), scope.get('scenario'))
    if proof is None or len(run.get('bindings') or {}) < 2 or not _native_proof_rejects_generic_match(proof):
        return None
    return proof


_PQ_GAP_CODES = frozenset({
    'price_quantity_missing', 'volume_mix_price_unmatched_products', 'volume_mix_price_side_missing',
    'volume_mix_price_nonpositive_quantity', 'volume_mix_price_zero_actual_volume',
})


def _states_other_value(record, expected):
    return any(record.get(key) not in (None, '') and record[key] != value for key, value in expected.items())


def _price_quantity_input_gaps(item, runs, locations, latest):
    """Products the native bridge could not close. A's closed row does not answer B.

    A price/quantity item answers for its whole basket. A plain revenue item only
    inherits the gaps of a bridge it actually cites.
    """
    dimensions = item.get('dimensions') if isinstance(item.get('dimensions'), dict) else {}
    expected = _comparison_scopes(_item_scope(item, latest.get('scope') or {}))['actual']
    pinned = next((value for value in (dimensions.get('product'), expected.get('product'))
                   if isinstance(value, str)), None)
    metric = _canonical_metric_name(item.get('metric'))
    method = _canonical_method_name(dimensions.get('method'))
    native_item = metric == 'price_quantity' or (isinstance(method, str) and method in PRICE_QUANTITY_METHODS)
    if not native_item and metric != 'revenue':
        return []
    cited = {location.get('run_id') for location in locations}
    gaps = []
    for run in runs.values():
        run_method = _run_method(run)
        bound = [scope for scope in _finance_scopes(run).values() if isinstance(scope, dict)]
        if run_method not in PRICE_QUANTITY_METHODS or (
                bound and all(_states_other_value(scope, expected) for scope in bound)):
            continue
        if (not native_item and run.get('id') not in cited) or (isinstance(method, str) and run_method != method):
            continue
        for diagnostic in (run.get('result') or {}).get('diagnostics') or []:
            if not isinstance(diagnostic, dict) or diagnostic.get('code') not in _PQ_GAP_CODES:
                continue
            group = diagnostic.get('group') if isinstance(diagnostic.get('group'), dict) else {}
            if _states_other_value(group, expected):
                continue
            product = diagnostic.get('product') or group.get('product')
            products = [product] if product else []
            for key in ('actual_only', 'baseline_only'):
                named = diagnostic.get(key)
                if isinstance(named, list):
                    products.extend(name for name in named if isinstance(name, (str, int)) and not isinstance(name, bool))
            if pinned and products and pinned not in products:
                continue
            if pinned and not products:
                continue
            gaps.append({
                'run_id': run.get('id'),
                'code': diagnostic.get('code'),
                **({'product': product} if product is not None else {}),
                **({'products': products} if products else {}),
                **({'side': diagnostic['side']} if diagnostic.get('side') else {}),
                **({'message': diagnostic['message']} if diagnostic.get('message') else {}),
            })
    return gaps


def _price_quantity_candidate_fixups(item, latest, runs, checks, evidence, claimed):
    fixups = []
    for run in runs.values():
        if not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
            continue
        if not _run_inputs_match_requirement(run, latest):
            continue
        for index, row in enumerate(run.get('result', {}).get('rows', [])):
            group = evidence['groups'].get((run['id'], index))
            if not _requirement_scope_matches(run, row, item, latest):
                proof = _native_scope_conflict(run, row, item, latest)
                if proof is not None and _price_quantity_requirement_matches(item, run, row, group):
                    fixups.append({
                        'code': 'native_price_quantity_scope_conflict',
                        'requirement_item_id': item['id'],
                        'run_id': run['id'],
                        'row': index,
                        'conflicts': proof['conflicts'],
                        'participating_aliases': proof['participating_aliases'],
                        'corroborating_aliases': proof['corroborating_aliases'],
                        'reason': 'native_price_quantity_scope_conflict',
                    })
                continue
            if not _price_quantity_requirement_matches(item, run, row, group):
                continue
            for member in _price_quantity_required_members(group):
                if (run['id'], index, member['column']) in claimed:
                    continue
                claim = _claim_fixup(item, run, index, row, member['column'], evidence)
                if claim:
                    fixups.append(claim)
                    location = _result_set_location(
                        {'run_id': run['id'], 'row': index, 'column': member['column'], 'output_hash': run.get('output_hash')},
                        evidence, 'answered'
                    )
                    source = _source_fixup(item, location, checks, run)
                    if source:
                        fixups.append(source)
    return fixups


def _generic_candidate_fixups(item, latest, runs, checks, evidence, claimed):
    if _profit_bridge_group_required(item):
        return []
    fixups = []
    for run in runs.values():
        if not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
            continue
        if not _run_inputs_match_requirement(run, latest):
            continue
        for index, row in enumerate(run.get('result', {}).get('rows', [])):
            if not _requirement_scope_matches(run, row, item, latest) or not _requested_grain_matches(item, run, row):
                continue
            for column in row:
                if _account_amount_claim_requires_native_total(item, row, column):
                    continue
                if not _matches(item, row, column, run):
                    continue
                if (run['id'], index, column) in claimed:
                    continue
                claim = _claim_fixup(item, run, index, row, column, evidence)
                if claim:
                    fixups.append(claim)
                    location = {'run_id': run['id'], 'row': index, 'column': column, 'output_hash': run.get('output_hash')}
                    status, metadata = _cell_evidence_status(item, location, evidence, row=row)
                    source = _source_fixup(item, {**location, 'evidence': metadata, 'status': status}, checks, run)
                    if source:
                        fixups.append(source)
    return fixups


def _profit_bridge_candidate_fixups(analysis, item, latest, runs, checks, evidence, claimed):
    if not _profit_bridge_group_required(item):
        return []
    fixups = []
    for run in runs.values():
        if not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
            continue
        if not _run_inputs_match_requirement(run, latest):
            continue
        if _profit_bridge_native_group(analysis, item, run, evidence, _row_scope(latest['scope'])) is None:
            continue
        for location in _profit_bridge_candidate_locations(analysis, item, run, evidence, _row_scope(latest['scope'])):
            key = (location['run_id'], location['row'], location['column'])
            if key not in claimed:
                row = run['result']['rows'][location['row']]
                claim = _claim_fixup(item, run, location['row'], row, location['column'], evidence)
                if claim:
                    fixups.append(claim)
            source = _source_fixup(item, _result_set_location(location, evidence, 'answered'), checks, run)
            if source:
                fixups.append(source)
    return fixups


def _method_conflict_fixups(item, latest, runs, evidence):
    expected_method = _canonical_method_name(item.get('dimensions', {}).get('method'))
    if expected_method is None:
        return []
    fixups = []
    for run in runs.values():
        actual_method = _run_method(run)
        if actual_method in (None, expected_method):
            continue
        if not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
            continue
        if not _run_inputs_match_requirement(run, latest):
            continue
        for index, row in enumerate(run.get('result', {}).get('rows', [])):
            if not _requirement_scope_matches(run, row, item, latest):
                continue
            relaxed = {**item, 'dimensions': {k: v for k, v in item.get('dimensions', {}).items() if k != 'method'}}
            group = evidence['groups'].get((run['id'], index))
            if not (
                _price_quantity_requirement_matches(relaxed, run, row, group)
                or any(_matches(relaxed, row, column, run) for column in row)
            ):
                continue
            fixups.append({
                'code': 'method_conflict',
                'requirement_item_id': item['id'],
                'run_id': run['id'],
                'row': index,
                'expected_method': expected_method,
                'actual_method': actual_method,
                'reason': 'requirement_method_does_not_match_run',
            })
            break
    return fixups


def _requirement_fixups(analysis, item, latest, runs, checks, evidence, claimed, environment):
    return _dedupe_fixups([
        *_result_set_candidate_fixups(analysis, item, latest, runs, checks, evidence, claimed, environment),
        *_price_quantity_candidate_fixups(item, latest, runs, checks, evidence, claimed),
        *_generic_candidate_fixups(item, latest, runs, checks, evidence, claimed),
        *_profit_bridge_candidate_fixups(analysis, item, latest, runs, checks, evidence, claimed),
        *_method_conflict_fixups(item, latest, runs, evidence),
    ])


def _transaction_check_requirement(item, latest, runs, claimed, *, review_approved=False):
    """Recognize a completed computation check, without qualifying its amounts.

    Only the explicit, unpartitioned review requirement uses this path. The
    transaction warning still prevents financial completion below.
    """
    if (item.get('metric') != 'transaction_review' or item.get('dimensions')
            or any(item.get(key) for key in ('organizations', 'periods', 'scenarios'))):
        return None
    for run in runs.values():
        result = run.get('result') or {}
        if (run.get('engine') != 'finance' or result.get('rule_version') != 'transaction_recognition_v1'
                or result.get('qualification') != 'source_bound_transaction_check_requires_professional_review'
                or result.get('status') != 'pass' or result.get('diagnostics') or result.get('input_gaps')
                or not result.get('source_binding_status', {}).get('all_sources_verified')
                or not result.get('source_rows') or not result.get('rows')
                or not _bindings_match(latest.get('bindings', {}), run.get('bindings', {}))
                or not _run_inputs_match_requirement(run, latest)):
            continue
        # Preparation exposes each proposed actual as the referenceable fact;
        # expected/difference stay server check fields, not amount facts.
        cells = [(run['id'], index, 'actual') for index in range(len(result['rows']))]
        if not all(cell in claimed for cell in cells) or any(row.get('status') != 'pass' for row in result['rows']):
            continue
        return {**item, 'status': 'answered' if review_approved else 'pending',
                'check_qualification': 'reviewed_check' if review_approved else 'requires_professional_review',
                **({} if review_approved else {'awaiting_manager': ['transaction_review_required']}),
                'counts_as_amount_evidence': False, 'source_read_failure': None,
                'provenance_status': 'verified', 'locations': [
                    {'run_id': run_id, 'row': index, 'column': column, 'status': 'answered',
                     'output_hash': run.get('output_hash'), 'evidence': {'evidence_basis': 'transaction_check'}}
                    for run_id, index, column in cells]}
    return None


def check_requirements(analysis, spec, *, _requirements_record=None, _recipe_report=None, _allowed=None):
    latest = _requirements_record or latest_requirements(analysis)
    if not latest:
        return {'requirements_id': None, 'items': [], 'coverage': {'status': 'not_assessed'},
                'provenance': {'status': 'not_assessed'}, 'scope_changed': False,
                'original_requirements_completed': False}
    selected_id = spec.get('requirements_id') or latest['id']
    selected = latest if _requirements_record and latest.get('id') == selected_id else analysis._get('requirements', selected_id)
    # Public checks use current obligations; only internal appendix reconstruction
    # supplies an immutable historical record to recover its original text.
    succeeded = {r['id']: r for r in analysis._list('runs') if r.get('execution_status') == 'succeeded'}
    cited = {run_id for run_id in spec.get('run_ids') or [] if isinstance(run_id, str)}
    files = _bound_files(latest.get('bindings')).union(
        *(_bound_files(succeeded[run_id].get('bindings')) for run_id in cited if run_id in succeeded))
    runs = _with_engine_output_units(
        analysis, {run_id: run for run_id, run in succeeded.items()
                   if run_id in cited or _within_files(files, run.get('bindings'))})
    evidence = _prepared_evidence(analysis, runs)
    runs = _with_verified_aging_labels(analysis, runs, latest, _allowed)
    # Recipe results are computed by the server in this call (or handed over by an internal caller
    # that just computed them); spec['evidence_report'] is never read.
    evidence['recipes'] = _recipe_support(analysis, spec, latest, _recipe_report)
    claimed = set()
    for claim in spec.get('claims', []):
        if not isinstance(claim, dict) or claim.get('basis') != 'calculation':
            continue
        run = runs.get(claim.get('run_id'))
        index = claim.get('row')
        if not run or run['id'] not in spec.get('run_ids', []) or isinstance(index, bool) or not isinstance(index, int) or index < 0:
            continue
        rows = run.get('result', {}).get('rows', [])
        if index < len(rows) and claim.get('column') in rows[index] and _same_number(rows[index][claim['column']], claim.get('value')):
            claimed.add((run['id'], index, claim['column']))
    # Sorted so locations, messages and completion fingerprints do not depend on hash seeds.
    claimed_cells = sorted(claimed, key=lambda cell: (str(cell[0]), cell[1], str(cell[2])))
    claimed_by_row = {}
    for run_id, index, column in claimed_cells:
        claimed_by_row.setdefault((run_id, index), set()).add(column)
    fixup_runs = {run_id: runs[run_id] for run_id in spec.get('run_ids', []) if run_id in runs}
    checks = analysis._list('evidence_checks')
    source_failures = _source_read_failures(spec.get('source_read_failures', []))
    environment = _evidence_environment(analysis, latest, runs)
    from foundry.finance_professional import requirement_rule_identity
    current_identity = requirement_rule_identity(analysis, latest, allowed=_allowed)
    acceptances = _estimate_acceptances(analysis, latest)
    dropped_hierarchy = _dropped_hierarchy(analysis, latest, _allowed)
    from foundry.finance_transaction_reviews import decision_for_spec
    review = decision_for_spec(analysis, spec, _allowed) if any(
        item.get('metric') == 'transaction_review' for item in latest['items']) else {}
    items = []
    for item in latest['items']:
        transaction_item = _transaction_check_requirement(item, latest, fixup_runs, claimed, review_approved=review.get('approved', False))
        if transaction_item is not None and item['id'] not in source_failures:
            items.append(transaction_item)
            continue
        locations = []
        statuses = []
        processed_groups = set()
        result_set = _result_set_requirement_status(analysis, item, latest, runs, claimed, checks, evidence, environment)
        if result_set is not None:
            locations = result_set['locations']
            statuses = [result_set['status']]
        for run_id, index, column in claimed_cells:
            if result_set is not None:
                break
            run = runs[run_id]
            row = run['result']['rows'][index]
            if not _requested_grain_matches(item, run, row):
                continue
            if not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
                # Cited, about this item, but on other bindings: say so (ruling (a)), never "no cited row".
                if _matches(item, row, column, run):
                    locations.append(_bindings_mismatch_location(run, index, column))
                continue
            group = evidence['groups'].get((run_id, index))
            profit_bridge_locations = _profit_bridge_locations(analysis, item, run, claimed_by_row, evidence, _row_scope(latest['scope']))
            if profit_bridge_locations and ('profit_bridge', run_id) not in processed_groups:
                processed_groups.add(('profit_bridge', run_id))
                for location in profit_bridge_locations:
                    status, metadata = _cell_evidence_status(item, location, evidence)
                    locations.append(_with_comparison_filters(item, run, _row_scope(latest['scope']),
                                                              {**location, 'evidence': metadata, 'status': status}))
                continue
            if (
                _price_quantity_requirement_matches(item, run, row, group)
                and (run_id, index) not in processed_groups
                and set(_price_quantity_columns(group)).issubset(claimed_by_row.get((run_id, index), set()))
            ):
                if not _requirement_scope_matches(run, row, item, latest):
                    proof = _native_scope_conflict(run, row, item, latest)
                    if proof is not None:
                        processed_groups.add((run_id, index))
                        locations.append({
                            'run_id': run_id, 'row': index, 'column': column,
                            'output_hash': run.get('output_hash'),
                            'evidence': {
                                'evidence_basis': None,
                                'not_counted_reason': 'native_price_quantity_scope_conflict',
                                'conflicts': proof['conflicts'],
                                'participating_aliases': proof['participating_aliases'],
                                'corroborating_aliases': proof['corroborating_aliases'],
                            },
                            'status': 'pending',
                        })
                    continue
                processed_groups.add((run_id, index))
                for member in _price_quantity_required_members(group):
                    location = {'run_id': run_id, 'row': index, 'column': member['column'], 'output_hash': run.get('output_hash')}
                    status, metadata = _cell_evidence_status(item, location, evidence)
                    locations.append(_with_comparison_filters(item, run, _row_scope(latest['scope']),
                                                              {**location, 'evidence': metadata, 'status': status}))
                continue
            if _profit_bridge_group_required(item):
                continue
            account_total_candidate = _account_total_requirement_matches(analysis, item, run, row, column)
            generic_candidate = (not _account_amount_claim_requires_native_total(item, row, column)
                                 and _matches(item, row, column, run))
            scope_ok = (account_total_candidate or generic_candidate) and _requirement_scope_matches(run, row, item, latest)
            if scope_ok:
                location = {'run_id': run_id, 'row': index, 'column': column, 'output_hash': run.get('output_hash')}
                native_total = account_total_candidate and _native_account_item(item)
                status, metadata = _cell_evidence_status(item, location, evidence, native_total=native_total, row=row)
                if _receivables_population_filtered(item, latest, run, row):
                    status, metadata = 'pending', {**metadata, 'evidence_basis': None,
                                                   'not_counted_reason': 'receivables_population_filtered'}
                if native_total and not _account_total_filters_cover(analysis, item, run, _row_scope(latest['scope'])):
                    # Cited, about this account, but a total over part of it: reported, never counted.
                    status, metadata = 'pending', {**metadata, 'evidence_basis': None,
                                                   'not_counted_reason': 'metric_filters_differ'}
                locations.append(_with_comparison_filters(item, run, _row_scope(latest['scope']),
                                                          {**location, 'evidence': metadata, 'status': status}))
            elif (account_total_candidate or generic_candidate) and _out_of_scope_inputs(run, item, latest):
                # The run read inputs outside the requirement scope, which no row field repairs: report the
                # cited cell as not counted (ruling (a)), never as "no cited row".
                locations.append(_scope_mismatch_location(run, index, column))
        if result_set is None:
            # An estimate only counts where the item declared that grain an estimate (grain_basis).
            locations = [_with_declared_basis(item, location, runs) for location in locations]
            statuses = [location['status'] for location in locations]
        item_status = _item_status(statuses)
        grain_locations = _requested_grains(item) if result_set is None else None
        grain_states = {}
        if result_set is None:
            grains = grain_locations if grain_locations is not None else {(None, None, None): []}
            for location in locations:
                if location.get('evidence', {}).get('not_counted_reason') == 'receivables_population_filtered':
                    # Keep the rejected subset visible, but it is a different
                    # population from a separately evidenced complete amount.
                    continue
                run = runs[location['run_id']]
                row = run['result']['rows'][location['row']]
                key = _row_grain(item, run, row) if grain_locations is not None else (None, None, None)
                grains.get(key, []).append(location)
            grain_states = {grain: _grain_state(item, grain, members, runs) for grain, members in grains.items()}
            if grain_locations is not None:
                states = set(grain_states.values())
                item_status = ('answered' if states == {'answered'}
                               else 'estimated' if states <= {'answered', 'estimated'} else 'pending')
            elif grain_states[(None, None, None)] == 'uncounted' and item_status in COUNTED_STATUSES:
                # A cited value no counted cell states (see _grain_state): the item is as unanswered as that cell.
                item_status = _item_status([status for status in statuses if status not in COUNTED_STATUSES])
            elif grain_states[(None, None, None)] == 'estimated' and item_status == 'answered':
                # An estimate beside a different answered number (see _grain_state) is still an estimate.
                item_status = 'estimated'
        failed_source = item['id'] in source_failures
        provenance = [_location_provenance(location, checks) for location in locations]
        if _profit_bridge_group_required(item):
            source_complete = bool(provenance) and all(value == 'verified' for value in provenance)
        elif grain_locations is not None:
            source_complete = all(
                any(location['status'] == 'answered' and _location_provenance(location, checks) == 'verified'
                    for location in members)
                for members in grain_locations.values()
            )
        else:
            source_complete = any(value == 'verified' for value in provenance)
        estimate_inputs = item_status == 'estimated' and all(
            any(_location_provenance(location, checks) in {'verified', 'inputs_verified'}
                and location['status'] in {'answered', 'estimated'} for location in members)
            for members in (grain_locations or {(None, None, None): locations}).values()
        )
        provenance_status = 'not_requested'
        if item['requires_drilldown']:
            provenance_status = (
                'failed' if failed_source
                else 'verified' if item_status == 'answered' and source_complete
                else 'inputs_verified' if estimate_inputs
                else 'pending'
            )
        input_gaps = _price_quantity_input_gaps(item, fixup_runs, locations, latest)
        if input_gaps and item_status == 'answered':
            # A closed product does not complete a basket that still has a named input gap.
            item_status = 'pending'
        fixups = _requirement_fixups(analysis, item, latest, fixup_runs, checks, evidence, claimed, environment)
        if item_status == 'answered':
            fixups = [fixup for fixup in fixups if fixup.get('code') in SOURCE_FIXUP_CODES]
        if input_gaps:
            fixups = [*fixups, {
                'code': 'price_quantity_input_gap',
                'requirement_item_id': item['id'],
                'gaps': input_gaps[:12],
                'reason': 'price_quantity_input_gap',
            }]
        item_record = {**item, 'status': item_status, 'locations': locations,
                       'source_read_failure': source_failures.get(item['id']),
                       'provenance_status': provenance_status,
                       **({'price_quantity_input_gaps': input_gaps} if input_gaps else {})}
        paths = _evidence_paths(item, environment)
        if paths['accepted'] or paths['blocked']:
            item_record['evidence_paths'] = paths
        if result_set is not None and result_set.get('engine_runs') and item_status != 'answered':
            item_record['engine_runs'] = result_set['engine_runs']
        hierarchy = _hierarchy_dimensions(item)
        if hierarchy:
            item_record['hierarchy_dimensions'] = hierarchy
            fixups = [*fixups, _revise_dimension_fixup(item)]
        if dropped_hierarchy.get(item['id']):
            item_record['dropped_hierarchy'] = dropped_hierarchy[item['id']]
        if item_status != 'answered':
            item_record, fixups = _unanswered_details(
                item, item_record, fixups, latest, runs, claimed_cells, evidence, grain_states, paths, acceptances,
                result_set is not None,
            )
        if input_gaps:
            # The same sentence coverage and revalidation read, so a closed product is not the whole question.
            item_record['message'] = _unanswered_message(item_record)
        source_fixups = [fixup for location in locations
                         for fixup in [_source_fixup(item, location, checks, runs.get(location['run_id']),
                                                     required=result_set is not None)] if fixup]
        fixups = _dedupe_fixups([*fixups, *source_fixups])
        if fixups:
            item_record['fixups'] = fixups
        items.append(item_record)
    scope_changed = False if _requirements_record else selected['id'] != latest['id']
    complete = all(item['status'] == 'answered' for item in items) and not scope_changed
    accepted_estimates = (
        not complete and not scope_changed
        and all(item['status'] in {'answered', 'estimated'} for item in items)
        and all(grain.get('accepted') for item in items for grain in item.get('estimated_grains', []))
        and any(item['status'] == 'estimated' for item in items)
    )
    professional_problem = None
    if current_identity:
        from foundry.finance_professional import artifact_rules_match, valid_rule_identity
        captured = (latest.get('semantic_basis') or {}).get('professional_identity') or {}
        if current_identity['professional_status'] != 'supported':
            professional_problem = current_identity['professional_status']
        elif not valid_rule_identity(captured):
            professional_problem = 'professional_identity_invalid'
        elif captured.get('rule_fingerprint') != current_identity['rule_fingerprint']:
            professional_problem = 'professional_rules_changed'
        elif any(not artifact_rules_match(runs[run_id], current_identity) for run_id in cited if run_id in runs):
            professional_problem = 'run_professional_rules_differ'
    if professional_problem:
        complete = accepted_estimates = False
        for item in items:
            item['status'] = 'pending'
            item['professional_reason'] = professional_problem
            item['fixups'] = [{'code': professional_problem, 'requirement_item_id': item['id']}]
    from foundry.finance_explanations import transaction_review_issues
    transaction_issues = transaction_review_issues([runs[run_id] for run_id in sorted(cited) if run_id in runs],
                                                  analysis=analysis, spec=spec, allowed=_allowed)
    if transaction_issues:
        complete = accepted_estimates = False
    trace_complete = all(item['provenance_status'] in {'verified', 'not_requested'} for item in items)
    trace_with_estimates = accepted_estimates and all(
        item['provenance_status'] in {'verified', 'not_requested', 'inputs_verified'} for item in items)
    return {'requirements_id': latest['id'], 'draft_requirements_id': selected['id'],
            'items': items, 'scope_changed': scope_changed,
            **({'transaction_review_issues': transaction_issues} if transaction_issues else {}),
            **({'professional_identity': current_identity, 'professional_reason': professional_problem} if current_identity else {}),
            'coverage': {'status': 'pass' if complete else 'pass_with_accepted_estimates' if accepted_estimates
                         else 'needs_attention'},
            'provenance': {'status': 'pass' if trace_complete else 'pass_with_accepted_estimates' if trace_with_estimates
                           else 'needs_attention'},
            # Accepted estimates never complete the original requirements; nor does a version that removed an
            # item or dropped a level the user asked for (_dropped_hierarchy). A session reads the items removed from
            # the versions it may read (_removed_in_view), as it reads the levels dropped.
            'original_requirements_completed': (complete and not _removed_in_view(analysis, latest, _allowed)
                                                and not dropped_hierarchy)}


def _bindings_mismatch_location(run, index, column):
    """A cited cell about the item on a run whose bindings differ from the requirement's: never counted
    (the run is not proven to have read the requirement's snapshots under their names), always reported."""
    return {'run_id': run['id'], 'row': index, 'column': column, 'output_hash': run.get('output_hash'),
            'evidence': {'evidence_basis': None, 'not_counted_reason': 'run_bindings_differ'}, 'status': 'pending'}


def _out_of_scope_inputs(run, item, latest):
    """Aliases of a finance run's bound inputs whose own scope states another value than the requirement.

    Only alias-keyed scopes of runs that combine their inputs (scenario results, run_metric) are read: a
    row stating another period is another grain, not a run to redo, and a comparison run's unnamed sides
    are ambiguous rather than out of scope, so neither is reported here.
    """
    scopes = _finance_scopes(run) if isinstance(run.get('finance_scope'), dict) else {}
    if _comparison_run(run) or any(isinstance(scopes.get(side), dict) for side in ('actual', 'source')):
        return []
    expected = _comparison_scopes(_item_scope(item, latest.get('scope') or {}))['actual']
    return [alias for alias, bound in scopes.items() if isinstance(bound, dict) and any(
        bound.get(key) not in (None, '') and bound[key] != value for key, value in expected.items())]


def _scope_mismatch_location(run, index, column):
    """A cited cell about the item on a finance run whose finance_scope (every bound input's scope) is not
    the requirement scope: never counted, always reported, and repaired only by a run on in-scope inputs."""
    return {'run_id': run['id'], 'row': index, 'column': column, 'output_hash': run.get('output_hash'),
            'evidence': {'evidence_basis': None, 'not_counted_reason': 'run_scope_differs'}, 'status': 'pending'}


def _with_declared_basis(item, location, runs):
    if location['status'] != 'estimated':
        return location
    run = runs[location['run_id']]
    grain = _row_grain(item, run, run['result']['rows'][location['row']])
    declared = _declared_basis(item, grain)
    if declared and declared['basis'] == 'estimate' and declared.get('factor_reproducible', True):
        return location
    # A grain declared non-reproducible waits for the manager's basis; a reproducible factor cited anyway
    # is another coefficient standing in for it (decision 3), not a source grain cited with an estimate.
    reason = ('estimate_factor_declared_not_reproducible'
              if declared and declared['basis'] == 'estimate' else 'estimate_cited_for_source_grain')
    # PRD R04: where the source has the number, an estimate does not answer it.
    return {**location, 'status': 'pending', 'evidence': {**location['evidence'], 'not_counted_reason': reason}}


def _grain_state(item, grain, members, runs):
    if any(location['status'] in COUNTED_STATUSES for location in members) and _unbacked_cells(members, runs):
        # Every value the draft cites for a grain must count: a counted cell does not vouch for another number
        # cited for the same grain (a script-only 52000 beside a recipe-backed 41469.6250).
        return 'uncounted'
    if any(location['status'] == 'answered' for location in members):
        # An estimate that states a number no answered cell of the grain states is a second number the draft
        # delivers for the grain: the grain is estimated until the manager accepts it, never answered.
        return 'estimated' if _unanswered_estimates(members, runs) else 'answered'
    if any(location['status'] == 'estimated' for location in members):
        return 'estimated'
    declared = _declared_basis(item, grain)
    if declared and declared['basis'] == 'unavailable':
        return 'unavailable_declared'
    if declared and declared['basis'] == 'estimate' and not declared.get('factor_reproducible', True):
        return 'estimate_factor_not_reproducible'
    return 'uncounted' if members else 'missing'


def _unbacked_cells(members, runs):
    """Cited cells of one grain that did not count and state a number no counted cell of the grain states.

    A cell restating a counted number (an explain_variance row's amount_change beside its closed
    contribution) adds nothing to prove; any other uncounted value is a number the draft delivers unproven.
    With no counted cell, every uncounted cell is unbacked.
    """
    counted = [_cited_value(location, runs) for location in members if location['status'] in COUNTED_STATUSES]
    return [location for location in members if location['status'] not in COUNTED_STATUSES
            and not any(_same_number(_cited_value(location, runs), value) for value in counted)]


def _unanswered_estimates(members, runs):
    """Estimated cells of one grain whose number no answered cell of the grain states."""
    answered = [_cited_value(location, runs) for location in members if location['status'] == 'answered']
    return [location for location in members if location['status'] == 'estimated'
            and not any(_same_number(_cited_value(location, runs), value) for value in answered)]


def _cited_value(location, runs):
    rows = ((runs.get(location['run_id']) or {}).get('result') or {}).get('rows') or []
    row = rows[location['row']] if isinstance(location.get('row'), int) and location['row'] < len(rows) else {}
    return row.get(location['column']) if isinstance(row, dict) else None


MANAGER_GRAIN_STATES = {
    'estimated': 'estimate_requires_acceptance',
    'unavailable_declared': 'unavailable_declared',
    'estimate_factor_not_reproducible': 'estimate_factor_not_reproducible',
}


def _grain_record(item, grain):
    return {key: value for (key, field), value in zip(GRAIN_LISTS, grain) if item.get(field)}


def _unanswered_details(item, record, fixups, latest, runs, claimed_cells, evidence, grain_states, paths,
                        acceptances, result_set):
    """Why an unanswered item is unanswered, split by grain, and what can still answer it."""
    missing = [_grain_record(item, grain) for grain, state in grain_states.items() if state == 'missing']
    uncounted, unbacked = [], set()
    for grain, state in grain_states.items():
        if state != 'uncounted':
            continue
        members = [location for location in record['locations'] if _location_grain(item, location, runs) == grain]
        counted = sum(location['status'] in COUNTED_STATUSES for location in members)
        members = _unbacked_cells(members, runs)
        unbacked.update((location['run_id'], location['row'], location['column']) for location in members)
        reasons = [location['evidence'].get('not_counted_reason') for location in members]
        uncounted.append({**_grain_record(item, grain),
                          'statuses': list(dict.fromkeys(location['status'] for location in members)),
                          'reasons': list(dict.fromkeys(reason for reason in reasons if reason)),
                          # Other cited values of this grain did count: the uncounted one is an extra value
                          # the draft states, to back or to drop, not a grain the source lacks.
                          **({'counted_cells': counted} if counted else {})})
    estimated = []
    for grain, state in grain_states.items():
        if state != 'estimated':
            continue
        cited = [location for location in record['locations'] if _location_grain(item, location, runs) == grain]
        members = [location for location in cited if location['status'] == 'estimated']
        answered = sum(location['status'] == 'answered' for location in cited)
        estimated.append({**_grain_record(item, grain),
                          'accepted': all(_estimate_accepted(acceptances, item, grain, location) for location in members),
                          'locations': [{key: location[key] for key in ('run_id', 'row', 'column')} for location in members],
                          # The draft also cites a different, answered number for this grain.
                          **({'answered_cells': answered} if answered else {})})
    declared = [{**_grain_record(item, grain), 'state': state,
                 'reason': (_declared_basis(item, grain) or {}).get('reason')}
                for grain, state in grain_states.items()
                if state in {'unavailable_declared', 'estimate_factor_not_reproducible'}]
    if missing:
        record['missing_grains'] = missing
    if uncounted:
        record['uncounted_grains'] = uncounted
    if estimated:
        record['estimated_grains'] = estimated
    if declared:
        record['declared_grains'] = declared
    route = _method_guidance(item)
    if route:
        record['required_evidence'] = route
    if missing or uncounted:
        required_fields = _required_row_fields(item, latest)
        field_gaps = _cited_row_field_gaps(item, latest, runs, claimed_cells, required_fields)
        if field_gaps:
            record['row_field_gaps'] = field_gaps
        if (missing and not _has_finance_scope_runs(runs, claimed_cells)
                and _scope_identity_keys(_item_scope(item, latest.get('scope') or {})) and not _requirement_sources(latest)):
            record['ledger_identity'] = 'unproven_without_bound_snapshots'
        if missing and _requested_grains(item) is not None:
            fixups = [*fixups, {**_missing_rows_fixup(item, missing, required_fields, field_gaps, paths, route),
                                **_grain_basis_guidance(item, missing, paths)}]
        if uncounted:
            uncounted_keys = {grain for grain, state in grain_states.items() if state == 'uncounted'}
            fixups = [*fixups, {**_uncounted_rows_fixup(item, record['locations'], uncounted, paths, route, runs,
                                                        uncounted_keys, unbacked),
                                **_grain_basis_guidance(item, uncounted, paths)}]
    rebind = list(dict.fromkeys(location['run_id'] for location in record['locations']
                                if location['evidence'].get('not_counted_reason') == 'run_bindings_differ'))
    if rebind:
        record['required_bindings'] = dict(latest.get('bindings') or {})
        fixups = [*fixups, {
            'code': 'rebind_run',
            'requirement_item_id': item['id'],
            # Bind every requirement snapshot under the requirement's own alias (one binding: any alias).
            'required_bindings': dict(latest.get('bindings') or {}),
            'runs': [{'run_id': run_id, 'bindings': dict(runs[run_id].get('bindings') or {})} for run_id in rebind[:12]],
            'reason': 'run_bindings_differ',
        }]
    rescope = list(dict.fromkeys(location['run_id'] for location in record['locations']
                                 if location['evidence'].get('not_counted_reason') == 'run_scope_differs'))
    if rescope:
        record['required_scope'] = _item_scope(item, latest.get('scope') or {})
        # An input in another unit is converted (policies.<alias>.target_unit), never relabelled in its scope.
        unit = _comparison_scopes(record['required_scope'])['actual'].get('unit')
        conversions = [conversion for run_id in rescope[:12]
                       if any(isinstance(scope, dict) and scope.get('unit') not in (None, '', unit)
                              for scope in _finance_scopes(runs[run_id]).values())
                       for conversion in [_unit_conversion(runs[run_id], unit)] if conversion] if unit else []
        if conversions:
            record['unit_conversion'] = {
                'target_unit': unit,
                'target_unit_aliases': sorted({alias for conversion in conversions
                                               for alias in conversion.get('target_unit_aliases', [])})}
        fixups = [*fixups, {
            'code': 'rescope_run',
            'requirement_item_id': item['id'],
            # Rerun on a finance context whose every bound alias's scope is this scope.
            'required_scope': record['required_scope'],
            **record.get('unit_conversion', {}),
            'runs': [{'run_id': run_id, 'finance_scope': runs[run_id].get('finance_scope') or {}}
                     for run_id in rescope[:12]],
            'reason': 'run_scope_differs',
        }]
    if result_set and paths['blocked'] and not paths['accepted']:
        fixups = [*fixups, _blocked_path_fixup(item, paths)]
    if record.get('engine_runs') and any(path['path'] == 'run_metric_result_set' for path in paths['accepted']):
        fixups = [*fixups, {
            'code': 'engine_run_does_not_cover_requirement',
            'requirement_item_id': item['id'],
            # Rerunning unchanged repeats these rows: state the missing fields in the finance context's scopes
            # (when the whole table shares them), map the accounts, or leave rebinding to the manager.
            'runs': record['engine_runs'],
            'reason': record['engine_runs'][-1]['reason'],
        }]
    cited_for_source = [grain for grain in uncounted if 'estimate_cited_for_source_grain' in grain['reasons']]
    if cited_for_source:
        fixups = [*fixups, {
            'code': 'estimate_cited_for_source_grain',
            'requirement_item_id': item['id'],
            'grains': cited_for_source[:12],
            'reason': 'estimate_cited_for_source_grain',
        }]
    for entry in declared:
        fixups = [*fixups, {
            'code': 'estimate_factor_not_reproducible' if entry['state'] == 'estimate_factor_not_reproducible'
            else 'confirm_unavailable',
            'requirement_item_id': item['id'],
            'grain': {key: value for key, value in entry.items() if key in GRAIN_KEYS},
            'declared_reason': entry.get('reason'),
            'needs_manager': True,
            'reason': entry['state'],
        }]
    # A hierarchy dimension on an old record is the assistant's to revise first (revise_requirement_dimension);
    # until then the item cannot be answered whatever the manager confirms, so it is not handed over.
    reasons = [] if _hierarchy_dimensions(item) else _manager_reasons(grain_states, paths, result_set, record['status'])
    if reasons:
        record['awaiting_manager'] = reasons
    return record, fixups


def _location_grain(item, location, runs):
    run = runs.get(location['run_id']) or {}
    rows = (run.get('result') or {}).get('rows') or []
    if not item.get('periods') and not item.get('organizations') and not item.get('scenarios'):
        return (None, None, None)
    return _row_grain(item, run, rows[location['row']]) if location['row'] < len(rows) else None


def _has_finance_scope_runs(runs, claimed_cells):
    return any(_has_finance_scope(runs[run_id]) for run_id, _, _ in claimed_cells if run_id in runs)


def _manager_reasons(grain_states, paths, result_set, status):
    """Reasons only the manager can clear; set only when nothing else is left for the assistant."""
    if status == 'answered':
        return []
    manager_blocked = not paths['accepted'] and bool(paths['blocked']) and all(
        set(path['blockers']) & MANAGER_BLOCKERS for path in paths['blocked'])
    blocker_reasons = sorted({blocker for path in paths['blocked'] for blocker in path['blockers']
                              if blocker in MANAGER_BLOCKERS}) if manager_blocked else []
    if result_set:
        return blocker_reasons
    unresolved = [state for state in grain_states.values() if state != 'answered']
    if not unresolved:
        return []
    if all(state in MANAGER_GRAIN_STATES for state in unresolved):
        return sorted({MANAGER_GRAIN_STATES[state] for state in unresolved})
    if manager_blocked:
        return sorted({*blocker_reasons, *(MANAGER_GRAIN_STATES[state] for state in unresolved if state in MANAGER_GRAIN_STATES)})
    return []


def _estimate_acceptances(analysis, latest):
    """Manager acceptances of specific estimate recipes (written by the phase-2 manager command only)."""
    try:
        records = analysis._list('estimate_acceptances')
    except FoundryError:
        return []
    return [record for record in records
            if record.get('requirements_id') == latest.get('id') and record.get('accepted_by') == 'manager']


def _estimate_accepted(acceptances, item, grain, location):
    evidence = location.get('evidence') or {}
    expected = {
        'requirement_item_id': item['id'],
        'grain': {key: value for key, value in zip(GRAIN_KEYS, grain) if value is not None},
        'recipe_hash': evidence.get('recipe_hash'),
        'factor_recipe_hash': (evidence.get('factor') or {}).get('recipe_hash'),
    }
    return bool(expected['recipe_hash']) and any(
        all(record.get(key) == value for key, value in expected.items()) for record in acceptances)


def _evidence_environment(analysis, latest, runs=None):
    """What the requirement's bound data allows right now: archived workbooks for recipes, and whether the
    finance engine can run on it (at least one bound snapshot gives the engine rows, a saved finance context
    or finance runs on exactly these bindings, and structures the manager has confirmed)."""
    bindings = latest.get('bindings') or {}
    dataset_ids = [value for value in bindings.values() if isinstance(value, str)]
    if runs is None:
        try:
            runs = {run['id']: run for run in analysis._list('runs') if run.get('execution_status') == 'succeeded'}
        except FoundryError:
            runs = {}
    # Only a run on the requirement's own bindings is ever counted (_bindings_match), so only such a run
    # or context makes an engine path available.
    engine_runs = any(run.get('engine') == 'finance' and _bindings_match(bindings, run.get('bindings') or {})
                      for run in runs.values())
    store, contexts, visible_contexts = None, [], []
    try:
        from foundry.finance_service import FinanceStore

        store = FinanceStore(analysis.task)
        available_contexts = store._list('contexts')
        visible_contexts = [context for context in available_contexts
                            if _within_files(set(dataset_ids), context.get('bindings'))]
        contexts = [context for context in available_contexts
                    if _bindings_match(bindings, context.get('bindings') or {})]
    except (FoundryError, OSError, ValueError, KeyError, TypeError):
        store = None
    workbooks, tables, rowless, readable, source_readable, accounts, amount_columns = [], [], [], [], [], set(), {}
    for alias, dataset_id in bindings.items():
        if not isinstance(dataset_id, str):
            continue
        try:
            dataset = analysis.read_dataset(dataset_id)
        except (FoundryError, OSError, ValueError, KeyError, TypeError):
            continue
        # evaluate_evidence_recipes reads the archived XLSX bytes whatever the snapshot was filed as
        # (a one-sheet workbook is filed as a table by default).
        if str(dataset.get('source_file') or '').lower().endswith('.xlsx'):
            workbooks.append(dataset_id)
        if isinstance(dataset.get('rows'), list) and dataset['rows']:
            tables.append(dataset_id)
        # What the finance normaliser reads, not the raw row count: a workbook file, an empty table and a
        # table with no amount column (a confirmed regional sheet) all give the engine no rows, so a context
        # on them saves cleanly and every run on them is empty.
        readers = _engine_readers(contexts, alias, dataset_id)
        if _engine_reads_source_rows(dataset, readers):
            source_readable.append(dataset_id)
        if _engine_reads_rows(dataset, readers):
            readable.append(dataset_id)
        else:
            rowless.append(dataset_id)
            # A detail table whose amounts sit under a column name the default reading does not know: a finance
            # context's field_map opens it, which is the assistant's to save, not the manager's to rebind.
            columns = _mappable_amount_columns(dataset)
            if columns:
                amount_columns[alias] = columns
        # Management accounts the finance engine can total on its own (run_metric account_total).
        accounts.update(_source_ledger_accounts(dataset, dataset_id, contexts, store))
    if not bindings:
        # Older requirements can identify scope before binding a source. A real
        # native run then supplies that source, but its output labels alone do
        # not establish an account: re-read its hash-matched input snapshots.
        for run in runs.values():
            if not _run_finance_metric(analysis, run):
                continue
            for alias, dataset_id in (run.get('bindings') or {}).items():
                try:
                    dataset = analysis.read_dataset(dataset_id)
                except (FoundryError, OSError, ValueError, KeyError, TypeError):
                    continue
                if not _run_alias_reads(run, alias, {**dataset, 'dataset_id': dataset_id}):
                    continue
                run_contexts = [context for context in contexts if context.get('id') == run.get('finance_context_id')]
                accounts.update(_source_ledger_accounts(dataset, dataset_id, run_contexts, store))
    finance_context, pending = None, []
    try:
        from foundry.structure_records import PENDING_CONFIRMATION

        if store is None:
            raise FoundryError('finance store unavailable')
        # A remembered context id is not proof that its current bindings cover
        # the obligation. Contexts above have been read and compared in full.
        finance_context = engine_runs or bool(contexts)
        pending = [dataset_id for dataset_id in dataset_ids
                   if store.dataset_structure_state(dataset_id) == PENDING_CONFIRMATION]
    except (FoundryError, OSError, ValueError, KeyError, TypeError):
        finance_context = True if engine_runs else None
    return {'workbook_sources': workbooks, 'finance_context': finance_context, 'structure_pending': pending,
            'context_binding_diagnostic': _context_binding_diagnostic(bindings, visible_contexts),
            'rowless_bindings': rowless, 'engine_bindings': readable, 'accounts': sorted(accounts),
            'price_quantity_bindings': source_readable,
            'amount_columns': amount_columns,
            # structured_aggregate reads exactly one snapshot, so it can meet only a single-binding requirement.
            'aggregate_sources': tables if len(dataset_ids) == 1 else []}



def _context_binding_diagnostic(bindings, contexts):
    """Diagnose incomplete groups without exposing contexts on other snapshots.

    Callers pass only contexts whose bound snapshots are within the requirement.
    This is an actionable explanation, never a substitute for _bindings_match.
    """
    candidates = []
    for context in contexts:
        held = context.get('bindings') or {}
        if _bindings_match(bindings, held):
            continue
        candidates.append({
            'context_id': context['id'], 'bindings': held,
            'missing_aliases': sorted(alias for alias in bindings if alias not in held),
            'different_snapshots': {alias: {'required': dataset_id, 'available': held[alias]}
                                    for alias, dataset_id in bindings.items()
                                    if alias in held and held[alias] != dataset_id},
        })
    candidates.sort(key=lambda row: (len(row['missing_aliases']) + len(row['different_snapshots']), row['context_id']))
    return {'required_bindings': bindings, 'available_contexts': candidates[:5]}


def _engine_readers(contexts, alias, dataset_id):
    """The (scope, policy) pairs the finance engine could read this snapshot with: the default reading and
    that of every finance context on the requirement's bindings that binds it."""
    readers = [({}, {})]
    for context in contexts:
        for name, bound in (context.get('bindings') or {}).items():
            if bound == dataset_id and (name == alias or len(context.get('bindings') or {}) == 1):
                scope = (context.get('scopes') or {}).get(name)
                policy = (context.get('policies') or {}).get(name)
                readers.append((scope if isinstance(scope, dict) else {}, policy if isinstance(policy, dict) else {}))
    return readers


def _source_ledger_accounts(dataset, dataset_id, contexts, store):
    """Read account identities with the engine's field/mapping rules, not output labels.

    This opens a route only. The native result set must still meet its amount,
    source, scope and approval checks before it can answer the requirement.
    """
    from foundry.finance_model import _compile_account_map, _field_map, _management_account, _read, _text

    readers = [(None, {})]
    for context in contexts:
        try:
            account_map = (store._read('account_maps', context['account_map_id'])
                           if store and context.get('account_map_id') else None)
        except (FoundryError, OSError, ValueError, KeyError, TypeError):
            continue
        for alias, bound in (context.get('bindings') or {}).items():
            if bound == dataset_id:
                policy = (context.get('policies') or {}).get(alias)
                readers.append((account_map, policy if isinstance(policy, dict) else {}))
    accounts = set()
    for account_map, policy in readers:
        mapping, _version = _compile_account_map(account_map, policy, [])
        fields = _field_map(policy)
        for index, row in enumerate(dataset.get('rows') or [], 1):
            if not isinstance(row, dict):
                continue
            account = _management_account(_text(_read(row, fields, 'account_code')),
                                          _text(_read(row, fields, 'management_account')), mapping, [], index)
            if account and account != UNMAPPED_ACCOUNT:
                accounts.add(account)
    return accounts


ENGINE_READ_CHUNK = 500


def _engine_reads_rows(dataset, readers):
    """Whether normalize_finance_dataset (what run_metric and explain_variance read) yields any row."""
    from foundry.finance_model import _field_map, normalize_finance_dataset

    rows = dataset.get('rows')
    if not isinstance(rows, list) or not rows:
        return False
    for scope, policy in readers:
        # A table with no amount (or wide revenue/cost/expense) value anywhere is rowless without normalising it.
        keys = {*_field_map(policy).get('amount', ()), 'revenue', 'cost', 'expense'}
        if not any(isinstance(row, dict) and any(row.get(key) not in (None, '') for key in keys) for row in rows):
            continue
        # Rows are normalised independently, so the first chunk with a row answers without reading the rest.
        for start in range(0, len(rows), ENGINE_READ_CHUNK):
            try:
                result = normalize_finance_dataset({**dataset, 'rows': rows[start:start + ENGINE_READ_CHUNK]},
                                                   scope, None, policy)
            except (FoundryError, ArithmeticError, ValueError, KeyError, TypeError):
                break
            if result.get('rows'):
                return True
    return False


def _engine_reads_source_rows(dataset, readers):
    """The price-quantity engine reads scoped source rows, without amount normalisation.

    This only opens its execution path: missing drivers, invalid values and bridge closure still need
    the independent support check and the actual calculation, just as they do for amount-bearing data.
    """
    from foundry.finance_model import scoped_source_rows

    rows = dataset.get('rows')
    if not isinstance(rows, list) or not rows:
        return False
    for scope, policy in readers:
        for start in range(0, len(rows), ENGINE_READ_CHUNK):
            try:
                if scoped_source_rows({**dataset, 'rows': rows[start:start + ENGINE_READ_CHUNK]}, scope, policy):
                    return True
            except (FoundryError, ArithmeticError, ValueError, KeyError, TypeError):
                break
    return False


MAPPABLE_AMOUNT_COLUMNS = 8


def _mappable_amount_columns(dataset):
    """Columns a finance context's policies.field_map could name as `amount` so the engine reads rows.

    Only a detail table that already carries an account column the default reading knows (management_account,
    account_code, account_name) qualifies: its amounts merely sit under another name (本期发生额, 本月数,
    value). A region × budget sheet has no account column; mapping one of its columns would give the engine
    unmapped rows with no grain, so it stays bindings_without_engine_rows for the manager.
    """
    from foundry.finance_model import DEFAULT_FIELD_MAP

    rows = [row for row in dataset.get('rows') or [] if isinstance(row, dict)]
    account_names = {name for key in ('management_account', 'account_code', 'account_name')
                     for name in DEFAULT_FIELD_MAP[key]}
    if not any(row.get(name) not in (None, '') for row in rows for name in account_names):
        return []
    known = {name for names in DEFAULT_FIELD_MAP.values() for name in names}
    candidates = [column for column in dict.fromkeys(key for row in rows for key in row)
                  if column not in known and any(_numeric_cell(row.get(column)) for row in rows)]
    return [column for column in candidates[:MAPPABLE_AMOUNT_COLUMNS]
            if _engine_reads_rows(dataset, [({}, {'field_map': {'amount': column}})])]


def _numeric_cell(value):
    if isinstance(value, bool) or value in (None, ''):
        return False
    try:
        return Decimal(str(value).replace(',', '')).is_finite()
    except (InvalidOperation, ValueError):
        return False


def _engine_blockers(environment, *, price_quantity=False, source_rows=False):
    blockers = []
    if environment.get('structure_pending'):
        blockers.append('structure_pending_confirmation')
    use_source = price_quantity or source_rows
    readable = environment.get('price_quantity_bindings') if use_source else environment.get('engine_bindings')
    if environment.get('rowless_bindings') and not readable:
        # No bound snapshot gives the engine a row. One rowless binding beside a table the engine reads (a GL
        # table plus a budget workbook kept for recipes) blocks nothing, since a run on all the bindings reads
        # that table. A detail table whose amount column only needs a field_map is the assistant's to open
        # with finance_context_save; otherwise a finance context on these bindings would not help.
        blockers.append('amount_column_unmapped' if not use_source and environment.get('amount_columns') else 'bindings_without_engine_rows')
    elif environment.get('finance_context') is False:
        blockers.append('no_finance_context')
    return blockers


def _evidence_paths(item, environment):
    """Evidence paths that can answer this item in the current code, and the ones blocked right now.

    Only paths the matcher can actually count are named: run_metric management_pnl rows never close
    for revenue/profit/cost/expense, and profit-bridge rows carry no scenario, so neither is offered
    where it cannot answer.
    """
    accepted, blocked = [], []
    def engine(path):
        engine_blockers = _engine_blockers(
            environment,
            price_quantity=path['path'] == 'price_quantity_bridge',
            source_rows=path.get('scenario_kind') == 'contract_to_cash',
        )
        if engine_blockers:
            blocked.append({**path, 'blockers': list(engine_blockers),
                            # The columns a field_map could map to amount, per binding alias.
                            **({'amount_columns': environment['amount_columns']}
                               if 'amount_column_unmapped' in engine_blockers else {}),
                            **({'context_binding_diagnostic': environment['context_binding_diagnostic']}
                               if 'no_finance_context' in engine_blockers else {})})
        else:
            accepted.append(path)

    kind = _result_set_kind(item, environment)
    route = _method_guidance(item)
    if kind:
        engine({'path': 'run_metric_result_set', 'tool': 'run_metric', 'metric_kind': kind})
    elif route.get('cite_row_metrics'):
        engine({'path': 'profit_bridge', 'tool': 'explain_variance', 'method': route['required_method']})
    elif route.get('cite_columns'):
        engine({'path': 'price_quantity_bridge', 'tool': 'explain_variance', 'method': route['required_method']})
    elif route.get('required_method') is not None:
        accepted.append({'path': 'method_run', 'method': route['required_method']})
    else:
        if _ledger_account_item(item, environment):
            # The engine's own total of this one account answers it (see _account_total_requirement_matches).
            engine({'path': 'run_metric_account_total', 'tool': 'run_metric', 'metric_kind': 'account_total',
                    'account': item['metric']})
        if _closed_metric_key(item) is not None:
            native = ENGINE_OUTPUT_AMOUNTS.get(_canonical_metric_name(item.get('metric')))
            if native:
                # An amount the finance engine states itself (not one of the four P&L lines).
                engine({'path': 'engine_output', **native})
            if _canonical_metric_name(item.get('metric')) == 'price_quantity':
                # The price-quantity bridge closes only on the finance engine (_price_quantity_requirement_matches).
                engine({'path': 'price_quantity_bridge', 'tool': 'explain_variance',
                        'methods': sorted(PRICE_QUANTITY_METHODS)})
            if _closed_metric_key(item) not in CLOSURE_OR_RECIPE_AMOUNTS and environment.get('aggregate_sources'):
                # A server-side aggregate of the bound snapshot answers amounts outside the four P&L lines
                # and the price-quantity bridge.
                accepted.append({'path': 'aggregate_output', 'tool': 'analysis-save', 'engine': 'structured_aggregate',
                                 'measure': item['metric']})
            recipe = {'path': 'evidence_recipe', 'tool': 'save_explanation_draft.evidence_recipes',
                      'recipe_kinds': ['direct', 'sum', 'diff'], 'scale': 'one_or_unit_power'}
            if environment.get('workbook_sources'):
                accepted.append(recipe)
            else:
                blocked.append({**recipe, 'blockers': ['no_workbook_source']})
            # explain_variance rows name the canonical lines (revenue/cost/expense/profit) and carry no
            # scenario, so closure is offered only where _metric_matches can meet those rows.
            if not item.get('scenarios') and _canonical_metric_name(item.get('metric')) in CLOSED_EVIDENCE_METRICS:
                engine({'path': 'engine_closure', 'tool': 'explain_variance'})
        else:
            accepted.append({'path': 'cited_result_row'})
    paths = {'accepted': accepted, 'blocked': blocked}
    if not kind and not route and any(entry.get('basis') == 'estimate' and entry.get('factor_reproducible', True)
                                      for entry in item.get('grain_basis') or []):
        # Grains declared estimates reach `estimated` (never answered) by a factor recipe on the archive.
        estimate = {'path': 'estimate_recipe', 'tool': 'save_explanation_draft.evidence_recipes',
                    'recipe_kinds': ['direct', 'sum'], 'scale': 'one_or_unit_power',
                    'factor_recipe_kind': 'ratio', 'reaches': 'estimated'}
        paths['estimate'] = estimate if environment.get('workbook_sources') else {**estimate, 'blockers': ['no_workbook_source']}
    return paths


def _ledger_account_item(item, environment):
    metric = item.get('metric')
    return (
        isinstance(metric, str)
        and _native_account_item(item)
        and _canonical_metric_name(metric) not in RESULT_SET_METRICS
        and metric in (environment.get('accounts') or ())
    )


def _revise_dimension_fixup(item):
    keys = _hierarchy_dimensions(item)
    suggested = {key: value for key, value in _without_hierarchy(item).items()
                 if key in {'id', 'metric', 'label', 'dimensions', 'periods', 'organizations', 'scenarios',
                            'requires_drilldown', 'grain_basis'}}
    return {
        'code': 'revise_requirement_dimension',
        'requirement_item_id': item['id'],
        'keys': sorted(keys),
        'suggested_item': suggested,
        # A draft revision keeps its parent's requirements version unless it names the new one.
        'after_save': '用 parent_id 重新保存要求后，修订文稿时同时传 parent_id 和 requirements_id（新版本 id）',
        'reason': 'hierarchy_dimension_not_row_filter',
    }


def _required_row_fields(item, latest):
    """Fixed fields a cited row must carry besides metric/grain/value: non-intent dimensions and, when the
    run has no finance_scope, the requirement scope (see _requirement_scope_matches' row fallback).

    Grain keys are dropped only when the item lists them (the row states them as its grain); the book
    identity (ledger) is proven by the bound snapshot hashes and is never copied onto rows.
    """
    fields = {}
    dimensions = item.get('dimensions') if isinstance(item.get('dimensions'), dict) else {}
    hierarchy = _hierarchy_dimensions(item)
    for key, value in dimensions.items():
        if key not in {'method', *INTENT_DIMENSION_KEYS} and key not in hierarchy:
            fields[key] = value
    listed = {key for key, field in GRAIN_LISTS if item.get(field)}
    scope = _item_scope(item, latest.get('scope') or {})
    for key, value in (_comparison_scopes(scope)['actual'] if scope else {}).items():
        if key in listed or key in LEDGER_IDENTITY_KEYS:
            continue
        fields.setdefault(key, value)
    return fields


def _cited_row_field_gaps(item, latest, runs, claimed_cells, required_fields):
    """Fields that already-cited rows about this metric and grain miss or state differently.

    Uses the real metric matcher (a ratio metric_key pin included) and reports gaps in required_fields
    order, so the message and completion fingerprint are reproducible.
    """
    missing = set()
    for run_id, index, column in claimed_cells:
        run = runs.get(run_id)
        if not run or not _bindings_match(latest.get('bindings', {}), run.get('bindings', {})):
            continue
        if _out_of_scope_inputs(run, item, latest):
            continue  # rerun on in-scope inputs (rescope_run); no row field repairs it
        row = run['result']['rows'][index]
        if not _requested_grain_matches(item, run, row) or not _metric_matches(item, row, column):
            continue
        dimensions_ok = _dimensions_match(_without_hierarchy(item), row, run)
        scope_ok = _requirement_scope_matches(run, row, item, latest)
        if dimensions_ok and scope_ok:
            continue
        for key, value in required_fields.items():
            is_dimension = key in (item.get('dimensions') or {})
            if (is_dimension and dimensions_ok) or (not is_dimension and scope_ok):
                continue
            if row.get(key) != value:
                missing.add(key)
    return {key: value for key, value in required_fields.items() if key in missing}


def _row_keys(item, grain, dimension_fields):
    return list(dict.fromkeys(['metric_key', *[key for key in GRAIN_KEYS if key in grain], *dimension_fields, 'value']))


def _missing_rows_fixup(item, missing_grains, required_fields, field_gaps, paths, route):
    """Tell the writer which cited results would answer the item; wide tables carry none of these keys."""
    dimensions = item.get('dimensions') if isinstance(item.get('dimensions'), dict) else {}
    dimension_fields = {key: value for key, value in required_fields.items() if key in dimensions}
    scope_fields = {key: value for key, value in required_fields.items() if key not in dimensions}
    uses_rows = any(path['path'] in {'evidence_recipe', 'cited_result_row', 'method_run'} for path in paths['accepted'])
    return {
        'code': 'add_requirement_rows',
        'requirement_item_id': item['id'],
        'metric': item.get('metric'),
        **({'row_keys': _row_keys(item, missing_grains[0], dimension_fields),
            # The row's metric_key names the requirement's own metric unless a dimension pins it.
            **({'metric_key': _canonical_metric_name(item.get('metric'))} if 'metric_key' not in dimension_fields else {}),
            **({'row_fields': dimension_fields} if dimension_fields else {}),
            # On every row: only a finance-engine run's finance_scope stands in for row fields, and a script
            # or SQL run has none (its run.scope metadata is not read by requirement matching).
            **({'scope_fields': scope_fields, 'scope_fields_on': 'rows'} if scope_fields else {})} if uses_rows else {}),
        **({'cited_row_field_gaps': field_gaps} if field_gaps else {}),
        **_path_fields(item, paths, route),
        'missing_count': len(missing_grains),
        'missing': missing_grains[:12],
        'reason': 'cited_rows_miss_required_fields' if field_gaps else 'no_cited_row_for_requested_grain',
    }


def _uncounted_rows_fixup(item, locations, uncounted, paths, route, runs, uncounted_keys, unbacked):
    """Grains whose cited results matched the item but did not count, each with its statuses and reasons.

    evidence_recipe_cells lists only the cells of those grains that did not count and state a number no
    counted cell states: an estimated cell, a cell of a grain another cell answers, or a restatement of a
    counted number is not something to repair.
    """
    recipe_cells = []
    if any(path['path'] == 'evidence_recipe' for path in paths['accepted']):
        for location in locations:
            reason = location['evidence'].get('not_counted_reason')
            if (location['status'] in {'answered', 'estimated'}
                    or reason in {'estimate_cited_for_source_grain', 'run_bindings_differ', 'run_scope_differs',
                                  'metric_filters_differ', 'comparison_filters_differ', 'account_signs_not_unit',
                                  'comparison_same_side'}
                    or _location_grain(item, location, runs) not in uncounted_keys
                    or (location['run_id'], location['row'], location['column']) not in unbacked):
                continue
            row = runs[location['run_id']]['result']['rows'][location['row']]
            recipe_cells.append({'run_id': location['run_id'], 'row': location['row'], 'column': location['column'],
                                 'value': row.get(location['column']), 'not_counted_reason': reason})
    return {
        'code': 'add_requirement_rows',
        'requirement_item_id': item['id'],
        'metric': item.get('metric'),
        **_path_fields(item, paths, route),
        **({'evidence_recipe_cells': recipe_cells[:12]} if recipe_cells else {}),
        'not_counted_count': len(uncounted),
        'not_counted': uncounted[:12],
        'reason': 'cited_result_not_counted',
    }


# Uncounted reasons where the source may not state the grain's value, so declaring it in grain_basis can be
# the way on: the writer is estimating (a coefficient, an undeclared estimate, a ratio standing in for the
# amount), or cited a script value that no recipe ties to an archived cell (Huachen's 区域全年预算 × 进度率).
# A missing grain always qualifies. A rounded value, a recipe on an unbound snapshot or a run on other
# bindings shows the source does hold the number, so those never get the hint.
ESTIMATING_REASONS = frozenset({
    'recipe_coefficient_unbound', 'estimate_cited_for_source_grain', 'ratio_recipe_cannot_prove_amount',
    'script_output_without_recipe', 'recipe_failed',
})
DECLARE_GRAIN_BASIS = {
    'tool': 'analysis_requirements_save', 'field': 'grain_basis', 'with': 'parent_id',
    'options': [{'basis': 'estimate', 'requires': ['method'], 'then': 'estimate_recipe'},
                {'basis': 'estimate', 'factor_reproducible': False, 'requires': ['method', 'reason'], 'then': 'manager'},
                {'basis': 'unavailable', 'requires': ['reason'], 'then': 'manager'}],
    'never_answers': True,
}


def _grain_key(grain):
    return tuple(grain.get(key) for key in GRAIN_KEYS)


def _reproducible_estimate_declared(item, grain):
    declared = _declared_basis(item, _grain_key(grain))
    return bool(declared and declared['basis'] == 'estimate' and declared.get('factor_reproducible', True))


def _needs_grain_basis_hint(item, grain):
    """A closed-metric grain with no declaration that nothing counted for, where the source may lack it."""
    return (
        _closed_metric_key(item) is not None
        and _declared_basis(item, _grain_key(grain)) is None
        and not grain.get('counted_cells')  # another cited value of the grain counts: the source states it
        and ('reasons' not in grain or bool(set(grain['reasons']) & ESTIMATING_REASONS))
    )


def _grain_basis_guidance(item, grains, paths):
    """How the grains the source does not state are handled: a declared estimate grain needs a factor
    recipe (it reaches `estimated`, never answered); an undeclared one is declared in grain_basis first."""
    guidance = {}
    estimates = [{key: grain[key] for key in GRAIN_KEYS if key in grain}
                 for grain in grains if _reproducible_estimate_declared(item, grain)]
    if estimates and paths.get('estimate'):
        guidance.update(estimate_grains=estimates[:12], estimate_evidence=paths['estimate'])
    if any(_needs_grain_basis_hint(item, grain) for grain in grains):
        guidance['if_source_lacks_value'] = DECLARE_GRAIN_BASIS
    return guidance


def _blocked_path_fixup(item, paths):
    blockers = sorted({blocker for path in paths['blocked'] for blocker in path['blockers']})
    return {
        'code': 'evidence_path_blocked',
        'requirement_item_id': item['id'],
        'metric': item.get('metric'),
        'blocked_evidence': paths['blocked'],
        'needs_manager': bool(set(blockers) & MANAGER_BLOCKERS),
        'reason': blockers[0] if len(blockers) == 1 else 'evidence_paths_blocked',
    }


def _path_fields(item, paths, route):
    return {
        **({'requires_closed_evidence': True} if _closed_metric_key(item) is not None else {}),
        'accepted_evidence': [path['path'] for path in paths['accepted']],
        **({'blocked_evidence': paths['blocked']} if paths['blocked'] else {}),
        **route,
    }


def _method_guidance(item):
    """What a counted result must come from when the item pins a method: _dimensions_match needs the run
    method; profit-bridge and price-quantity items only match their native bridge cells."""
    if _profit_bridge_group_required(item):
        return {'required_method': 'revenue_minus_cost_minus_expense', 'cite_columns': ['contribution'],
                'cite_row_metrics': list(PROFIT_BRIDGE_REQUIRED_LINES)}
    dimensions = item.get('dimensions') if isinstance(item.get('dimensions'), dict) else {}
    method = _canonical_method_name(dimensions.get('method'))
    if method is None:
        return {}
    if (
        isinstance(method, str) and method in PRICE_QUANTITY_METHODS
        and _canonical_metric_name(item.get('metric')) in {'amount', 'revenue', 'price_quantity'}
    ):
        return {'required_method': method, 'cite_columns': list(VOLUME_MIX_PRICE_COLUMNS if method == 'volume_mix_price' else PRICE_QUANTITY_REQUIRED_COLUMNS)}
    return {'required_method': method}


def _item_status(statuses):
    if not statuses:
        return 'pending'
    if 'answered' in statuses:
        return 'answered'
    if 'estimated' in statuses:
        return 'estimated'
    if 'missing_data' in statuses:
        return 'missing_data'
    if 'not_applicable' in statuses:
        return 'not_applicable'
    return 'pending'


def _source_read_failures(failures):
    if not isinstance(failures, list):
        return {}
    indexed = {}
    for failure in failures:
        if not isinstance(failure, dict):
            continue
        item_id = failure.get('requirement_item_id') or failure.get('item_id')
        if isinstance(item_id, str):
            indexed[item_id] = failure
    return indexed


def _location_provenance(location, checks):
    """'verified' for a cell traced to source (drilldown check, or a counted source recipe that recomputes
    it from the archived snapshot); 'inputs_verified' for an estimate whose inputs were recomputed."""
    basis = (location.get('evidence') or {}).get('evidence_basis')
    if location.get('status') == 'answered' and basis in {'source_value', 'source_calculation'}:
        return 'verified'
    if location.get('status') == 'estimated' and basis == 'estimate':
        return 'inputs_verified'
    return 'verified' if _source_verified(location, checks) else None


def _source_verified(location, checks):
    base = {key: location[key] for key in ('run_id', 'row', 'column', 'output_hash')}
    matching = [
        check for check in checks
        if check.get('status') == 'verified'
        and _location_matches(check.get('location'), base)
    ]
    if not matching and location.get('column') is not None:
        row_base = {**base, 'column': None}
        matching = [
            check for check in checks
            if check.get('status') == 'verified'
            and _location_matches(check.get('location'), row_base)
        ]
    if not matching:
        return False
    if any(not _has_paging_metadata(check) for check in matching):
        return True
    totals = {check.get('total') for check in matching if isinstance(check.get('total'), int)}
    if len(totals) != 1:
        return False
    total = totals.pop()
    if total < 0:
        return False
    intervals = sorted(
        (check.get('offset'), check.get('offset') + check.get('read_count'))
        for check in matching
        if (
            isinstance(check.get('offset'), int)
            and isinstance(check.get('read_count'), int)
            and check.get('offset') >= 0
            and check.get('read_count') >= 0
        )
    )
    cursor = 0
    for start, end in intervals:
        if start > cursor:
            return False
        cursor = max(cursor, end)
        if cursor >= total:
            break
    return cursor >= total and any(check.get('has_more') is False for check in matching)


def _has_paging_metadata(check):
    return all(key in check for key in ('total', 'offset', 'read_count', 'has_more'))


def _location_matches(candidate, expected):
    return isinstance(candidate, dict) and all(candidate.get(key) == value for key, value in expected.items())


NOT_COUNTED_TEXT = {
    'script_output_without_recipe': '只有脚本输出，没有通过的来源复算规则',
    'script_closure_not_counted': '闭合由脚本自行算出，只作展示，不计为引擎闭合',
    'engine_output_without_closure': '财务引擎的这项输出没有闭合规则，也没有通过的来源复算规则',
    'aggregate_statistic_not_amount': ('服务端汇总（structured_aggregate）的这一列是计数、去重计数、最小值或最大值，不是该金额；'
                                       '金额要用 sum 度量汇总，或按来源复算规则引用单元格；要求问的若是笔数或单笔最大值，在要求里写明'),
    'aggregate_output_without_closure': ('服务端汇总（structured_aggregate）的这项输出不是闭合结果，也没有通过的来源复算规则；'
                                         '收入、成本、费用、利润和量价拆分要引擎闭合或来源复算'),
    'recipe_failed': '复算规则未通过',
    'recipe_failed_precision': ('复算规则因运行值的精度损失（被舍入，或脚本用二进制浮点数计算）而未通过，'
                                '需用精确小数计算并在运行结果中保存完整精度（能除尽的值保留全部位数，'
                                '除不尽的比值及由它算出的估算至少保留 28 位有效数字，运算顺序不限）'),
    'recipe_coefficient_unbound': ('复算规则的 scale 不是 1 或单位换算，只证明了乘法'
                                   '（系数要写成一条 ratio 规则，由 factor_recipe_id 引用，且只对 grain_basis 声明为估算的组合计为估算）'),
    'ratio_recipe_cannot_prove_amount': 'ratio 规则不能证明金额',
    'recipe_source_outside_bindings': '复算规则的来源不在本要求绑定的资料快照内',
    'estimate_cited_for_source_grain': '该组合未在 grain_basis 声明为估算，却引用了估算值',
    'estimate_factor_declared_not_reproducible': '该组合已声明系数无法复算，引用的估算不计入，等经理决定口径',
    'run_bindings_differ': '运行绑定的资料与本要求的绑定不一致，这个运行的结果不计入',
    'run_scope_differs': '财务引擎运行的 finance_scope 里有绑定输入的口径与本要求的范围不一致，这个运行的结果不计入',
    'native_price_quantity_scope_conflict': ('原生量价桥的参与来源与要求范围不一致；冲突写明字段和来源，'
                                             '未参与计算的旁证来源不构成比较侧冲突，也不能被删掉'),
    'metric_filters_differ': ('run_metric 的 filters 只取了该科目的一部分行（如某张凭证、某个产品或来源行），不是该科目在要求范围内的合计；'
                              '去掉这些 filters 重跑，filters 只能写要求本身的组织、期间、情景或维度'),
    'comparison_filters_differ': ('explain_variance 的 actual_filters 或 baseline_filters 只取了一部分行（按来源行、凭证或分录挑选，'
                                  '或与要求本身的组织、期间、情景或维度不一致），差异桥闭合的是这部分行，不是要求范围内的金额；'
                                  '去掉这些 filters 重跑，filters 不能按 source_row、doc_id、line_id 挑行，'
                                  '也不能与要求本身的组织、期间、情景或维度矛盾'),
    'account_signs_not_unit': ('explain_variance 的 account_signs 只能写 1 或 -1 说明科目的借贷符号；'
                               '其他倍数会把整条科目放大或缩小，缩放后的差异桥即使闭合也不计入；去掉 account_signs 或只写符号后重跑'),
    'comparison_same_side': ('explain_variance 的实际与基准是同一情景、同一过滤条件，只是把同一批行和自己比较，'
                             '闭合的 0 差异不计入；按要求的实际与基准情景重跑'),
    'evidence_incomplete': '证据缺项、口径或单位不一致，或复算不闭合',
    'comparison_partial': ('差异行是缺项：该科目只有一侧有来源行（实际或预算没有这个科目），利润行随之不完整；'
                           '补齐另一侧资料或核对科目映射后重跑'),
    'method_not_applicable': '计算方法未定义该项',
    'no_evidence_record': '该数值没有对应的证据记录',
}
BLOCKER_TEXT = {
    'structure_pending_confirmation': '工作簿结构待经理确认',
    'no_finance_context': '尚无覆盖这些资料的财务口径',
    'bindings_without_engine_rows': ('本要求绑定的资料快照都读不出财务引擎的数据行（工作簿文件、空表，'
                                     '或列名都不是引擎读取的名称的表：引擎只读列名为 amount、金额、发生额或本期金额的金额列，'
                                     '或列名恰为 revenue、cost、expense 的列，营业收入预算、营业成本等中文列名读不到）；'
                                     '未绑定到本要求的表快照上的运行不计入，需经理改绑到有上述列的明细表或改用其他依据'),
    'no_workbook_source': '绑定资料中没有可复算的归档工作簿',
    'amount_column_unmapped': '绑定的明细表有科目列，但金额所在列的列名不是财务引擎默认读取的金额列名',
}


ENGINE_RUN_TEXT = {
    'engine_run_empty': '结果为 0 行（财务口径的 scope 滤掉了全部数据行，或绑定资料没有可读的金额）',
    'rows_do_not_cover_requirement': '结果行没有覆盖要求的范围和组合',
    'actual_budget_pairs_incomplete': '结果行没有按组合成对给出实际与预算',
    'metric_filters_differ': 'run_metric 的 filters 与要求的组织、期间、情景或维度不一致',
    'run_scope_narrower': '财务口径的 scope 比要求的范围窄',
}


def _engine_runs_text(runs):
    parts, required, conversion = [], {}, None
    for run in runs[-3:]:
        text = f'运行 {run["run_id"]} 读到 {run["rows"]} 行，{ENGINE_RUN_TEXT.get(run["reason"], run["reason"])}'
        if run.get('narrower_scope'):
            named = '、'.join(f'{key}={value}' for key, value in run['narrower_scope'].items())
            text += f'（财务口径 scopes 里的 {named} 不是要求范围的值）'
        if run.get('target_unit'):
            conversion = (run['target_unit'], run.get('target_unit_aliases'))
        if run.get('blank_fields'):
            text += f'，行上 {"、".join(run["blank_fields"])} 为空（财务口径的 scopes 里也没有写）'
        if run.get('differing_fields'):
            text += f'，行上的 {"、".join(run["differing_fields"])} 与要求范围不一致'
        if run.get('unmapped_accounts'):
            text += f'，{run["unmapped_accounts"]} 行的管理科目未映射（__unmapped__）'
        if run.get('missing_grains'):
            text += '，' + _grain_count(run['missing_grains'], '没有结果行')
        if run.get('out_of_scope_grains'):
            text += '，' + _grain_count(run['out_of_scope_grains'], '有结果行，但行上的上述字段不是要求范围的值')
        required.update(run.get('required_scope') or {})
        parts.append(text)
    named = '、'.join(f'{key}={value}' for key, value in required.items())
    return ('已在本要求的绑定上运行过 run_metric，结果不计入：' + '；'.join(parts) + '。原样重跑只会得到同样的行：'
            '整张表属于同一组织、期间、情景、账套、币种或单位时，可用 finance_context_save 在该绑定的 scopes 里写明'
            + (f'（要求范围：{named}）' if named else '') + '后重跑；'
            '未映射的科目要先有科目映射；绑定资料本身没有这些字段时，需经理改绑或改用其他依据。'
            + (_unit_conversion_text(*conversion) if conversion else ''))


def _grain_example(grain):
    return '、'.join(str(grain[key]) for key in GRAIN_KEYS if grain.get(key) not in (None, ''))


def _grain_count(grains, verb):
    example = _grain_example(grains[0])
    if not example:
        return f'{verb}（本项不分组织、期间和情景）'
    return f'{len(grains)} 个要求组合{verb}（如 {example}）'


def _path_text(path, keys):
    name = path['path']
    if name == 'evidence_recipe':
        return (f'在文稿中引用含 {keys} 的结果行，并为每个引用数值附一条通过的 evidence_recipe'
                '（direct、sum 或 diff，scale 只能是 1 或千、万、百万、亿的单位换算，来源须是本要求绑定的资料快照）')
    if name == 'engine_closure':
        return '引用 explain_variance 在财务口径上生成、闭合通过的差异结果（contribution 等列）'
    if name == 'profit_bridge':
        return ('引用 explain_variance 按 revenue_minus_cost_minus_expense 生成的利润桥，'
                '收入、成本、费用、利润四行的 contribution 都要引用')
    if name == 'price_quantity_bridge':
        methods = [path['method']] if path.get('method') else path.get('methods') or []
        choices = []
        for columns in (PRICE_QUANTITY_REQUIRED_COLUMNS, VOLUME_MIX_PRICE_COLUMNS):
            selected = [method for method in methods
                        if (method == 'volume_mix_price') == (columns == VOLUME_MIX_PRICE_COLUMNS)]
            if selected:
                choices.append(f'引用 explain_variance 按 {" 或 ".join(selected)} 生成的同一行 '
                               + '、'.join(columns))
        return '；或'.join(choices)
    if name == 'method_run':
        return f'引用 method 为 {path["method"]} 的运行产出的含 {keys} 的结果行'
    if name == 'run_metric_result_set':
        return (f'在财务口径上运行 run_metric（{path["metric_kind"]}），引用范围内全部结果行的 amount，'
                '并逐行用 drilldown_fact 核查来源')
    if name == 'run_metric_account_total':
        return (f'在财务口径上运行 run_metric（kind 为 account_total，accounts 只列“{path["account"]}”，'
                'filters 只能写要求本身的组织、期间、情景或维度），并引用要求期间那一行的 amount')
    if name == 'aggregate_output':
        return (f'用 analysis-save 保存 engine 为 structured_aggregate 的汇总计划（只绑定本要求的那份资料快照，'
                f'度量列命名为 {path["measure"]}），用 analysis-run 运行后引用该列的汇总结果，再用 drilldown_fact 核查来源')
    if name == 'engine_output':
        kind = f'（{path["scenario_kind"]}）' if path.get('scenario_kind') else ''
        return f'引用 {path["tool"]}{kind} 在财务口径上产出的 {path["column"]} 结果'
    return f'需要含 {keys} 的结果行，并在文稿中引用该数值'


def _unanswered_message(item):
    """What is missing and which evidence paths can close it; names only paths the checker counts."""
    status = item.get('status')
    label = item.get('label') or item.get('metric') or item.get('id')
    if status == 'estimated':
        message = f'“{label}”含估算组合，经理确认前不计为已回答。'
    else:
        message = f'尚未提供“{label}”的计算依据。'
    hierarchy = item.get('hierarchy_dimensions') or {}
    if hierarchy:
        named = '、'.join(f'{key}={value}' for key, value in hierarchy.items())
        message += (f'要求把 {named} 写成了维度；下钻层级不是结果行字段，在行上补这个字段不计入。'
                    '请用 parent_id 重新保存要求：去掉该维度，把下钻对象逐一列入 organizations 或另立要求项，'
                    '逐格来源核查用 requires_drilldown；之后修订文稿时同时传 parent_id 和新版本的 requirements_id。')
    missing = item.get('missing_grains') or []
    uncounted = item.get('uncounted_grains') or []
    if missing:
        message += _grain_count(missing, '没有已引用的结果行') + '。'
    if uncounted:
        reasons = dict.fromkeys(reason for grain in uncounted for reason in grain.get('reasons', []))
        statuses = dict.fromkeys(status for grain in uncounted for status in grain.get('statuses', []))
        why = '、'.join(NOT_COUNTED_TEXT.get(reason, reason) for reason in reasons) or '、'.join(statuses)
        message += _grain_count(uncounted, '已引用了结果但未计入') + f'，状态为 {"、".join(statuses)}：{why}。'
        doubled = [grain for grain in uncounted if grain.get('counted_cells')]
        if doubled:
            message += (_grain_count(doubled, '同一组合另有已计入的引用') + '：文稿为一个组合引用的每个数都要计入，'
                        '已计入的引用不能替另一个数作证；未计入的数按下述依据补上，或从正文和 claims 中删去。')
    estimated = item.get('estimated_grains') or []
    if estimated:
        message += _grain_count(estimated, '为估算') + '，按声明的估算方法由系数规则复算；审计附录会标注“估算”，正文引用这些数时须在数值旁写明“估算”。'
        beside = [grain for grain in estimated if grain.get('answered_cells')]
        if beside:
            message += (_grain_count(beside, '另引用了数值不同、已计入的数') + '：文稿为这些组合同时给出估算和另一个数，'
                        '估算经理确认前不计为已回答，已计入的数也不能替估算作证。')
    input_gaps = item.get('price_quantity_input_gaps') or []
    if input_gaps:
        named = '；'.join(
            ' '.join(str(part) for part in (gap.get('code'), gap.get('product'), gap.get('side'), gap.get('message')) if part)
            for gap in input_gaps[:6])
        message += f'量价输入缺口未闭合，不能把已算出的产品当成全部问题：{named}。'
    for grain in item.get('declared_grains') or []:
        example = _grain_example(grain) or '本项'
        if grain['state'] == 'estimate_factor_not_reproducible':
            message += f'{example} 声明为估算，但系数无法由归档单元格复算（{grain.get("reason")}），需经理决定口径；不得换用其他系数凑数。'
        else:
            message += f'{example} 声明为资料缺失（{grain.get("reason")}），需经理确认后才记为缺数。'
    paths = item.get('evidence_paths') or {'accepted': [], 'blocked': []}
    if missing or uncounted:
        grain = (missing or uncounted)[0]
        fields = [key for key in GRAIN_KEYS if key in grain]
        dimension_keys = [key for key in (item.get('dimensions') or {})
                          if key not in {'method', *INTENT_DIMENSION_KEYS} and key not in hierarchy]
        pinned = (item.get('dimensions') or {}).get('metric_key')
        metric_key = f'metric_key（{pinned if pinned not in (None, "") else _canonical_metric_name(item.get("metric"))}）'
        named = list(dict.fromkeys([metric_key, *fields, *[key for key in dimension_keys if key != 'metric_key']]))
        keys = '、'.join(named) + ' 和 value'
        if paths['accepted']:
            message += '可计入的依据：' + '；或'.join(_path_text(path, keys) for path in paths['accepted']) + '。'
        if _closed_metric_key(item) is not None and any(path['path'] == 'evidence_recipe' for path in paths['accepted']):
            message += '金额类要求（比率、数量、人数等以外的一切指标）的脚本输出和脚本自行算出的闭合本身都不计为已回答。'
        if item.get('required_bindings'):
            named = '、'.join(f'{alias}={dataset_id}' for alias, dataset_id in item['required_bindings'].items())
            message += (f'要让这些结果计入，运行须按本要求的绑定重新运行（{named}）：别名与快照都要一致，'
                        '要求只有一个绑定时别名不限。')
        if item.get('required_scope'):
            named = '、'.join(f'{key}={value}' for key, value in _comparison_scopes(item['required_scope'])['actual'].items())
            message += (f'要让这些结果计入，须在每个绑定别名的口径都与本要求范围一致{f"（{named}）" if named else ""}'
                        '的财务口径上重新运行，'
                        '一个输入的口径不同，运行结果的口径就无法证明；这不是结果行上补字段能解决的。')
            if item.get('unit_conversion'):
                message += _unit_conversion_text(item['unit_conversion']['target_unit'],
                                                 item['unit_conversion'].get('target_unit_aliases'))
        estimates = [grain for grain in [*missing, *uncounted] if _reproducible_estimate_declared(item, grain)]
        if estimates and paths.get('estimate'):
            message += (_grain_count(estimates, '已在 grain_basis 声明为估算')
                        + '：引用该格的结果行，附一条 direct 或 sum 规则（scale 只能是 1 或单位换算），并用 factor_recipe_id '
                        '引用本批次一条通过的 ratio 规则作系数，系数不写进 scale；这些组合只计为估算，经理确认前不计为已回答。')
        if any(_needs_grain_basis_hint(item, grain) for grain in [*missing, *uncounted]):
            message += ('若绑定资料里确实没有某个组合的数：用 parent_id 重新保存要求，在该项 grain_basis 里声明这个组合。'
                        '系数能由归档单元格复算时声明 estimate 并写 method，再按估算附规则；系数写不出时声明 estimate、'
                        'factor_reproducible:false 并写 reason；资料缺失时声明 unavailable 并写 reason。'
                        '声明只让该组合计为估算或交经理确认，不计为已回答。')
    elif paths['accepted'] and status != 'answered' and not estimated and not item.get('declared_grains'):
        # A result set has no per-grain detail; still name what answers it.
        message += '可计入的依据：' + '；或'.join(_path_text(path, 'value') for path in paths['accepted']) + '。'
    if item.get('engine_runs') and any(path['path'] == 'run_metric_result_set' for path in paths['accepted']):
        message += _engine_runs_text(item['engine_runs'])
    blocked = paths.get('blocked') or []
    if blocked and status != 'answered':
        texts = [f'{path.get("tool") or path["path"]}（{"、".join(BLOCKER_TEXT.get(b, b) for b in path["blockers"])}）'
                 for path in blocked]
        message += '当前走不通的路径：' + '；'.join(texts) + '。'
        blockers = {blocker for path in blocked for blocker in path['blockers']}
        if not paths['accepted'] and item.get('awaiting_manager'):
            # Only when nothing is left for the assistant (see _manager_reasons); completion stops too.
            message += '需经理先处理上述阻塞，助手不要重复计算。'
        elif 'amount_column_unmapped' in blockers:
            # The assistant's to open: one finance context whose field_map names the amount column.
            columns = next((path['amount_columns'] for path in blocked if path.get('amount_columns')), {})
            named = '；'.join(f'{alias}：{"、".join(names)}' for alias, names in columns.items())
            example = next(iter(columns.values()), [''])[0]
            message += ('引擎路径可由助手打开：用 finance_context_save 为本要求的同一组绑定保存财务口径，在该绑定的 policies.field_map '
                        f'里把金额所在列映射为 amount（候选列 {named}，如 {{"field_map": {{"amount": "{example}"}}}}），'
                        '再按被阻塞的引擎路径计算。')
        elif not paths['accepted'] and 'no_finance_context' in blockers:
            diagnostic = next((path['context_binding_diagnostic'] for path in blocked
                               if path.get('context_binding_diagnostic')), {})
            required = diagnostic.get('required_bindings') or {}
            if required:
                named = '、'.join(f'{alias}={dataset_id}' for alias, dataset_id in required.items())
                message += f'本要求必须由同一财务口径覆盖完整绑定（{named}）。'
            for candidate in diagnostic.get('available_contexts', []):
                missing = '、'.join(candidate.get('missing_aliases') or [])
                different = '、'.join(candidate.get('different_snapshots') or {})
                detail = '；'.join(text for text in
                                  (f'缺少 {missing}' if missing else '',
                                   f'{different} 的快照不同' if different else '') if text)
                message += f'现有口径 {candidate["context_id"]}：{detail}。'
            message += ('可先用 finance_context_save 为完整绑定保存财务口径，再按被阻塞的引擎路径计算；'
                        '修复口径或结果后，必须对修订文稿重新保存并验证，旧保存结果不能证明新修复完成。')
    gaps = item.get('row_field_gaps') or {}
    if gaps:
        fields = '、'.join(f'{key}={value}' for key, value in gaps.items())
        message += (f'已引用的行还缺少或不一致的字段：{fields}。这些字段写在每一条结果行上；'
                    '脚本和 SQL 运行没有 finance_scope，运行的 scope 设置不参与要求核对。')
    if item.get('ledger_identity') == 'unproven_without_bound_snapshots':
        message += '没有财务口径的运行只能用本要求绑定快照的哈希证明账套，本要求没有记录绑定快照，行上的账套文字不计入。'
    return message


def _estimated_issues(item):
    """One requirement_estimated issue per estimated cell, with its source and factor ranges."""
    issues = []
    for location in item.get('locations', []):
        if location.get('status') != 'estimated':
            continue
        evidence = location.get('evidence') or {}
        grain = next((grain for grain in item.get('estimated_grains', [])
                      if {key: location[key] for key in ('run_id', 'row', 'column')} in grain.get('locations', [])), {})
        if grain.get('accepted'):
            continue
        factor = evidence.get('factor') or {}
        formula = _estimate_formula(evidence)
        issues.append({
            'code': 'requirement_estimated',
            'severity': 'warning',
            'requirement_item_id': item['id'],
            'business_key': {'metric': item.get('metric'),
                             **{key: grain[key] for key in GRAIN_KEYS if key in grain}},
            'message': (f'“{item.get("label") or item.get("metric")}”'
                        + (f'的 {_grain_example(grain)}' if _grain_example(grain) else '')
                        + f'为估算：{formula}。经理确认前不计为已回答；审计附录会标注“估算”，正文引用时须在数值旁写明“估算”。'),
            'location': {'reference': _plain_location(evidence.get('recipe_location')),
                         **({'factor': factor.get('location')} if factor.get('location') else {})},
            'recipe_ids': evidence.get('recipe_ids', []),
            'recipe_hash': evidence.get('recipe_hash'),
            **({'factor_recipe_hash': factor.get('recipe_hash')} if factor.get('recipe_hash') else {}),
            'accepted': bool(grain.get('accepted')),
            'run_id': location['run_id'], 'row': location['row'], 'column': location['column'],
        })
    return issues


def _plain_location(location):
    if not isinstance(location, dict):
        return None
    return {key: location[key] for key in ('dataset_id', 'source_hash', 'sheet', 'range') if key in location}


def _range_text(location):
    if not isinstance(location, dict):
        return ''
    if 'left' in location and 'right' in location:
        return f'{_range_text(location["left"])} ÷ {_range_text(location["right"])}'
    return f'{location.get("sheet")}!{location.get("range")}'


def _estimate_formula(evidence):
    dependent = _range_text(evidence.get('recipe_location'))
    factor = _range_text((evidence.get('factor') or {}).get('location'))
    return f'{dependent} × ({factor})' if factor else dependent


# The completion policy from which a requirement counts only cited runs and runs on its own and the cited runs' files.
OWN_FILES_POLICY = 13


def requirements_in_view(check, readable):
    """A check saved before completion policy 13, when a requirement counted every run on its files (one that also
    read other files too), as a reader that may read only the runs ``readable`` accepts reads it.

    An engine run it may not read is not named: not in the item, not in the fixup listing such runs, not in the
    message read from them (_unanswered_message). Statuses stand as saved, as the runs counted then decided them.
    """
    requirements = check.get('requirements') if isinstance(check, dict) else None
    if not isinstance(requirements, dict):
        return check
    changed, items = {}, []
    for item in requirements.get('items') or []:
        runs = item.get('engine_runs') if isinstance(item, dict) else None
        kept = [run for run in runs or [] if isinstance(run, dict) and readable(run.get('run_id'))]
        if not runs or len(kept) == len(runs):
            items.append(item)
            continue
        fixups = []
        for fixup in item.get('fixups') or []:
            if isinstance(fixup, dict) and fixup.get('code') == 'engine_run_does_not_cover_requirement':
                if kept:
                    fixups.append({**fixup, 'runs': kept, 'reason': kept[-1].get('reason')})
            else:
                fixups.append(fixup)
        view = {key: value for key, value in item.items() if key not in {'engine_runs', 'fixups'}}
        view.update({**({'engine_runs': kept} if kept else {}), **({'fixups': fixups} if fixups else {})})
        changed[item.get('id')] = view
        items.append(view)
    if not changed:
        return check

    def issue_in_view(issue):
        if not (isinstance(issue, dict) and issue.get('code') == 'requirement_unanswered'
                and issue.get('requirement_item_id') in changed):
            return issue
        item = changed[issue['requirement_item_id']]
        return {**{key: value for key, value in issue.items() if key != 'fixups'}, 'message': _unanswered_message(item),
                **({'fixups': item['fixups']} if item.get('fixups') else {})}

    view = {**check, 'requirements': {**requirements, 'items': items},
            'issues': [issue_in_view(issue) for issue in check.get('issues') or []]}
    dimensions = check.get('status_dimensions')
    numeric = dimensions.get('numeric_citation') if isinstance(dimensions, dict) else None
    if isinstance(numeric, dict):
        view['status_dimensions'] = {**dimensions, 'numeric_citation': {
            **numeric, 'issues': [issue_in_view(issue) for issue in numeric.get('issues') or []]}}
    return view


def check_lineage_in_view(analysis, check, allowed, *, versions=None):
    """A saved requirement check (a draft's explanation_check or quality) as a reader whose snapshot ceiling is
    ``allowed`` reads what it took from its requirements version's lineage; None is the manager, who reads it as
    stored. ``versions`` as for _version_record.

    Whoever saved the check read the lineage over every version they could read. A session reads it as its own check
    would have read it (check_requirements with _allowed): an item keeps only the dropped levels a version it may read
    held (_dropped_hierarchy), and the original requirement reads as completed when the check was complete and only
    versions it may not read removed an item or held a level (_removed_in_view). Nothing is added: a check saved
    before it recorded dropped levels or completion, or saved as completed, stands as saved.
    """
    requirements = check.get('requirements') if isinstance(check, dict) else None
    if (allowed is None or not isinstance(requirements, dict)
            or not isinstance(requirements.get('requirements_id'), str)):
        return check
    version = _version_record(analysis, requirements['requirements_id'], versions)
    # A session reads no draft checked against a version it may not read (AnalysisStore.draft_snapshots).
    if version is None or not requirements_readable(version, allowed):
        return check
    lineage = _lineage_in_view(analysis, version, allowed, versions)
    if lineage is None:
        return check
    seen = _dropped_hierarchy(analysis, version, allowed, versions)
    items, changed = [], False
    for item in requirements.get('items') or []:
        stored = item.get('dropped_hierarchy') if isinstance(item, dict) else None
        if isinstance(stored, dict) and stored:
            levels = seen.get(item.get('id')) or {}
            kept = {key: value for key, value in stored.items() if key in levels and levels[key] == value}
            if kept != stored:
                item = {key: kept if key == 'dropped_hierarchy' else value for key, value in item.items()
                        if key != 'dropped_hierarchy' or kept}
                changed = True
        items.append(item)
    view = {**requirements, 'items': items}
    if requirements.get('original_requirements_completed') is False:
        # check_requirements: complete, and nothing removed or dropped as this reader reads the lineage.
        complete = (all(isinstance(item, dict) and item.get('status') == 'answered' for item in items)
                    and not requirements.get('scope_changed'))
        if (complete and not lineage['removed_item_ids']
                and not any(isinstance(item, dict) and item.get('dropped_hierarchy') for item in items)):
            view['original_requirements_completed'], changed = True, True
    return {**check, 'requirements': view} if changed else check


def augment_quality(analysis, spec, quality, *, _recipe_report=None, _allowed=None):
    """``_allowed``, a session's snapshot ceiling, is what the session's own check may read (_dropped_hierarchy)."""
    requirements = check_requirements(analysis, spec, _recipe_report=_recipe_report, _allowed=_allowed)
    from foundry.finance_requirement_support import with_input_gaps
    requirements = with_input_gaps(analysis, requirements)
    issues = list(quality.get('issues', []))
    if requirements['scope_changed']:
        latest, pinned = requirements['requirements_id'], requirements['draft_requirements_id']
        # A revision with parent_id keeps its parent's version unless it names one; say which to name.
        issues.append({'code': 'requirements_changed', 'severity': 'warning',
                       'message': (f'分析范围已更新，请按当前要求复核文稿：文稿按要求版本 {pinned} 撰写，当前版本为 {latest}。'
                                   f'修订文稿时同时传 parent_id 和 requirements_id={latest}；只传 parent_id 的修订沿用旧版本，本提示不会消失。'),
                       'fixups': [{'code': 'repin_requirements', 'requirements_id': latest, 'draft_requirements_id': pinned,
                                   'reason': 'draft_written_for_an_earlier_requirements_version'}]})
    for item in requirements['items']:
        if item['status'] == 'estimated':
            issues.extend(_estimated_issues(item))
        elif item.get('awaiting_manager') == ['transaction_review_required']:
            if not any(issue.get('code') == 'transaction_review_requires_professional_review'
                       and issue.get('requirement_item_id') == item['id'] for issue in issues):
                issues.append({'code': 'transaction_review_requires_professional_review', 'severity': 'warning',
                               'requirement_item_id': item['id'], 'message': '交易检查已通过，待经理记录专业复核决定。'})
        elif item['status'] != 'answered':
            issues.append({'code': 'requirement_unanswered', 'severity': 'warning', 'message': _unanswered_message(item), 'requirement_item_id': item['id'],
                           **({'fixups': item['fixups']} if item.get('fixups') else {})})
            issues.extend(_estimated_issues(item))
        if item['provenance_status'] in {'pending', 'failed'}:
            source_fixups = [fixup for fixup in item.get('fixups', []) if fixup.get('code') in SOURCE_FIXUP_CODES]
            issues.append({'code': 'requested_source_missing', 'severity': 'warning', 'message': f'尚未完成“{item["label"]}”的指定来源核查。', 'requirement_item_id': item['id'],
                           **({'fixups': source_fixups} if source_fixups else {})})
    return {**quality, 'issues': issues, 'status': 'needs_attention' if issues else quality['status'],
            'requirements': requirements,
            'checks': {'numbers': {'status': quality['status']}, 'coverage': requirements['coverage'], 'provenance': requirements['provenance']}}
