import json
from decimal import Decimal
import time

import pytest

from foundry.analysis import AnalysisStore
from foundry.analysis_sql import execute_sql
from foundry.billing_detail import BillingDetailStore
from foundry.blobstore import BlobStore
from foundry.compute.billing import group_rates
from foundry.compute.snapshots import restore_table
from foundry.compute.supervisor import QueryTimeout, supervised
from foundry.errors import FoundryError
from foundry.task import TaskStore
from test_billing_detail import RECEIVABLE_HEADER, RECEIVABLES, RECEIPT_HEADER, RECEIPTS, _write


@pytest.fixture
def task(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_BLOB_ROOT", str(tmp_path / "objects"))
    return TaskStore(tmp_path / "var").create(title="对象与分片")


def test_parquet_roundtrip_and_supervised_sql(task, tmp_path):
    store = AnalysisStore(task)
    var = task.store.var_root
    path = tmp_path / "table.json"
    rows = [{"id": "01", "amount": "0.10"}, {"id": "02", "amount": "5123456789012345678901234567890123.1200"},
            {"id": "03", "amount": "-0.0"}, {"id": "04", "amount": None}]
    path.write_text(json.dumps(rows))
    record = store.add_dataset(path, name="amounts", metadata={"column_types": {"id": "VARCHAR"}})
    assert restore_table(var, record)["rows"] == rows
    objects = BlobStore(var)
    source = objects.read_only(record["source_hash"])
    assert not source.stat().st_mode & 0o222 and source.read_bytes() == path.read_bytes()
    data = store.read_dataset(record["id"])
    result = execute_sql({"ledger": data}, {"sql": "SELECT amount FROM ledger WHERE id = '02'",
                                         "parameters": [], "relationships": []}, var_root=var)
    assert "error" not in result, result
    assert result["result"]["rows"][0]["amount"] == rows[1]["amount"]
    assert result["result"]["columns"][0]["type"] == "DECIMAL(38,4)"
    with pytest.raises(FoundryError, match="invalid object"):
        objects.read_only("../other")
    with pytest.raises(FoundryError, match="data_hash"):
        restore_table(var, {**record, "data_hash": "0"*64})


def test_worker_is_stopped_on_deadline_and_peak_violation():
    with pytest.raises(QueryTimeout, match="秒"):
        supervised(time.sleep, 5, timeout=0.05)
    with pytest.raises(FoundryError, match="内存"):
        supervised(time.sleep, 0.1, peak_limit=1, timeout=20)


def test_detail_partitions_reuse_unchanged_year_and_keep_lineage(task, tmp_path):
    service = BillingDetailStore(task, actor="manager")

    def admit(kind, header, rows):
        file = _write(tmp_path / (kind + ".csv"), [header, *rows], "utf-8")
        return service.confirm(service.add(kind, [file], name=kind)["id"])

    old = admit("receivable", RECEIVABLE_HEADER, RECEIVABLES)
    new = admit("receivable", RECEIVABLE_HEADER, [RECEIVABLES[0].replace("100", "130"), *RECEIVABLES[1:]])
    receipt = admit("receipt", RECEIPT_HEADER, RECEIPTS)
    assert {s["year"] for s in receipt["shards"]} == {2025, 2026}
    shards = lambda data: {s["year"]: s["sha256"] for s in data["shards"]}  # noqa: E731
    assert set(shards(old)) == {2025, 2026, 2027}
    assert [year for year in sorted(shards(old)) if shards(old)[year] != shards(new)[year]] == [2026]
    for item in (old, receipt):
        service.database_path(item["id"]).unlink()
    run = service.collection_run({"receivable": old["id"], "receipt": receipt["id"], "as_of": "2026-08-31"})
    assert run["result"]["figures"]["receivable"] == "740.00"
    assert run["result"]["figures"]["collected"] == "360.00"
    connection = service.attach({"receivable": old})
    try:
        assert connection.execute("SELECT _file, _line FROM receivable.raw WHERE c1='B5'").fetchone() == (0, 6)
    finally:
        connection.close()


def test_group_is_weighted_by_amount_and_refuses_duplicate_sources():
    def city(key, billed, paid):
        return {"params": {"total_method": "bounded"}, "caliber": {"status": "confirmed"},
                "inputs": {kind: {"files": [{"sha256": kind+key}]} for kind in ("receivable", "receipt")},
                "result": {"figures": {"receivable": billed, "collected": paid, "arrears_opening": "10",
                                       "arrears_collected": "5"}}}
    a, b = city("a", "900", "450"), city("b", "100", "100")
    assert group_rates([a, b]) == group_rates([city("c", "500", "275"), city("d", "500", "275")])
    assert Decimal(group_rates([a, b])["collection_rate_current"]) == Decimal("0.55")
    with pytest.raises(FoundryError, match="重复"):
        group_rates([a, a])


def test_group_matches_actual_calculation_over_combined_files(task, tmp_path):
    from foundry.billing_detail import DEFAULT_CALIBER

    manager = BillingDetailStore(task, actor="manager")
    manager.caliber_confirm(params=DEFAULT_CALIBER)
    cities = {
        "a": ["A,X,物业服务费,2026-01,900,0,900,正常", "R1,2026-01-03,A,450,银行,当期"],
        "b": ["B,Y,物业服务费,2026-01,100,0,100,正常", "R2,2026-01-05,B,100,银行,当期"],
    }

    def run(keys):
        ids = {}
        for index, (kind, head) in enumerate([("receivable", RECEIVABLE_HEADER), ("receipt", RECEIPT_HEADER)]):
            source = _write(tmp_path / (kind + keys + ".csv"), [head, *(cities[k][index] for k in keys)], "utf-8")
            ids[kind] = manager.confirm(manager.add(kind, [source], name=kind)["id"])["id"]
        return manager.collection_run({**ids, "as_of": "2026-08-31"})

    runs = [run(k) for k in ("a", "b", "ab")]
    group = manager.collection_group([r["id"] for r in runs[:2]])
    expected = runs[-1]["result"]["figures"]
    assert group["figures"] == {k: expected[k] for k in group["figures"]}
    assert Decimal(group["figures"]["collection_rate_total"]) == Decimal("0.55")


def test_sql_deadline_applies_before_staging(task):
    result = execute_sql({}, {"sql": "SELECT 1", "timeout_seconds": 0.0001}, var_root=task.store.var_root)
    assert result["error_code"] == "timeout" and "终止" in result["error"]


def test_https_gateway_refuses_untrusted_bytes(task, tmp_path, monkeypatch):
    import http.client
    from io import BytesIO

    store_root = task.store.var_root
    path = tmp_path / "source"
    path.write_bytes(b"immutable source")
    entries = {}

    class Gateway:
        def __init__(self, host, port, timeout):
            assert host == "objects.invalid"

        def request(self, method, target, headers, body=None):
            assert headers["Authorization"] == "Bearer demo"
            if method == "PUT":
                assert headers["If-None-Match"] == "*"
                entries.setdefault(target, body.read())
            self.key = target

        def getresponse(self):
            response = BytesIO(entries[self.key])
            response.status = 200
            return response

        def close(self):
            pass

    monkeypatch.setenv("FOUNDRY_BLOB_URL", "https://objects.invalid/test")
    monkeypatch.setenv("FOUNDRY_BLOB_TOKEN", "demo")
    monkeypatch.setattr(http.client, "HTTPSConnection", Gateway)
    store = BlobStore(store_root)
    key = store.put(path)
    cached = store.read_only(key)
    assert cached.read_bytes() == path.read_bytes()
    cached.unlink()
    entries[next(iter(entries))] = b"wrong object"
    with pytest.raises(FoundryError, match="digest mismatch"):
        store.read_only(key)
    monkeypatch.setenv("FOUNDRY_BLOB_URL", "http://objects.invalid")
    with pytest.raises(FoundryError, match="HTTPS"):
        BlobStore(store_root)


def test_identical_years_are_not_serialized_again(task, tmp_path, monkeypatch):
    from foundry.compute.billing import export_shards

    store = BillingDetailStore(task, actor="manager")
    written = []
    original = BlobStore.put

    def put(self, path, expected=None):
        if path.suffix == ".parquet":
            written.append(path.parent.name)
        return original(self, path, expected)

    monkeypatch.setattr(BlobStore, "put", put)

    def export(rows):
        file = _write(tmp_path / 'invoice.csv', [RECEIVABLE_HEADER, *rows], 'utf-8')
        detail = store.add("receivable", [file], name="test")
        detail["confirmation"] = detail["proposal"]
        return export_shards(task.store.var_root, store.database_path(detail["id"]), detail)

    before = export(RECEIVABLES)
    assert len(written) == 3
    written.clear()
    assert export(RECEIVABLES) == before
    assert not written
    export([RECEIVABLES[0].replace("100", "101"), *RECEIVABLES[1:]])
    assert written == ["billing_year=2026"]
