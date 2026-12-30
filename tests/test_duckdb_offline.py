"""The packaged app must never download a DuckDB extension on its own."""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pytest

from foundry import duckdb_offline

FOUNDRY = Path(__file__).resolve().parents[1] / "foundry"


def test_a_query_needing_an_extension_fails_instead_of_downloading(tmp_path: Path) -> None:
    connection = duckdb_offline.connect(str(tmp_path / "x.duckdb"))
    try:
        settings = connection.execute(
            "SELECT current_setting('autoinstall_known_extensions'), current_setting('autoload_known_extensions')"
        ).fetchone()
        assert settings == (False, False)
        # `read_xlsx` lives in the excel extension, which no build links in.
        with pytest.raises(duckdb.CatalogException):
            connection.execute("SELECT * FROM read_xlsx('missing.xlsx')")
    finally:
        connection.close()


def test_a_second_plain_connection_to_the_same_file_still_opens(tmp_path: Path) -> None:
    """SET, not config: DuckDB refuses two configs for one file in one process."""
    path = str(tmp_path / "x.duckdb")
    first = duckdb_offline.connect(path)
    first.execute("CREATE TABLE t (x INTEGER)")
    second = duckdb.connect(path)
    try:
        assert second.execute("SELECT count(*) FROM t").fetchone() == (0,)
    finally:
        second.close()
        first.close()


def test_every_connection_in_the_kit_turns_extension_downloads_off() -> None:
    """A bare `duckdb.connect(` must say why it is safe: config off, or the helper."""
    allowed = {
        "duckdb_offline.py",  # the helper itself
        "analysis_sql.py",  # CONFIG turns autoload and autoinstall off
        "analysis_parameters.py",  # config turns autoload and autoinstall off
    }
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(FOUNDRY.glob("*.py"))
        if path.name not in allowed
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"\bduckdb\.connect\(", line)
    ]
    assert offenders == [], f"use duckdb_offline.connect: {offenders}"


@pytest.mark.parametrize("low_memory,threads", [("0", 2), ("1", 1)])
def test_billing_memory_profile_preserves_decimal_results_and_cleans_spill(tmp_path, monkeypatch, low_memory, threads):
    monkeypatch.delenv("FOUNDRY_BILLING_THREADS", raising=False)
    monkeypatch.setenv("FOUNDRY_BILLING_LOW_MEMORY", low_memory)
    with duckdb_offline.billing_connection(":memory:", tmp_path) as connection:
        assert connection.execute("SELECT current_setting('threads')").fetchone() == (threads,)
        if low_memory == "1":
            limit = connection.execute("SELECT current_setting('memory_limit')").fetchone()[0]
            size, unit = limit.split()
            assert unit == "MiB" and 243 < float(size) < 245
        assert connection.execute("SELECT sum(i::DECIMAL(12,2) * 0.01) FROM range(101) t(i)").fetchone()[0] == 50.50
        spill = Path(connection.directory.name)
        assert spill.is_dir()
    assert not spill.exists()
