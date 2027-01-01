"""Real tar/zstd round trips with an isolated release tree, never the host Docker socket."""
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from deploy import rotate as r


def sums(directory, names, file="SHA256SUMS"):
    (directory / file).write_text("".join(f"{r.sha(directory / n)}  {n}\n" for n in names))


@pytest.fixture
def host(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    now = dt.datetime.now(dt.timezone.utc)
    for name in ["logs", "backups", "releases", "incoming"]:
        (root / name).mkdir()
    images = {}
    for i in range(1, 6):
        v = f"20270101.{i}"
        date = now - dt.timedelta(days=5-i, seconds=120)
        (root / f"logs/activated-{v}").write_text(date.strftime("%Y-%m-%dT%H:%M:%SZ\n"))
        d = root / "releases" / v
        (d / "deploy").mkdir(parents=True)
        (d / "MERGED_COMMIT").write_text(str(i) * 40)
        (d / "release-api.Dockerfile").write_text("FROM fa-d19-api:20270101.2\n")
        tags = [f"fa-d19-api:{v}", f"fa-d19-web:{v}",
                "fa-d19-script:20261230.1", "fa-d19-render:20261230.1"]
        images.update({t: "id-" + t for t in tags})
        (d / "deploy/compose.host.yml").write_text("".join(f"    image: {t}\n" for t in tags))
        sums(d, ["MERGED_COMMIT", "release-api.Dockerfile", "deploy/compose.host.yml"])
        b = root / "backups" / f"pre-{v}"
        b.mkdir(mode=0o700)
        with tarfile.open(b / "data.tar", "w") as tar:
            data = b"same content" if i < 3 else str(i).encode()
            info = tarfile.TarInfo("var/ledger.csv")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        (b / "foundry.dump").write_bytes(bytes([i]))
        sums(b, ["data.tar", "foundry.dump"])
        a = root / "incoming" / v
        a.mkdir()
        (a / "candidate.tar.gz").write_bytes(b"old upload")
        os.utime(a / "candidate.tar.gz", (date.timestamp(),) * 2)
        sums(a, ["candidate.tar.gz"], "candidate.sha256")
        (a / "services.before").touch()
    (root / "current").symlink_to("releases/20270101.5")
    active = {t: (t, images[t]) for t in tags}
    mounted, used, removed = set(), set(tags), []
    monkeypatch.setattr(r, "inventory", lambda p: (mounted, used, active, images))

    def docker(*args):
        assert args[:3] == ("image", "rm", "--no-prune")
        removed.append(args[3])
        del images[args[3]]

    monkeypatch.setattr(r, "docker", docker)
    return root, mounted, used, removed


needs_zstd = pytest.mark.skipif(not shutil.which("zstd"), reason="DevWorker requires zstd")


@needs_zstd
def test_rollover_keeps_restore_points_dependent_images_and_two_rollbacks(host):
    root, mounts, used, removed = host
    used.add("id-fa-d19-web:20270101.1")
    backups = sorted((root / "backups").iterdir())
    raw = [(b / "data.tar").read_bytes() for b in backups]
    r.rotate(root)
    assert all((b / "data.tar").exists() for b in backups) and not removed
    r.rotate(root, apply=True)
    assert sorted(d.name for d in (root / "releases").iterdir()) == ["20270101.3", "20270101.4", "20270101.5"]
    assert removed == ["fa-d19-api:20270101.1", "fa-d19-web:20270101.2"]
    assert (backups[0] / "data.tar.zst").samefile(backups[1] / "data.tar.zst")
    for i, b in enumerate(backups):
        r.verify(b, r.manifest(b / "SHA256SUMS"))
        if i < 3:
            assert not (b / "data.tar").exists()
            assert subprocess.check_output(["zstd", "-qdc", b / "data.tar.zst"]) == raw[i]
            assert (b / "RESTORE.txt").exists()
        else:
            assert (b / "data.tar").read_bytes() == raw[i]
        assert (b / "foundry.dump").read_bytes() == bytes([i+1])
    assert (root / "incoming/20270101.1/services.before").exists()
    assert not (root / "incoming/20270101.1/candidate.tar.gz").exists()
    assert (root / "incoming/20270101.4/candidate.tar.gz").exists()
    r.rotate(root, apply=True)
    assert len(removed) == 2


@pytest.mark.parametrize("file", [
    "backups/pre-20270101.5/foundry.dump", "backups/pre-20270101.1/data.tar",
    "releases/20270101.4/deploy/compose.host.yml", "releases/20270101.1/unexpected",
    "incoming/20270101.1/candidate.tar.gz",
])
def test_invalid_artifact_prevents_removal(host, file):
    root, _, _, removed = host
    (root / file).write_bytes(b"damaged")
    with pytest.raises(RuntimeError):
        r.rotate(root, apply=True)
    assert not removed
    assert len(list((root / "releases").iterdir())) == 5
    assert len(list(root.glob("backups/*/data.tar"))) == 5


def test_during_switch_does_nothing(host):
    root, _, _, removed = host
    (root / "logs/activated-20270101.5").unlink()
    r.rotate(root, apply=True)
    assert len(list(root.glob("backups/*/data.tar"))) == 5 and not removed


def test_mount_grace_and_unpublished_images(host):
    root, mounted, _, _ = host
    mounted.add(root / "releases/20270101.1/migrations")
    events = r.activations(root)
    assert not any(r.decide(root, events, events[3][1]+20))
    dirs, _, tags = r.decide(root, events, events[0][1])
    assert dirs == [root / "releases/20270101.2"]
    assert tags == ["fa-d19-web:20270101.2"]


@needs_zstd
def test_switch_while_compressing_preserves_raw(host, monkeypatch):
    root, _, _, removed = host
    check = r.check_compressed

    def switch(archive, digest):
        check(archive, digest)
        (root / "current").unlink()
        (root / "current").symlink_to("releases/20270101.4")

    monkeypatch.setattr(r, "check_compressed", switch)
    with pytest.raises(RuntimeError, match="deployment changed"):
        r.rotate(root, apply=True)
    assert len(list(root.glob("backups/*/data.tar"))) == 5 and not removed


@needs_zstd
def test_interrupt_after_manifest_switch_is_resumable(host, monkeypatch):
    root, _, _, _ = host
    b = root / "backups/pre-20270101.1"
    unlink = Path.unlink

    def interrupt(path, *args, **kwargs):
        if path == b / "data.tar":
            raise InterruptedError()
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", interrupt)
        with pytest.raises(InterruptedError):
            r.rotate(root, apply=True)
    r.verify(b, r.manifest(b / "SHA256SUMS"))
    r.verify(b, r.raw_manifest(b))
    r.rotate(root, apply=True)
    assert not (b / "data.tar").exists()


def test_symlink_and_outside_manifest_rejected(host):
    root, _, _, _ = host
    b = root / "backups/pre-20270101.1"
    (b / "SHA256SUMS").write_text("a" * 64 + "  ../secret\n")
    with pytest.raises(RuntimeError, match="unsafe"):
        r.rotate(root, apply=True)
    (b / "SHA256SUMS").unlink()
    (b / "SHA256SUMS").symlink_to("../pre-20270101.2/SHA256SUMS")
    with pytest.raises(RuntimeError):
        r.rotate(root, apply=True)


@needs_zstd
def test_corrupt_shared_archive_does_not_replace_good_input(host):
    root, _, _, _ = host
    first = root / "backups/pre-20270101.1"
    second = root / "backups/pre-20270101.2"
    raw = (second / "data.tar").read_bytes()
    r.compact(first, r.check_raw(first), {}, contextlib.nullcontext)
    (first / "data.tar.zst").chmod(0o600)
    (first / "data.tar.zst").write_bytes(b"broken")
    (first / "data.tar.zst").chmod(0o400)
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        r.rotate(root, apply=True)
    assert (second / "data.tar").read_bytes() == raw


@pytest.fixture
def archived(host):
    root, mounted, _, removed = host
    release = root / "releases/20270101.1"
    upload = root / "incoming/20270101.1/candidate.tar.gz"
    b = root / "backups/pre-20270101.1"
    # A first run compacts the backups but cannot retire the mounted releases.
    mounted.update([release, root / "releases/20270101.2"])
    r.rotate(root, apply=True)
    mounted.clear()
    assert not (b / "data.tar").exists() and not removed
    return root, removed, release, upload, b


@needs_zstd
@pytest.mark.parametrize("damage", ["dump", "archive", "missing-entry", "wrong-content", "tags-only"])
def test_compacted_point_must_still_verify_before_retirement(archived, damage):
    root, removed, release, upload, b = archived
    if damage in ("dump", "tags-only"):
        (b / "foundry.dump").write_bytes(b"damaged")
        if damage == "tags-only":
            shutil.rmtree(release)
            upload.unlink()
    elif damage == "archive":
        (b / "data.tar.zst").unlink()
        (b / "data.tar.zst").write_bytes(b"damaged")
    elif damage == "missing-entry":
        sums(b, ["data.tar.zst", "SHA256SUMS.original", "RESTORE.txt"])
    else:
        (b / "data.tar.zst").unlink()
        shutil.copyfile(root / "backups/pre-20270101.3/data.tar.zst", b / "data.tar.zst")
        sums(b, ["foundry.dump", "data.tar.zst", "SHA256SUMS.original", "RESTORE.txt"])

    for apply in (True, False):
        with pytest.raises(RuntimeError):
            r.rotate(root, apply=apply)
    assert not removed and (root / "releases/20270101.2").exists()
    if damage != "tags-only":
        assert release.exists() and upload.exists()


@needs_zstd
def test_verified_point_can_change_before_the_deployment_lock(archived, monkeypatch):
    root, removed, release, upload, b = archived
    lock = r.lock

    @contextlib.contextmanager
    def change_before_lock(path):
        (b / "foundry.dump").write_bytes(b"changed")
        with lock(path):
            yield

    monkeypatch.setattr(r, "lock", change_before_lock)
    with pytest.raises(RuntimeError, match="restore point changed"):
        r.rotate(root, apply=True)
    assert not removed and release.exists() and upload.exists()


@needs_zstd
def test_verified_compacted_point_allows_later_cleanup(archived):
    root, removed, release, upload, b = archived
    r.rotate(root, apply=True)
    assert removed and not release.exists() and not upload.exists()
    r.verify(b, r.manifest(b / "SHA256SUMS"))


def test_incomplete_restore_point(host, monkeypatch):
    root, _, _, _ = host
    monkeypatch.setattr(r, "inventory", lambda _: pytest.fail("must check backups first"))
    (root / "backups/pre-20270101.3/data.tar").unlink()
    with pytest.raises(RuntimeError, match="incomplete"):
        r.rotate(root, apply=True)


def test_deployment_lock_blocks_other_writers(host):
    root, _, _, _ = host
    with r.lock(root / "releases"), pytest.raises(BlockingIOError):
        with r.lock(root / "releases"):
            pytest.fail("a concurrent writer acquired the deployment lock")


def test_mounted_backup_tree_is_never_rewritten(host):
    root, mounted, _, _ = host
    mounted.add(root / "backups/pre-20270101.1")
    with pytest.raises(RuntimeError, match="mounted"):
        r.rotate(root, apply=True)
    assert len(list(root.glob("backups/*/data.tar"))) == 5


@pytest.mark.parametrize("failure", ["unhealthy", "different-image", "api-down"])
def test_real_inventory_gates(failure, tmp_path, monkeypatch):
    tags = {service: f"fa-d19-{service}:20270101.5"
            for service in ("api", "web", "render", "script", "db", "redis")}

    def docker(*args):
        if args[0] == "ps":
            return list(tags)
        if args[0] == "inspect":
            return [json.dumps([f"/fa-d19-{s}-1", tag, s, 0, True,
                                {"Status": "unhealthy" if s == "api" and failure == "unhealthy" else "healthy"},
                                []]) for s, tag in tags.items()]
        assert args[:2] == ("image", "ls")
        return [f"{t} {s}" for s, t in tags.items() if s != "web" or failure != "different-image"]

    monkeypatch.setattr(r, "docker", docker)
    monkeypatch.setattr(r.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(b'{"ok": false}'))
    match = {"unhealthy": "fa-d19-api", "different-image": "image changed", "api-down": "health check"}
    with pytest.raises(RuntimeError, match=match[failure]):
        r.inventory(tmp_path)
