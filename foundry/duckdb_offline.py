"""DuckDB connections that never fetch an extension.

DuckDB's default is to install and load a known extension the first time a
query names one of its functions, downloading it from the internet into
``~/.duckdb``. The SQL this kit writes uses only what is built in today, and the
packaged app must not start reaching the network the day a query grows a
function that lives in an extension. With these off, such a query fails with a
catalog error on every machine, including the developer's, instead of working
only where the download succeeded.

The settings are applied with ``SET`` after connecting rather than passed as
``config``: DuckDB refuses a second connection to the same file with a
different config, and the sandboxed SQL in ``analysis_sql`` and the tests open
their own.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from foundry.errors import FoundryError

BILLING_MEMORY = "1.5 GB"


def connect(database: str, *, read_only: bool = False, memory_limit: str | None = None,
            temp_directory: Path | None = None) -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect(database, read_only=read_only)
    try:
        connection.execute("SET autoinstall_known_extensions = false")
        connection.execute("SET autoload_known_extensions = false")
        if memory_limit:
            connection.execute("SET memory_limit = ?", [memory_limit])
        if temp_directory is not None:
            connection.execute("SET temp_directory = ?", [str(temp_directory)])
        return connection
    except BaseException:
        connection.close()
        raise


class BillingConnection:
    """Spill files live exactly as long as the connection, including the store.attach/close API."""

    def __init__(self, database: str, task_root: Path, read_only: bool):
        low_memory = os.environ.get("FOUNDRY_BILLING_LOW_MEMORY") == "1"
        budget = os.environ.get("FOUNDRY_BILLING_MEMORY_MB", "")
        if low_memory:
            self.memory_limit = "256 MB"
        elif not budget:
            self.memory_limit = BILLING_MEMORY
        elif budget.isdecimal() and 256 <= int(budget) <= 1500:
            self.memory_limit = f"{int(budget)} MB"
        else:
            raise FoundryError("收费计算内存预算应为 256 到 1500 MB")
        threads = "1" if low_memory else os.environ.get("FOUNDRY_BILLING_THREADS") or "2"
        if threads not in ("1", "2", "3", "4"):
            raise FoundryError("收费计算线程数应为 1 到 4")
        self.directory = TemporaryDirectory(dir=task_root, prefix=".billing-spill-")
        try:
            self.connection = connect(database, read_only=read_only, memory_limit=self.memory_limit,
                                      temp_directory=Path(self.directory.name))
            self.connection.execute("SET threads = ?", [int(threads)])
        except BaseException:
            self.directory.cleanup()
            raise

    def execute(self, *args, **kwargs):
        try:
            return self.connection.execute(*args, **kwargs)
        except duckdb.OutOfMemoryException as exc:
            raise FoundryError(f"收费明细计算超过 {self.memory_limit} 内存上限，请按城市公司分开导入") from exc

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def close(self):
        try:
            self.connection.close()
        finally:
            self.directory.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def billing_connection(database: str, task_root: Path, *, read_only: bool = False) -> BillingConnection:
    return BillingConnection(database, task_root, read_only)
