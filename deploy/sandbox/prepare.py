"""Pin the sources used by the standalone worker, including Docker's baseline filter."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

SOURCES = {
    "default.json": ("https://raw.githubusercontent.com/moby/profiles/8c7b0d245fcc96dcb12ded02e1c2a976933cda90/seccomp/default.json",
                     "3320527d4568265ac97a077609b1bfd4cfd0d789eeb9239b7e094b1526675406"),
    "jail.tar.gz": ("https://codeload.github.com/google/nsjail/tar.gz/f78475530b46d0186111a9096b30725f816b55fe",
                    "c1e2dc57ff16254d7145935bee4a9148eb47a6b7da1b9e75336cec891be7ab10"),
    "kafel.tar.gz": ("https://codeload.github.com/google/kafel/tar.gz/76d0f41bf3eb5c4008713d64b9767b461a9129a3",
                     "b9a99b91af7abc84664803709072ee7f6a787dd3f39686484503154d93ef8f33"),
}


def profile(base):
    if base.get("defaultAction") != "SCMP_ACT_ERRNO":
        raise ValueError("无法识别 Docker 默认策略")
    # Only the networkless worker receives these rules. Require CLONE_NEWUSER,
    # CLONE_NEWPID, CLONE_NEWNET and CLONE_NEWNS together for the additional clone.
    namespaces = 0x70020000
    return {**base, "syscalls": [*base["syscalls"],
            {"names": ["clone"], "action": "SCMP_ACT_ALLOW",
             "args": [{"index": 0, "value": namespaces, "valueTwo": namespaces, "op": "SCMP_CMP_MASKED_EQ"}]},
            {"names": ["mount", "pivot_root", "umount2", "sethostname"], "action": "SCMP_ACT_ALLOW"}]}


def write(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as staging:
        staging.write(data)
    os.replace(staging.name, path)


def prepare(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in SOURCES.items():
        path = folder / name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            continue
        with urlopen(url, timeout=45) as response:
            data = response.read(4 * 1024**2)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"脚本隔离依赖校验失败 {name}")
        write(path, data)
    policy = profile(json.loads((folder / "default.json").read_text()))
    write(folder / "worker.json", json.dumps(policy).encode())


if __name__ == "__main__":
    prepare(Path(__file__).resolve().parents[2] / "build/sandbox")
