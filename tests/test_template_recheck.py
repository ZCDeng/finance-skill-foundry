"""Exercise remediation with actual XLSX uploads, including clean but unrelated replacements."""
from io import BytesIO

from openpyxl import Workbook
import pytest

import test_data_governance as api
from test_data_governance import group, post
from test_template_workflows import _month


office = api.office

CONTRACT = ["合同编号", "城市公司", "项目", "合同起始日", "合同到期日", "计费面积", "单价", "年化合同额",
            "计费方式", "续约状态", "本年账单（含税）", "本年实收", "应收账款余额"]
A = ["A", "海口", "甲", "2026-01-01", "2027-01-01", 100, 2, 2400, "包干制", "在约", 100, 80, 20]
B = ["B", "海口", "乙", *A[3:]]


def upload(task, client, rows, headers=CONTRACT, *, sheet="合同台账", year=2026):
    book = Workbook()
    book.active.title = "封面"
    book.active["A3"], book.active["B3"] = "金额单位", "元"
    book.active["C3"], book.active["D3"] = "预算年度", year
    tab = book.create_sheet(sheet)
    tab.append(headers)
    for row in rows:
        tab.append(row)
    data = BytesIO()
    book.save(data)
    res = client.post(f"/api/tasks/{task.id}/import-templates", files={"file": ("数据.xlsx", data.getvalue())})
    assert res.status_code == 200, res.text


def assign(task, clients, rule):
    m, a = clients["manager"], clients["analyst"]
    assert post(m, task, group(task, m, rule), "assign").is_success
    assert post(a, task, group(task, a, rule), "submit").is_success


def blocked(task, manager, rule):
    row = group(task, manager, rule)
    result = post(manager, task, row, "close")
    assert (row["can_close"], result.status_code) == (False, 409)
    assert row["blocker"]


def close(task, manager, rule):
    row = group(task, manager, rule)
    assert row["can_close"], row["blocker"]
    assert post(manager, task, row, "close").is_success


def replace(row, field, value):
    patched = list(row)
    patched[CONTRACT.index(field)] = value
    return patched


@pytest.mark.parametrize("field,bad,rule", [
    ("合同到期日", "2025-01-01", "行未计入"),
    ("计费方式", "人工维护", "计费方式未归类"),
    ("续约状态", "口径待定", "续约状态未归类"),
    ("年化合同额", 2600, "年化合同额不符"),
    ("应收账款余额", 5, "应收余额偏低"),
])
def test_removing_a_contract_or_reusing_its_number_is_not_a_repair(office, field, bad, rule):
    task, clients = office
    m = clients["manager"]
    upload(task, m, [replace(A, field, bad), B])
    assign(task, clients, rule)
    upload(task, m, [B])
    blocked(task, m, rule)
    upload(task, m, [replace(A, "项目", "不同项目"), B])
    blocked(task, m, rule)
    upload(task, m, [B, A])
    close(task, m, rule)


@pytest.mark.parametrize("rule,field,bad", [
    ("续约状态未归类", "续约状态", "转协商"),
    ("行未计入", "应收账款余额", "手填金额"),
    ("计费方式未归类", "计费方式", "未知"),
])
def test_wiping_an_invalid_optional_cell_is_not_a_repair(office, rule, field, bad):
    task, clients = office
    m = clients["manager"]
    upload(task, m, [replace(A, field, bad), B])
    assign(task, clients, rule)
    upload(task, m, [replace(A, field, None), B])
    blocked(task, m, rule)
    upload(task, m, [A, B])
    close(task, m, rule)


@pytest.mark.parametrize("field,rule", [("合同编号","重复合同编号"), ("项目","同名项目")])
def test_duplicate_requires_the_original_counterparts(office, field, rule):
    task, clients = office
    m = clients["manager"]
    upload(task, m, [A, replace(B, field, A[CONTRACT.index(field)])])
    assign(task, clients, rule)
    upload(task, m, [A, ["C","海口","丙",*A[3:]]])
    blocked(task, m, rule)
    upload(task, m, [A, B])
    close(task, m, rule)


@pytest.mark.parametrize("field,rule", [("项目","缺少必填列"), ("续约状态","缺少建议列")])
def test_blank_new_column_is_not_restored_coverage(office, field, rule):
    task, clients = office
    m = clients["manager"]
    without = [i for i, name in enumerate(CONTRACT) if name != field]
    upload(task, m, [[row[i] for i in without] for row in (A, B)], [CONTRACT[i] for i in without])
    assign(task, clients, rule)
    upload(task, m, [replace(A, field, None), B])
    blocked(task, m, rule)
    upload(task, m, [B, A])
    close(task, m, rule)


def test_reassignment_keeps_the_first_budget_and_year(office):
    task, clients = office
    m = clients["manager"]
    rule = "月度合计与全年不符"
    headers = ["组织", "项目", "管理科目", "预算版本", *[f"{n}月" for n in range(1, 13)], "全年"]

    def budgets(*rows, year=2026):
        upload(task, m, [["集团", project, "营业收入", "年初批复", *([100]*12), total]
                        for project, total in rows], headers, sheet="经营预算", year=year)

    budgets(("甲", 1300), ("乙", 1200))
    assign(task, clients, rule)
    budgets(("乙", 1300))
    assign(task, clients, rule)
    budgets(("乙", 1200))
    blocked(task, m, rule)
    budgets(("甲", 1200), ("乙", 1200), year=2027)
    blocked(task, m, rule)
    budgets(("甲", 1200), ("乙", 1200))
    close(task, m, rule)


@pytest.mark.parametrize("rule", ["实际执行与月结不符", "实际执行无法核对"])
def test_actuals_need_a_pass_for_the_original_month_organization_project_and_account(office, tmp_path, rule):
    task, clients = office
    m = clients["manager"]
    sheet = "实际执行"
    header = ["组织","项目","管理科目","8月","9月"]
    rows = "集团,乙,revenue,120,actual\n"
    exact = "集团,甲,revenue,120,actual\n"
    path = tmp_path / "book.csv"
    _month(task.store.var_root, path, "2026-08", rows + (exact if rule.endswith("不符") else ""))
    a, b = ["集团","甲","营业收入",120], ["集团","乙","营业收入",120]
    upload(task, m, [[*a[:3], 123], b], header, sheet=sheet)
    assign(task, clients, rule)
    for replacement in ([b], [b, [*a[:3], None, 120]], [b, [*a[:3], "无效", 120]]):
        upload(task, m, replacement, header, sheet=sheet)
        blocked(task, m, rule)
    _month(task.store.var_root, path, "2026-08", rows + exact)
    upload(task, m, [b, a], header, sheet=sheet)
    close(task, m, rule)


@pytest.mark.parametrize("sheet,headers,original,replaced,corrected,rule", [
    ("旧欠费余额", ["项目", "账期年份", "未收余额", "截至日", "城市公司"],
     ["甲", 2025, "错", "2026-08-31", "海口"], ["甲", 2025, 100, "2026-07-31", "海口"],
     ["甲", 2025, 100, "2026-08-31", "海口"], "行未计入"),
    ("调整明细", ["调整类型", "金额", "日期", "应收单号", "是否已解决"],
     ["争议", 200, "2026-08-30", "bill1", "等待"], ["争议", 200, "2026-08-30", "bill2", "是"],
     ["争议", 200, "2026-08-30", "bill1", "是"], "是否已解决未归类"),
    ("催收成本与回收率", ["账龄档", "催收阶段", "单位成本", "预计回收率"],
     ["未满1年", "其他", 20, 0.2], ["3年以上", "上门", 20, 0.2],
     ["未满1年", "上门", 20, 0.2], "催收阶段未归类"),
    ("收缴预算", ["城市公司", "项目", "业态", "指标", "1月"],
     ["海口", "甲", "住宅", "未知类型", 30], ["海口", "乙", "住宅", "预算已收", 30],
     ["海口", "甲", "住宅", "预算已收", 30], "指标未归类"),
    ("经营预算", ["组织", "项目", "管理科目", "预算版本", "1月"],
     ["海口", "甲", "营业收入", "往年预算", 30], ["海口", "甲", "营业成本", "年初批复", 30],
     ["海口", "甲", "营业收入", "年初批复", 30], "预算版本未归类"),
])
def test_template_business_identity_survives_reimports(office, sheet, headers, original, replaced, corrected, rule):
    task, clients = office
    m = clients["manager"]
    upload(task, m, [original], headers, sheet=sheet)
    assign(task, clients, rule)
    upload(task, m, [replaced], headers, sheet=sheet)
    blocked(task, m, rule)
    upload(task, m, [corrected], headers, sheet=sheet)
    close(task, m, rule)


def test_missing_id_does_not_allow_a_different_contract_term(office):
    task, clients = office
    m = clients["manager"]
    row = replace(A, "合同编号", None)
    upload(task, m, [replace(row, "年化合同额", "错误")])
    assign(task, clients, "行未计入")
    upload(task, m, [replace(row, "合同起始日", "2025-01-01")])
    blocked(task, m, "行未计入")
    upload(task, m, [row])
    close(task, m, "行未计入")


def test_deduplication_keeps_an_original_and_rejects_unrelated_copies(office):
    task, clients = office
    m = clients["manager"]
    upload(task, m, [A, A])
    assign(task, clients, "重复合同编号")
    upload(task, m, [B])
    blocked(task, m, "重复合同编号")
    upload(task, m, [A])
    close(task, m, "重复合同编号")


@pytest.mark.parametrize("rule", ["未使用列", "金额单位混用", "示例行"])
def test_sheet_repairs_still_require_the_original_business_population(office, rule):
    task, clients = office
    m = clients["manager"]
    if rule == "未使用列":
        upload(task, m, [[*A, "未识别"]], [*CONTRACT, "特殊业务字段"])
    elif rule == "金额单位混用":
        upload(task, m, [A], ["年化合同额（万元）" if h == "年化合同额" else h for h in CONTRACT])
    else:
        upload(task, m, [["示例-合同"], A])
    assign(task, clients, rule)
    upload(task, m, [B])
    blocked(task, m, rule)
    upload(task, m, [A])
    close(task, m, rule)
