"""Describe the submitted business fields that differ from a newer authorized version."""
from fastapi import HTTPException

_LABELS = {
    "header_row": "表头行", "title_rows": "标题行", "tables": "表块", "columns": "列",
    "role": "字段用途", "direction": "方向", "include": "纳入分析", "header": "列标题", "display": "显示名称",
    "exclusion_reason": "排除原因", "excluded_rows": "排除行", "scope_hints": "范围提示",
    "amount_pairs": "借贷配对", "credit": "贷方", "debit": "借方", "decision": "处理方式",
    "fill_down_columns": "向下填充列", "start_row": "起始行", "end_row": "结束行",
    "start_column": "起始列", "end_column": "结束列",
    "name": "名称", "require_second_review": "第二人复核", "bindings": "数据表", "scopes": "范围",
    "policies": "字段映射", "reporting_profile": "报告口径", "account_map_id": "科目对照",
    "actual": "实际", "budget": "预算", "period": "期间", "organization": "组织", "ledger": "账套",
    "scenario": "情景", "currency": "币种", "unit": "单位", "sheets": "工作表",
    "year_start_month": "年度起始月", "total_method": "综合收缴率算法", "related_owners": "关联方",
    "exclude_related": "排除关联方", "excluded_fee_items": "排除费项", "fee_classes": "费项分类",
    "aging_scheme": "账龄分档", "personal_customer_types": "个人客户分类", "ledger_tolerance": "核对容差",
}


def conflict(version, expected, current, submitted, fields):
    changes = []

    def compare(path, server, proposed):
        if server == proposed:
            return
        if path[0] == "sheets" and (server is None or proposed is None) and isinstance(server or proposed, dict):
            server, proposed = server or {}, proposed or {}
        if len(path) < 10 and isinstance(server, dict) and isinstance(proposed, dict):
            for key in sorted(server.keys() | proposed.keys()):
                compare((*path, key), server.get(key), proposed.get(key))
            return
        changes.append({"field": ".".join(path), "label": " / ".join(_LABELS.get(k, k) for k in path),
                        "current": server, "submitted": proposed})

    for field in fields:
        compare((field,), current.get(field), submitted.get(field))
    raise HTTPException(409, {"message": "其他成员已更新，请刷新后核对差异", "current": version,
                              "submitted": expected, "differences": changes})


def structure_fields(record):
    """Match by sheet, table and column identity. Preview cells and suggestion scores are not decisions."""
    def fields(obj, keys):
        return {k: obj[k] for k in keys.split() if k in obj}

    def keyed(rows, key, values):
        return {str(row.get(key, i)): values(row) for i, row in enumerate(rows or []) if isinstance(row, dict)}

    def table(item):
        value = fields(item, "decision reason header_row start_row end_row start_column end_column "
                             "title_rows fill_down_columns scope_hints selected_block_id")
        value["columns"] = keyed(item.get("columns"), "letter", lambda col: fields(
            col, "role header display stable_name include exclusion_reason pair direction"))
        value["amount_pairs"] = keyed(item.get("amount_pairs"), "id", lambda pair: fields(
            pair, "label debit credit primary direction"))
        value["excluded_rows"] = keyed(item.get("excluded_rows"), "row", lambda row: fields(row, "reason"))
        return value

    def sheet(item):
        return {**table(item), "tables": keyed(item.get("tables"), "id", table)}

    return {"sheets": keyed((record or {}).get("sheets"), "sheet", sheet)}
