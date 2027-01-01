"""DevWorker release housekeeping. Read-only unless invoked with --apply."""
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
import urllib.request

ROOT = Path("/opt/fa-foundry")
VERSION = re.compile(r"\d{8}\.[1-9]\d*", re.ASCII)
IMAGE = re.compile(r"\bfa-d19-(?:api|web|render|script):\d{8}\.\d+\b")
GRACE = 24 * 3600
RESTORE = """Verify this directory with sha256sum -c SHA256SUMS.
Identical archives may be hard-linked. Never edit an archive in place.
Set OUT to a new empty private directory. From this directory run:
umask 077
zstd -d data.tar.zst -o "$OUT/data.tar" && (cd "$OUT" && echo "{digest}  data.tar" | sha256sum -c -)
Use the original tar with the matching dump and configuration from this point.
SHA256SUMS.original contains the original uncompressed checksums.
"""


def require(condition, why):
    if not condition:
        raise RuntimeError(str(why))


def regular(path):
    require(stat.S_ISREG(path.lstat().st_mode), f"not a regular file: {path}")
    return path


def stamp(path):
    s = regular(path).stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def sha(path):
    with regular(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextlib.contextmanager
def lock(directory, wait=False):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def manifest(path):
    entries = {}
    for line in regular(path).read_text().splitlines():
        match = re.fullmatch(r"([a-f0-9]{64}) [ *](?:\./)?(.+)", line)
        require(match, f"invalid manifest: {path}")
        digest, name = match.groups()
        require(not Path(name).is_absolute() and ".." not in Path(name).parts
                and name not in entries, f"unsafe manifest: {path}")
        entries[name] = digest
    require(entries, path)
    return entries


def verify(directory, entries):
    for name, digest in entries.items():
        p = directory / name
        require(p.resolve() == p and sha(p) == digest, f"checksum mismatch: {p}")


def raw_manifest(d):
    # An interruption can leave both forms. The original is always authoritative.
    original = d / "SHA256SUMS.original"
    entries = manifest(original if original.exists() else d / "SHA256SUMS")
    require("data.tar" in entries and any(f.endswith(".dump") for f in entries), d)
    require(all("/" not in f for f in entries), d)
    return entries


def check_compressed(path, digest):
    regular(path)
    with subprocess.Popen(["zstd", "-qdc", path], stdout=subprocess.PIPE) as proc:
        actual = hashlib.file_digest(proc.stdout, "sha256").hexdigest()
        require(proc.wait() == 0 and actual == digest, f"round trip failed: {path}")
    subprocess.run(["tar", "-tf", path], stdout=subprocess.DEVNULL, check=True)


def check_raw(d):
    before = stamp(d / "data.tar"), stamp(d / "SHA256SUMS")
    entries = raw_manifest(d)
    verify(d, entries)
    return before, entries


def stored_state(d, entries):
    # A later compaction can legitimately add a hard link to the same archive.
    # This changes ctime but not its inode, length or modification time.
    state = {name: stamp(d / name) for name in set(entries) | {"SHA256SUMS"}}
    state["data.tar.zst"] = state["data.tar.zst"][:-1]
    return state


def check_stored(d):
    sums = d / "SHA256SUMS"
    before = stamp(sums)
    stored = manifest(sums)
    require({"data.tar.zst", "SHA256SUMS.original"} <= stored.keys()
            and all("/" not in name for name in stored), f"incomplete stored manifest: {d}")
    state = stored_state(d, stored)
    require(state["SHA256SUMS"] == before, f"manifest changed: {d}")
    verify(d, stored)
    original = raw_manifest(d)
    digest = original.pop("data.tar")
    require(original.items() <= stored.items(), f"missing or changed backup files: {d}")
    check_compressed(d / "data.tar.zst", digest)
    return state


def compact(d, checked, shared, commit):
    raw = d / "data.tar"
    sums = d / "SHA256SUMS"
    original = d / "SHA256SUMS.original"
    archive = d / "data.tar.zst"
    note = d / "RESTORE.txt"
    before, entries = checked
    require(before == (stamp(raw), stamp(sums)), f"backup changed: {d}")
    digest = entries["data.tar"]
    with tempfile.TemporaryDirectory(prefix=".rotate-", dir=d) as tmp:
        stage = Path(tmp)
        packed = stage / archive.name
        if archive.exists():
            require(original.exists(), f"unmanaged archive: {archive}")
            packed = regular(archive)
        elif digest in shared:
            src = regular(shared[digest])
            require(src.stat().st_mode & 0o777 == 0o400, f"writable archive: {src}")
            verify(src.parent, manifest(src.parent / "SHA256SUMS"))
            os.link(src, packed)
        else:
            require(shutil.disk_usage(d).free > raw.stat().st_size + 512 * 1024**2,
                    "insufficient staging space")
            subprocess.run(["zstd", "-q", "-T1", "-2", "--check", raw, "-o", packed], check=True)
            packed.chmod(0o400)
        check_compressed(packed, digest)
        require(packed.stat().st_size < raw.stat().st_size, "no compression benefit")
        sync(packed)
        stored = {k: v for k, v in entries.items() if k != "data.tar"}
        stored[archive.name] = sha(packed)
        stored[original.name] = sha(original if original.exists() else sums)
        text = RESTORE.format(digest=digest)
        stored[note.name] = hashlib.sha256(text.encode()).hexdigest()
        new = stage / sums.name
        new.write_text("".join(f"{h}  {f}\n" for f, h in stored.items()))
        sync(new)
        with commit():
            require(before == (stamp(raw), stamp(sums)), f"backup changed: {d}")
            require(manifest(sums) in (entries, stored), f"manifest changed: {d}")
            if not original.exists():
                os.link(sums, original)
            if packed != archive:
                os.link(packed, archive)
            if not note.exists():
                (stage / note.name).write_text(text)
                os.link(stage / note.name, note)
            sync(note)
            verify(d, stored)
            sync(d)
            os.replace(new, sums)
            sync(d)
            require(before[0] == stamp(raw), f"backup changed: {d}")
            raw.unlink()
            sync(d)
        shared[digest] = archive
    return stored_state(d, stored)


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip().splitlines()


def inventory(root):
    ids = docker("ps", "-aq", "--no-trunc")
    require(ids, "no containers")
    fields = [".Name", ".Config.Image", ".Image", ".State.Pid", ".State.Running",
              ".State.Health", ".Mounts"]
    fmt = "[" + ",".join("{{json " + field + "}}" for field in fields) + "]"
    mounted, used, active = set(), set(), {}
    for line in docker("inspect", "--format", fmt, *ids):
        name, tag, image, pid, running, health, mounts = json.loads(line)
        used.update((tag, image))
        sources = [Path(m["Source"]).resolve() for m in mounts if m.get("Source")]
        if pid:
            # The db can still bind the old inode after the current link changes.
            for row in Path(f"/proc/{pid}/mountinfo").read_text().splitlines():
                sources.append(Path(row.split()[3]))
        for source in sources:
            if source.is_relative_to(root):
                require(root != source and root / "releases" != source, "shared root mount")
                mounted.add(source)
        if name.startswith("/fa-d19-"):
            require(running and (not health or health["Status"] == "healthy"), name)
            active[name] = (tag, image)
    require(set(active) == {f"/fa-d19-{s}-1" for s in ("api", "web", "redis", "db", "script", "render")},
            "unexpected production containers")
    images = dict(s.split() for s in docker("image", "ls", "--no-trunc", "--filter",
                                           "reference=fa-d19-*", "--format",
                                           "{{.Repository}}:{{.Tag}} {{.ID}}"))
    for service in ("api", "web", "render", "script"):
        tag, image = active[f"/fa-d19-{service}-1"]
        require(images.get(tag) == image, f"image changed for {service}")
    with urllib.request.urlopen("http://127.0.0.1:15273/api/health", timeout=8) as resp:
        require(json.load(resp).get("ok") is True, "health check failed")
    return mounted, used, active, images


def activations(root):
    events = {}
    for p in (root / "logs").glob("activated-*"):
        v = p.name.removeprefix("activated-")
        if VERSION.fullmatch(v):
            moment = dt.datetime.strptime(regular(p).read_text().strip(), "%Y-%m-%dT%H:%M:%SZ")
            events[v] = moment.replace(tzinfo=dt.timezone.utc).timestamp()
    return sorted(events.items(), key=lambda e: (e[1], *map(int, e[0].split("."))), reverse=True)


def unmapped(path, mounts):
    return not any(path.is_relative_to(m) or m.is_relative_to(path) for m in mounts)


def release_check(d):
    entries = manifest(d / "SHA256SUMS")
    require({"MERGED_COMMIT", "deploy/compose.host.yml"} <= entries.keys(), d)
    require(re.fullmatch("[a-f0-9]{40}", regular(d / "MERGED_COMMIT").read_text().strip()), d)
    files = set()
    for p in d.rglob("*"):
        require(not p.is_symlink() and not p.is_mount(), p)
        if not p.is_dir():
            files.add(regular(p).relative_to(d).as_posix())
    require(files == set(entries) | {"SHA256SUMS"}, f"unexpected release contents: {d}")
    verify(d, entries)


def compose_images(d):
    text = regular(d / "deploy/compose.host.yml").read_text()
    tags = set(IMAGE.findall(text))
    require(len(tags) == 4, f"unexpected compose file: {d}")
    return tags


def decide(root, events, now):
    current = events[0][0]
    mounted, used, active, images = inventory(root)
    require(unmapped(root / "backups", mounted), "backup tree is mounted by a container")
    protected = set(used)
    releases = root / "releases"
    retained = {v for v, _ in events[:3]}
    eligible = {v for v, t in events[3:] if now - t >= GRACE
                and (root / "backups" / f"pre-{v}" / "SHA256SUMS").is_file()}
    for v in retained:
        tags = compose_images(releases / v)
        require(tags <= images.keys(), f"missing rollback images: {v}")
        if v == current:
            require(tags <= {t for t, _ in active.values()}, "current does not match live stack")
    remove = []
    for d in sorted(releases.iterdir()):
        if not VERSION.fullmatch(d.name):
            continue
        require(d.is_dir() and not d.is_symlink(), d)
        if d.name in eligible and (d / "MERGED_COMMIT").is_file() and unmapped(d, mounted):
            remove.append(d)
            continue
        eligible.discard(d.name)
        for file in [d / "deploy/compose.host.yml", *d.glob("*Dockerfile"), *d.glob("patch/*Dockerfile")]:
            protected.update(IMAGE.findall(regular(file).read_text()))
    # Tags inherited by retained builds can become eligible on a later run.
    tags = sorted(tag for tag, image in images.items()
                  if re.fullmatch(r"fa-d19-(api|web):\d{8}\.\d+", tag)
                  and tag.split(":")[1] in eligible and not {tag, image} & protected)
    uploads = []
    for v in sorted(eligible):
        for folder in (root / "incoming" / v, root / "incoming" / v / "final"):
            for filename, receipt in (("candidate.tar.gz", "candidate.sha256"),
                                      ("web.tar.gz", "transfer.sha256")):
                file = folder / filename
                if file.exists() and unmapped(file, mounted):
                    require(folder.resolve() == folder and now - regular(file).stat().st_mtime >= GRACE,
                            f"unexpected or recent upload: {file}")
                    require(manifest(folder / receipt).get(filename) == sha(file), file)
                    uploads.append(file)
    return remove, uploads, tags


def rotate(root, apply=False):
    for part in ("backups", "releases", "logs", "incoming"):
        d = root / part
        require(d.is_dir() and d.resolve() == d, d)
    events = activations(root)
    if len(events) < 3 or os.readlink(root / "current") != "releases/" + events[0][0]:
        print("Deferred: waiting for successful activation and two rollback releases")
        return
    current = (root / "current").lstat()
    now = time.time()
    require(events[0][1] <= now, "future activation")
    shared = {}
    pending = []
    for i, (v, _) in enumerate(events):
        d = root / "backups" / f"pre-{v}"
        require(d.resolve() == d, d)
        if i < 2:
            regular(d / "data.tar")
        elif (d / "data.tar").exists():
            pending.append(d)
        elif (d / "data.tar.zst").exists():
            regular(d / "data.tar.zst")
            shared[raw_manifest(d)["data.tar"]] = d / "data.tar.zst"
        elif d.exists():
            raise RuntimeError(f"incomplete restore point: {d}")
    plan = decide(root, events, now)
    remove, uploads, tags = plan
    print(json.dumps({"apply": apply, "active": events[0][0], "compact": [d.name for d in pending],
                      "remove": [str(p.relative_to(root)) for p in remove + uploads],
                      "untag": tags}, sort_keys=True), flush=True)
    if not (pending or any(plan)):
        return
    for v, _ in events[:3]:
        release_check(root / "releases" / v)
    for d in remove:
        release_check(d)
    recent = [root / "backups" / f"pre-{v}" for v, _ in events[:2]]
    checked = {d: check_raw(d) for d in recent + pending}
    # A dependent tag or a transfer package can outlive its release directory.
    retiring = {d.name for d in remove}
    retiring.update(p.relative_to(root / "incoming").parts[0] for p in uploads)
    retiring.update(t.split(":")[1] for t in tags)
    points = [root / "backups" / f"pre-{v}" for v in sorted(retiring)]
    stored = {d: check_stored(d) for d in points if d not in checked}
    if not apply:
        return

    @contextlib.contextmanager
    def commit():
        with lock(root / "releases"):
            link = (root / "current").lstat()
            require(os.readlink(root / "current") == "releases/" + events[0][0]
                    and (link.st_ino, link.st_ctime_ns) == (current.st_ino, current.st_ctime_ns)
                    and events == activations(root), "deployment changed")
            require(plan == decide(root, events, now), "live dependencies changed")
            for d in recent:
                require(checked[d][0] == (stamp(d / "data.tar"), stamp(d / "SHA256SUMS")),
                        f"recent backup changed: {d}")
            yield

    for d in pending:
        state = compact(d, checked[d], shared, commit)
        if d in points:
            stored[d] = state
        print("Compacted", d.name, flush=True)
    if any(plan):
        with commit():
            for d, state in stored.items():
                require(stored_state(d, state) == state, f"restore point changed: {d}")
            for d in remove:
                release_check(d)
                shutil.rmtree(d)
            for file in uploads:
                file.unlink()
            for tag in tags:
                docker("image", "rm", "--no-prune", tag)
    print("Rotation complete", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="perform verified changes")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        with lock(ROOT / "backups"):
            rotate(ROOT, args.apply)
    except BlockingIOError:
        print("Deferred: deployment or housekeeping in progress")


if __name__ == "__main__":
    main()
