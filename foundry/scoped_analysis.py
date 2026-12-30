"""Read-only workspace projections. Never hand a task or a cross-company run to a client or model."""
from __future__ import annotations

from contextlib import closing
import csv
from decimal import Decimal, localcontext
import io
import re

from foundry import certified, duckdb_offline
from foundry.billing_detail import BillingDetailStore, _window
from foundry.billing_drill import Drill, MAX_ROWS, _figure, _sums
from foundry.finance_basis import FIELDS, _history
from foundry.task import TaskStore

NOTICE = "仅含你可见的组织"
DIMENSIONS = ("city", "project", "property_id", "bill_id")
DEFAULT_RATE = "collection_rate_current"


def _level(drill, organizations, figure, path, *, export=False):
    """The predicate precedes every group, total, ordering and limit. No global trail or source filenames."""
    spec = _figure(drill.run, figure)
    params = drill.run["params"]
    terms = ["(city IN ? OR project IN ?)", spec["where"]]
    args = [list(organizations), list(organizations)]
    if params["exclude_related"]:
        terms.append("NOT related")
    for key, value in zip(DIMENSIONS, path):
        terms.append(f"{key} IS NOT DISTINCT FROM ?")
        args.append(value)
    dimension = DIMENSIONS[len(path)]
    select = f"""SELECT {dimension} AS name, sum({spec['base']}) AS accrued, sum({spec['done']}) AS paid
                  FROM ledger WHERE {' AND '.join(terms)} GROUP BY {dimension}"""
    limit = "" if export else f" LIMIT {MAX_ROWS}"
    with closing(duckdb_offline.billing_connection(str(drill._cache()), drill.store.task.root, read_only=True)) as db:
        _window(db, params)
        grouped = db.execute(f"""WITH scoped AS ({select})
                    SELECT name, accrued, paid, sum(accrued) OVER (), sum(paid) OVER (), count(*) OVER ()
                    FROM scoped WHERE accrued <> 0 OR paid <> 0
                    ORDER BY accrued - paid DESC, name NULLS LAST{limit}""", args).fetchall()
    if not grouped:
        return None
    return {"rows": [{"name": name, **_sums(base, paid)} for name, base, paid, *_ in grouped],
            "total": _sums(*grouped[0][3:5]), "count": grouped[0][5], "level": dimension,
            "figure": figure, "label": spec["label"], "notice": NOTICE, "as_of": params["as_of"],
            "base_label": spec["base_label"], "done_label": spec["done_label"],
            "caliber": drill.run["caliber"]["status"]}


def collection(user, window, figure=DEFAULT_RATE, path=(), *, export=False):
    if user.role == "viewer" or (len(path) > 1 and user.role not in {"manager", "analyst"}):
        return None
    task = TaskStore(user.var).get(window["task_id"])
    basis = next((b for b in reversed(_history(task, window)) if b["status"] == "confirmed"), None)
    if not basis:
        return None
    store = BillingDetailStore(task)
    # Use the newest applicable run visible to this member. A path must not cause fallback to older results.
    for candidate in reversed(store.runs()):
        if candidate["as_of"] != window["as_of"]:
            continue
        run = store.read_run(candidate["id"])
        if (run.get("period_result_id") != window["id"] or run.get("finance_basis_id") != basis["id"]
                or run["task_id"] != task.id):
            continue
        drill = Drill(store, run["id"])
        if figure == "collection_rate_total" and run["params"]["total_method"] != "bounded":
            continue
        first = _level(drill, user.organizations, figure, ())
        if first:
            if path or export:
                return _level(drill, user.organizations, figure, path, export=export)
            return first
    return None


def figures(user, window):
    return certified.figures(user.var, window["period"], window["version"],
                             organizations=user.organizations, role=user.role)


def comparison(rows):
    """Compare like units within each organization. Ambiguous or repeated values never enter arithmetic."""
    groups = {}
    for row in rows:
        if row["kind"] != "basis" or row["unit"] not in {"元", "万元", "亿元"}:
            continue
        groups.setdefault((row["organization"], row["unit"]), {}).setdefault(row["metric"], []).append(row)
    results = []
    for (org, unit), group in groups.items():
        for label, left, right in (("收入减成本", "revenue", "cost"), ("应收变动", "ar_end", "ar_begin"),
                                   ("收入同比增减", "revenue", "revenue_py"),
                                   ("营业利润同比增减", "operating_profit", "operating_profit_py")):
            if len(group.get(left, [])) != 1 or len(group.get(right, [])) != 1:
                continue
            a, b = group[left][0], group[right][0]
            with localcontext() as ctx:
                ctx.prec = 60
                value = Decimal(a["value"]) - Decimal(b["value"])
            results.append(dict(metric=label, organization=org, value=str(value), unit=unit,
                                source_ids=[a["source_id"], b["source_id"]]))
    return results


def projection(user, window):
    rows = figures(user, window)
    return {"figures": rows, "board": [r for r in rows if r["kind"] == "card"],
            "finance": [r for r in rows if r["kind"] == "basis"], "comparisons": comparison(rows),
            "totals": certified.scoped_totals(rows, user.organizations), "notice": NOTICE,
            "collection": collection(user, window), "aging": aging(user, window)}


def csv_text(header, rows):
    data = io.StringIO(newline="")
    writer = csv.writer(data)
    writer.writerow(header)
    for row in rows:
        values = []
        for value in row:
            text = "" if value is None else str(value)
            if text.lstrip().startswith(("=", "+", "-", "@")) and not re.fullmatch(r"-?\d+(\.\d+)?", text):
                text = "'" + text
            values.append(text)
        writer.writerow(values)
    return "\ufeff" + data.getvalue()


def export_figures(view, window):
    header = ["期间", "版本", "组织", "指标", "数值", "单位", "证据", "签发人", "签发时间", "出处编号", "范围"]
    rows = [[r["period"], r["version"], r["organization"], r["metric"], r["value"], r["unit"],
             r["evidence_label"], r["confirmed_by"], r["confirmed_at"], r["source_id"], NOTICE]
            for r in view["figures"]]
    for r in [*view["totals"], *view["comparisons"]]:
        rows.append([window["period"], window["version"], r.get("organization", "合计"), r["metric"], r["value"],
                     r["unit"], "范围内重算", "", "", ",".join(r["source_ids"]), NOTICE])
    return csv_text(header, rows)


def export_collection(result, window, path):
    labels = ["城市公司", "项目", "房产", "账单"]
    return csv_text(["期间", "版本", *labels[:len(path)+1], result["base_label"], result["done_label"],
                     "未收", result["label"], "范围"],
                    [[window["period"], window["version"], *path, row["name"], row["base"], row["done"],
                      row["outstanding"], row["rate"], NOTICE] for row in result["rows"]])


def ask(view, question, previous_source=None):
    """Exact financial questions over a fresh projection. No text is evaluated or sent to a provider."""
    text = re.sub(r"\s+", "", question).lower().removeprefix("请问").rstrip("？?。")
    text = re.sub(r"(是多少|多少|是多少元)$", "", text)
    if not text:
        return []
    # A follow-up re-resolves a prior source against the current authorized projection.
    if text.endswith("呢"):
        previous = next((r for r in view["figures"] if r["source_id"] == previous_source), None)
        if not previous:
            return []
        text = previous["organization"] + "的" + text.removeprefix("那").removesuffix("呢")
    rank = re.fullmatch(r"(.+?)最(高|低)(?:的是哪家|的组织|的是哪个城市)?", text)
    if rank:
        metric, order = rank.groups()
        metric = {"收入": "revenue", "营业收入": "revenue", "成本": "cost", "营业成本": "cost"}.get(metric, metric)
        rows = [r for r in view["finance"] if metric in (r["metric"], FIELDS.get(r["metric"]))]
        if len({r["unit"] for r in rows}) != 1 or len({r["organization"] for r in rows}) != len(rows):
            return []
        extreme = (max if order == "高" else min)(Decimal(row["value"]) for row in rows)
        return [r for r in rows if Decimal(r["value"]) == extreme]
    if view["aging"] and text in {"欠费", "小业主欠费", "小业主欠费合计"}:
        return [dict(metric="小业主欠费", value=view["aging"]["summary"]["balance"], unit="元", organization=NOTICE)]
    rate = view["collection"]
    if rate and text in {"收缴率", rate["label"], "当期应收", "当期已收"}:
        total = rate["total"]
        if text in {"当期应收", "当期已收"}:
            return [dict(metric=text, value=total["base" if text == "当期应收" else "done"], unit="元", organization=NOTICE)]
        if total["rate"] is None:
            return []
        return [dict(metric=rate["label"], value=str(Decimal(total["rate"]) * 100), unit="%", organization=NOTICE)]
    answers = []
    for row in [*view["figures"], *view["comparisons"], *view["totals"]]:
        org = row.get("organization", "合计")
        metric = row["metric"]
        names = {metric, FIELDS.get(metric, metric)}
        if metric in {"revenue", "收入", "营业收入"}:
            names.update(("revenue", "营业收入", "收入"))
        if metric in {"cost", "成本", "营业成本"}:
            names.update(("cost", "营业成本", "成本"))
        allowed = {org, *names, *(org + connector + name for name in names for connector in ("", "的"))}
        if org == "合计":
            allowed.update(name + "合计" for name in names)
        if text in {re.sub(r"\s+", "", x).lower() for x in allowed}:
            answers.append({**row, "organization": org})
    return answers


def aging(user, window, path=()):
    """OwnerAging applies grants before grouping. Expose only the requested dimension and its visible totals."""
    from foundry.errors import FoundryError
    from foundry.owner_aging import OwnerAging
    if user.role == "viewer" or (len(path) > 1 and user.role not in {"manager", "analyst"}):
        return None
    task = TaskStore(user.var).get(window["task_id"])
    spec = dict(zip(DIMENSIONS, path))
    spec.update(group="owner", level=("city", "project", "property", "bill")[len(path)], as_of=window["as_of"])
    try:
        result = OwnerAging(task, window=window).run(spec, role=user.role, organizations=user.organizations)
    except FoundryError:
        return None
    if not result["rows"]:
        return None
    field = DIMENSIONS[len(path)]
    rows = [{"name": row[field], "balance": row["balance"], "households": row["households"],
             "over_3y_ratio": row["over_3y_ratio"]} for row in result["rows"]]
    return {"rows": rows, "level": field, "summary": result["summary"], "buckets": result["buckets"],
            "notice": NOTICE, "as_of": result["as_of"]}


def export_aging(result, window, path):
    labels = ["城市公司", "项目", "房产", "账单"]
    return csv_text(["期间", "版本", *labels[:len(path)+1], "小业主欠费（元）", "欠费户数", "三年以上占比", "范围"],
                    [[window["period"], window["version"], *path, row["name"], row["balance"], row["households"],
                      row["over_3y_ratio"], NOTICE] for row in result["rows"]])
