"""nsjail launch contract. Missing or misconfigured kernel isolation never runs user code."""
from __future__ import annotations

import math
import os
from pathlib import Path
import platform
import stat

BINARY = Path("/usr/local/bin/nsjail")
OUTPUT_MOUNT = Path("/run/foundry-sandbox")
OUTPUT_BYTES = 16 * 1024**2


def available():
    try:
        info = BINARY.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o022 or BINARY.is_symlink()
                or not os.access(BINARY, os.X_OK) or os.getuid() == 0):
            return False
        if OUTPUT_MOUNT.resolve() != OUTPUT_MOUNT or not os.access(OUTPUT_MOUNT, os.W_OK):
            return False
        mounts = Path("/proc/self/mountinfo").read_text().splitlines()
        matching = [line for line in mounts if line.split()[4] == str(OUTPUT_MOUNT)]
        fs = os.statvfs(OUTPUT_MOUNT)
        return (len(matching) == 1 and " - tmpfs " in matching[0]
                and {"nosuid", "nodev", "noexec"} <= set(matching[0].split()[5].split(","))
                and fs.f_blocks * fs.f_frsize == OUTPUT_BYTES
                and platform.machine() in {"x86_64", "aarch64"})
    except (OSError, ValueError, IndexError):
        return False


def command(executable, script, inputs, output, context, env, timeout):
    if not available() or not executable.is_relative_to("/usr"):
        raise ValueError("Linux runner needs nsjail, a dedicated 16 MiB tmpfs and system Python")
    denied = ["clone", "clone3", "socket", "socketpair", "connect", "bind", "listen", "accept",
              "accept4", "sendto", "sendmsg", "recvfrom", "recvmsg", "ptrace", "mount", "umount",
              "unshare", "setns", "bpf", "io_uring_setup", "io_uring_enter", "io_uring_register"]
    if platform.machine() == "x86_64":
        denied += ["fork", "vfork"]
    policy = "POLICY foundry { ERRNO(1) { " + ", ".join(denied) + " } } USE foundry DEFAULT ALLOW"
    # nsjail's empty mount namespace has no host root. Only a minimal worker image may serve /usr.
    args = [str(BINARY), "-Mo", "-Q", "--skip_setsid", "--iface_no_lo", "--disable_proc", "--cwd", "/output",
            "--time_limit", str(math.ceil(timeout) + 2), "--rlimit_cpu", str(math.ceil(timeout) + 1),
            "--rlimit_as", "512", "--rlimit_fsize", "16", "--rlimit_nofile", "64",
            "--seccomp_string", policy]
    # The container masks sensitive proc entries. Bind only the child status
    # file used by the bootstrap, without exposing the container's process tree.
    mounts = [(Path(p), p) for p in ("/proc/self/status", "/etc/ld.so.cache", "/usr", "/lib", "/lib64", "/bin", "/dev/null", "/dev/urandom")
              if Path(p).exists()]
    mounts.extend([(script, "/script.py"), (Path(__file__).parents[1] / "runner_entry.py", "/runner_entry.py")])
    mounts.extend((path, "/" + path.name) for path in inputs)
    if context:
        mounts.append((context, "/context.json"))
        env["FOUNDRY_CONTEXT"] = "/context.json"
    for source, target in mounts:
        if ":" in str(source):
            raise ValueError("invalid sandbox mount path")
        args.extend(["--bindmount_ro", f"{source}:{target}"])
    args.extend(["--bindmount", f"{output}:/output"])
    env.update(HOME="/output", TMPDIR="/output", FOUNDRY_INPUTS="/inputs",
               FOUNDRY_UPLOADS="/uploads", FOUNDRY_OUTPUTS="/output", LANG="C.UTF-8", LC_ALL="C.UTF-8")
    for key, value in env.items():
        args.extend(["--env", f"{key}={value}"])
    return [*args, "--", str(executable), "-I", "-S", "-B", "/script.py"]
