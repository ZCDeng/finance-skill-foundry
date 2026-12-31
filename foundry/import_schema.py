"""Shared import specifications for billing exports, adjustments, contracts and budgets."""

from __future__ import annotations

import csv
import re
import unicodedata
from pathlib import Path

from foundry.errors import FoundryError

# The standard columns of each kind of detail, with the names billing systems export them under.
# The first name is the one the guide and the templates use.
FIELDS: dict[str, dict[str, tuple[str, ...]]] = {
    "receivable": {
        "bill_id": ("应收单号", "账单号", "账单编号", "应收单据号"),
        "property_id": ("房产编号", "房号编码", "资源编号"),
        "fee_item": ("收费项目", "费项", "收费科目"),
        "period": ("账期", "所属账期", "计费月份", "费用所属期"),
        "amount_gross": ("应收原额", "应收金额", "计费金额"),
        "waiver": ("减免额", "减免金额", "优惠金额"),
        "amount_net": ("应收净额", "实际应收"),
        "due_date": ("到期日", "应收日期"),
        "void_date": ("作废日期", "作废日"),
        "waiver_date": ("减免日期", "减免日"),
        "area": ("计费面积", "建筑面积"),
        "price": ("单价", "计费单价"),
        "status": ("单据状态", "状态"),
        "project": ("项目", "项目名称", "管理处"),
        "customer_type": ("客户性质", "客户类型"),
    },
    "receipt": {
        "receipt_id": ("收款单号", "收据号", "实收单号"),
        "date": ("收款日期", "实收日期", "缴费日期"),
        "bill_id": ("应收单号", "账单号", "账单编号"),
        "amount": ("收款金额", "实收金额", "本次收款"),
        "property_id": ("房产编号", "房号编码"),
        "period": ("对应账期", "所属账期", "账期"),
        "fee_item": ("收费项目", "费项", "收费科目"),
        "method": ("收款方式", "支付方式"),
        "nature": ("款项性质", "收款性质", "款项类别"),
    },
    "property": {
        "property_id": ("房产编号", "房号编码", "资源编号"),
        "project": ("项目", "项目名称", "项目编码"),
        "city": ("城市公司", "所属组织"),
        "nature": ("房产性质",),
        "type": ("房产类型",),
        "owner": ("产权归属", "产权性质"),
        "area": ("计费面积", "建筑面积"),
        "start_date": ("起费日期", "起费日"),
        "state": ("空间状态", "房产状态"),
    },
}
REQUIRED: dict[str, tuple[tuple[str, ...], ...]] = {
    # Each entry is one requirement; a tuple of several fields is met by any of them.
    "receivable": (("bill_id",), ("property_id",), ("period",), ("amount_net", "amount_gross")),
    "receipt": (("date",), ("bill_id",), ("amount",)),
    "property": (("property_id",),),
}
KIND_LABELS = {"receivable": "应收明细", "receipt": "实收明细", "property": "房产主数据"}
# Who carries the bill's dimensions: grouping by a property field needs the property master.

# Header-only screening. Never sample body values or quote personal values in failures.
_SENSITIVE = re.compile(
    r"^(?:(?:业主|客户|住户|租户|住客|产权人|联系人|收款人|付款人|紧急联系人|个人|户主|缴费人|业户|联系|移动|家庭|备用|常用|本人|用户|业主联系|客户联系))*"
    r"(?:姓名|全名|手机(?:号码?|电话)?|电话(?:号码?)?|联系方式|联系电话|座机|身份证(?:件)?(?:号码?)?|身份证件|证件(?:号码?|编码)|"
    r"护照(?:号码?)?|身份证明号码|(?:owner|customer|contact|resident|tenant)?(?:name|phone|mobile|tel|idcard|identitynumber|passport)(?:no|number)?)\d*$"
    r"|^(?:业主|产权人|户主|住户|租户)(?:名称|名字|名)$"
)


def reject_sensitive(columns) -> None:
    for column in columns:
        text = unicodedata.normalize("NFKC", str(column)).casefold()
        text = re.sub(r"\([^)]*\)|[\W_]+", "", text)
        if _SENSITIVE.fullmatch(text) or any(
            word in text for word in ("业主姓名", "身份证号", "证件号", "手机号", "联系电话")
        ):
            raise FoundryError("检测到姓名、电话或证件号列，已停止导入。请删除个人信息列后重新导出。")


def check_sensitive_headers(path: Path, *, inspect_sheet=None) -> None:
    """Run on staged uploads before retention. The caller owns and deletes the staging file."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        from foundry.billing_detail import _sniff_encoding

        encoding = _sniff_encoding(path)
        try:
            with path.open(encoding="utf-8-sig" if encoding == "utf-8" else encoding, newline="") as stream:
                header = next(csv.reader(stream), [])
                reject_sensitive(header)
                if len(header) == 1:
                    reject_sensitive(re.split(r"[;\t]", header[0]))
        except (csv.Error, UnicodeError) as exc:
            raise FoundryError("无法读取 CSV 表头，请检查编码和分隔符") from exc
    elif path.suffix.lower() in (".xlsx", ".xlsm"):
        from foundry.analysis_data import MAX_SOURCE_BYTES, _open_xlsx_archive
        from openpyxl import load_workbook

        if path.stat().st_size > MAX_SOURCE_BYTES:
            raise FoundryError("工作簿超过 32 MiB 限制")
        from zipfile import BadZipFile

        try:
            archive = _open_xlsx_archive(path.read_bytes())
        except BadZipFile as exc:
            raise FoundryError("无法读取工作簿，请检查文件格式") from exc
        with archive:
            try:
                book = load_workbook(path, read_only=True, data_only=True)
                try:
                    for sheet in book:
                        for row in sheet.iter_rows(max_row=20, values_only=True):
                            if sum(value is not None for value in row) > 1:
                                reject_sensitive(row)
                        if inspect_sheet is not None:
                            inspect_sheet(sheet)
                finally:
                    book.close()
            except FoundryError:
                raise
            except Exception as exc:
                raise FoundryError("无法读取工作簿表头，请检查文件格式") from exc


TEMPLATES = {
    "T1": ("收费明细导出规格", "收缴率、账龄、预收健康和迁徙率"),
    "T2": ("往来调整清单", "剔除核销、争议和押金，补充旧欠费"),
    "T3": ("物业服务合同台账", "合同到收款、续约风险和跨表核对"),
    "T4": ("预算执行表", "预实差异、收缴偏差和滚动预测"),
    "T7": ("在管面积台账", "在管规模和人效"),
    "T8": ("人数", "在岗人数和人效"),
    "T9": ("项目对照表", "不同系统的项目名称对应"),
    "T10": ("催收成本与回收率", "催收资源测算"),
}
VERSION = "1.0"
MONTHS = tuple(f"{m}月" for m in range(1, 13))
BUDGETS = ("年初批复", "年中调整", "滚动预测")
ADJUSTMENTS = ("核销", "转出", "争议", "免收期", "退款", "押金")
OPTIONS = {
    "账龄档": ("未满1年", "1–2年", "2–3年", "3年以上"),
    "催收阶段": ("电话催收", "上门", "律师函", "诉讼", "强制执行"),
    "调整类型": ADJUSTMENTS,
    "是否已解决": ("是", "否"),
    "预算版本": BUDGETS,
    "指标": ("预算应收", "预算已收", "收缴率目标"),
    "计费方式": ("包干制", "酬金制"),
    "续约状态": ("在约", "已续签", "拟退场"),
}
SHEETS = {
    "T1": ("房产主数据", "应收明细", "实收明细"),
    "T2": ("调整明细", "旧欠费余额"),
    "T3": ("合同台账",),
    "T4": ("经营预算", "收缴预算", "实际执行"),
    "T10": ("催收成本与回收率",),
}
TEMPLATE_OF = {name: code for code, names in SHEETS.items() for name in names}
COLUMNS = {
    **{KIND_LABELS[kind]: tuple(names[0] for names in fields.values()) for kind, fields in FIELDS.items()},
    "调整明细": (
        "调整类型",
        "金额",
        "日期",
        "应收单号",
        "收款单号",
        "房产编号",
        "收费项目",
        "账期",
        "依据或批准文号",
        "说明",
        "是否已解决",
    ),
    "旧欠费余额": ("项目", "账期年份", "未收余额", "截至日", "城市公司", "产权归属", "收费项目", "户数"),
    "合同台账": (
        "城市公司",
        "合同编号",
        "项目编号",
        "项目",
        "业态",
        "合同起始日",
        "合同到期日",
        "计费面积",
        "单价",
        "年化合同额",
        "计费方式",
        "空置率",
        "定价方式",
        "调价条款",
        "续约状态",
        "酬金比例",
        "税率",
        "本年确认收入",
        "本年账单（含税）",
        "本年实收",
        "应收账款余额",
    ),
    "经营预算": ("组织", "项目", "管理科目", "预算版本", *MONTHS, "全年"),
    "收缴预算": ("城市公司", "项目", "业态", "指标", *MONTHS, "全年"),
    "实际执行": ("组织", "项目", "管理科目", *MONTHS, "全年"),
    "催收成本与回收率": ("账龄档", "催收阶段", "单位成本", "预计回收率", "实际单位成本", "实际回收率"),
}
# Each group is one requirement; select one complete alternative in every group.
REQUIREMENTS = {
    **{
        KIND_LABELS[k]: tuple(tuple((FIELDS[k][f][0],) for f in group) for group in groups)
        for k, groups in REQUIRED.items()
    },
    "催收成本与回收率": tuple(((f,),) for f in COLUMNS["催收成本与回收率"][:4]),
    "调整明细": (
        (("调整类型",),),
        (("金额",),),
        (("日期",),),
        (("应收单号",), ("收款单号",), ("房产编号", "收费项目", "账期")),
    ),
    "旧欠费余额": tuple(((field,),) for field in COLUMNS["旧欠费余额"][:4]),
    "合同台账": ((("项目",),), (("合同起始日",),), (("合同到期日",),), (("计费面积", "单价"), ("年化合同额",))),
    **{
        sheet: tuple(((f,),) for f in required) + (tuple((f,) for f in (*MONTHS, "全年")),)
        for sheet, required in {
            "经营预算": ("组织", "管理科目", "预算版本"),
            "收缴预算": ("城市公司", "项目", "业态", "指标"),
            "实际执行": ("组织", "管理科目"),
        }.items()
    },
}
ALIASES = {
    "项目": ("项目名称", "管理处"),
    "项目编号": ("项目编码", "标准项目编号"),
    "城市公司": ("组织", "所属组织"),
    "合同起始日": ("合同开始日", "合同起始日期", "起始日"),
    "合同到期日": ("合同结束日", "合同到期日期", "到期日"),
    "计费面积": ("在管建筑面积", "建筑面积", "在管面积"),
    "单价": ("物业费单价", "计费单价"),
    "年化合同额": ("年化饱和收入", "年化合同金额"),
    "本年账单（含税）": ("本年账单", "本年账单含税"),
    "管理科目": ("科目名称", "预算科目"),
    "组织": ("城市公司", "所属组织"),
    "全年": ("全年合计", "年度合计"),
    "截至日": ("截止日", "统计截止日"),
    "依据或批准文号": ("依据", "批准文号"),
}
EXAMPLES = {
    "账龄档": "1–2年",
    "催收阶段": "上门",
    "单位成本": 200,
    "预计回收率": 0.3,
    "实际单位成本": 220,
    "实际回收率": 0.29,
    "城市公司": "海滨城市公司",
    "组织": "海滨城市公司",
    "项目": "春晓园",
    "合同编号": "HT-001",
    "项目编号": "P001",
    "合同起始日": "2025-01-01",
    "合同到期日": "2027-12-31",
    "计费面积": 10000,
    "单价": 3,
    "年化合同额": 360000,
    "业态": "住宅",
    "计费方式": "包干制",
    "空置率": 0.03,
    "定价方式": "市场调节价",
    "调价条款": "每三年协商",
    "续约状态": "在约",
    "酬金比例": 0.1,
    "税率": 0.06,
    "本年确认收入": 220000,
    "本年账单（含税）": 230000,
    "本年实收": 210000,
    "应收账款余额": 20000,
    "调整类型": "核销",
    "金额": 100,
    "日期": "2026-08-09",
    "应收单号": "YS-001",
    "收款单号": "SK-001",
    "房产编号": "FC-001",
    "收费项目": "物业费",
    "账期": "2026-08",
    "依据或批准文号": "PZ-01",
    "是否已解决": "是",
    "说明": "审批通过",
    "账期年份": 2018,
    "未收余额": 500,
    "截至日": "2026-08-31",
    "产权归属": "业主",
    "户数": 1,
    "管理科目": "营业收入",
    "预算版本": "年初批复",
    "指标": "预算应收",
    **dict.fromkeys(MONTHS, 30000),
    "全年": 360000,
    "应收净额": 100,
    "应收原额": 100,
    "减免额": 0,
    "到期日": "2026-08-31",
    "单据状态": "正常",
    "客户性质": "个人",
    "收款日期": "2026-08-08",
    "收款金额": 100,
    "对应账期": "2026-08",
    "收款方式": "微信",
    "款项性质": "当期",
    "房产类型": "住宅",
    "房产性质": "商品房",
    "空间状态": "在住",
    "起费日期": "2025-01-01",
    "减免日期": "2026-08-05",
    "作废日期": "2026-08-06",
}
IMPACTS = {
    "到期日": "账龄只能估算",
    "作废日期": "历史月末欠费只能估算",
    "减免日期": "历史月末欠费只能估算",
    "收款单号": "无法查重复收款",
    "收款方式": "无法计算线上支付占比",
    "产权归属": "无法单列开发商欠费",
    "城市公司": "无法按城市汇总",
    "合同编号": "无法识别重复合同",
    "续约状态": "无法剔除已续签合同",
    "计费方式": "无法区分包干与酬金",
    "收费项目": "无法按费项分析",
    "项目编号": "需确认项目对照表",
}
CHECK_ONLY = frozenset(COLUMNS["合同台账"][-4:])


def requirement_text(group):
    if len(group) == 13:
        return "月份或全年"
    return "或".join("＋".join(names) for names in group)


def fields_for(sheet: str) -> list[dict]:
    fields = []
    for name in COLUMNS[sheet]:
        group = next((g for g in REQUIREMENTS[sheet] if any(name in alt for alt in g)), None)
        required = "必填" if group and len(group) == 1 else "选填" if group else "建议"
        if name in CHECK_ONLY or sheet == "实际执行":
            required = "仅核对"
        impact = "缺少时不能计算" if required == "必填" else IMPACTS.get(name, "无法按此字段核对或拆分")
        if group and len(group) > 1:
            impact = f"至少提供{requirement_text(group)}"
        fields.append(
            {
                "name": name,
                "requirement": required,
                "impact": impact,
                "example": EXAMPLES[name],
                "options": OPTIONS.get(name, ()),
                "description": {
                    "单价": "每平方米每月物业费，单位为元",
                    "计费面积": "物业计费面积，单位为平方米",
                    "续约状态": "记录日期以外的续签或退场信息",
                    "全年": "全年合计，不自动分摊",
                    "调整类型": "前四类对应应收单，退款和押金对应收款单",
                    "收款单号": "收费系统的收款流水标识",
                    "应收单号": "收费系统的账单标识",
                    "年化合同额": "未扣空置的全年饱和金额",
                    "预算版本": "批复、调整及预测分别保存",
                }.get(name, name + ("，仅供核对" if required == "仅核对" else "")),
            }
        )
    return fields


def _normalized(value) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).replace(" ", "")
    return re.sub(r"\((?:万元|元[^)]*|m2|平方米|%)\)$", "", text)


def header_mapping(sheet: str, cells, overrides: dict | None = None) -> dict[str, int]:
    headers = {str(value).strip(): i for i, value in enumerate(cells) if value is not None}
    normalized = {_normalized(name): index for name, index in headers.items()}
    result = {}
    for field in COLUMNS[sheet]:
        if overrides and field in overrides:
            if overrides[field] not in headers:
                raise FoundryError(f"找不到指定的列「{overrides[field]}」")
            result[field] = headers[overrides[field]]
            continue
        for alias in (field, *ALIASES.get(field, ())):
            if _normalized(alias) in normalized:
                result[field] = normalized[_normalized(alias)]
                break
    if len(set(result.values())) != len(result):
        raise FoundryError("同一列不能同时对应多个标准字段")
    return result


def recognize_sheet(name: str, headers) -> str | None:
    for sheet in (*SHEETS["T10"], *SHEETS["T2"], *SHEETS["T3"], *SHEETS["T4"]):
        if name in (sheet, sheet + "（选填）", "物业服务合同台账" if sheet == "合同台账" else sheet):
            return sheet
    keys = {_normalized(s) for s in headers}
    if ("项目" in keys or "项目名称" in keys) and "合同到期日" in keys:
        return "合同台账"
    if "调整类型" in keys and "金额" in keys:
        return "调整明细"
    if {"账期年份", "未收余额"} <= keys:
        return "旧欠费余额"
    if {"项目", "指标", "业态"} <= keys and keys.intersection((*MONTHS, "全年")):
        return "收缴预算"
    if {"管理科目", "预算版本"} <= keys and keys.intersection((*MONTHS, "全年")):
        return "经营预算"
    return None
