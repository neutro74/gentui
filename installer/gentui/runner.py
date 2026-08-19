"""Command execution, logging and chroot plumbing."""
from __future__ import annotations

import os
import shlex
import subprocess
import time
from typing import Callable, Sequence

OutputCb = Callable[[str], None]


class StepError(RuntimeError):
    """A command failed in a way that should abort the install."""

    def __init__(self, message: str, *, cmd: str = "", code: int = 0, tail: str = ""):
        super().__init__(message)
        self.cmd = cmd
        self.code = code
        self.tail = tail


class Runner:
    """Runs commands, streams their output, and records a full transcript.

    In dry_run mode nothing is executed; commands are logged instead, which
    lets the whole pipeline be exercised safely.
    """

    def __init__(self, root: str = "/mnt/gentoo", *, dry_run: bool = False,
                 on_output: OutputCb | None = None,
                 logfile: str = "/tmp/gentui-install.log"):
        self.root = root
        self.dry_run = dry_run
        self.on_output = on_output or (lambda s: None)
        self.logfile = logfile
        self._log_fh = None
        self._mounts: list[str] = []
        try:
            self._log_fh = open(logfile, "a", buffering=1)
        except OSError:
            self._log_fh = None

    # ------------------------------------------------------------- logging --
    def log(self, line: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        if self._log_fh:
            try:
                self._log_fh.write(f"[{stamp}] {line}\n")
            except OSError:
                pass
        self.on_output(line)

    def close(self) -> None:
        if self._log_fh:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None

    # ------------------------------------------------------------ commands --
    def run(self, cmd: Sequence[str] | str, *, check: bool = True,
            cwd: str | None = None, env: dict | None = None,
            quiet: bool = False, input_text: str | None = None,
            timeout: int | None = None) -> tuple[int, str]:
        """Run a command, streaming output. Returns (exit_code, output)."""
        shell = isinstance(cmd, str)
        pretty = cmd if shell else " ".join(shlex.quote(c) for c in cmd)
        self.log(f"$ {pretty}")
        if self.dry_run:
            return 0, ""

        full_env = os.environ.copy()
        full_env.setdefault("LC_ALL", "C")
        if env:
            full_env.update(env)

        try:
            proc = subprocess.Popen(
                cmd, shell=shell, cwd=cwd, env=full_env,
                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, errors="replace",
            )
        except OSError as exc:
            if check:
                raise StepError(f"Could not run {pretty}: {exc}", cmd=pretty) from exc
            return 127, str(exc)

        if input_text is not None and proc.stdin:
            try:
                proc.stdin.write(input_text)
                proc.stdin.close()
            except OSError:
                pass

        lines: list[str] = []
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            lines.append(line)
            if not quiet:
                self.log(line)
        code = proc.wait(timeout=timeout)
        out = "\n".join(lines)
        if code != 0:
            tail = "\n".join(lines[-15:])
            if check:
                raise StepError(
                    f"Command failed (exit {code}): {pretty}",
                    cmd=pretty, code=code, tail=tail)
            self.log(f"  (non-fatal, exit {code})")
        return code, out

    def capture(self, cmd: Sequence[str] | str, *, check: bool = False) -> str:
        """Run quietly and return stdout."""
        _, out = self.run(cmd, check=check, quiet=True)
        return out

    # -------------------------------------------------------------- chroot --
    def chroot(self, script: str, *, check: bool = True, quiet: bool = False,
               env: dict | None = None, timeout: int | None = None) -> tuple[int, str]:
        """Run a bash snippet inside the target root."""
        prelude = "set -o pipefail; "
        envstr = ""
        if env:
            envstr = " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items()) + " "
        cmd = ["chroot", self.root, "/bin/bash", "-c", prelude + envstr + script]
        return self.run(cmd, check=check, quiet=quiet, timeout=timeout)

    # -------------------------------------------------------------- mounts --
    def mount(self, source: str, target: str, *, fstype: str = "",
              options: str = "", bind: bool = False, rbind: bool = False,
              make_rslave: bool = False) -> None:
        os.makedirs(target, exist_ok=True) if not self.dry_run else None
        cmd = ["mount"]
        if rbind:
            cmd.append("--rbind")
        elif bind:
            cmd.append("--bind")
        if fstype:
            cmd += ["-t", fstype]
        if options:
            cmd += ["-o", options]
        cmd += [source, target]
        self.run(cmd)
        self._mounts.append(target)
        if make_rslave:
            self.run(["mount", "--make-rslave", target], check=False)

    def mount_pseudo(self) -> None:
        """Bind the host's /proc, /sys, /dev and friends into the target."""
        r = self.root
        self.run(["mount", "--types", "proc", "/proc", f"{r}/proc"], check=False)
        self._mounts.append(f"{r}/proc")
        for src, dst in (("/sys", f"{r}/sys"), ("/dev", f"{r}/dev"),
                         ("/run", f"{r}/run")):
            self.run(["mount", "--rbind", src, dst], check=False)
            self.run(["mount", "--make-rslave", dst], check=False)
            self._mounts.append(dst)

    def umount_all(self) -> None:
        """Unmount everything we mounted, deepest path first."""
        for target in sorted(set(self._mounts), key=len, reverse=True):
            self.run(["umount", "-R", "-l", target], check=False, quiet=True)
        self._mounts.clear()

    # --------------------------------------------------------------- files --
    def write_file(self, path: str, content: str, *, mode: int = 0o644,
                   in_root: bool = True) -> None:
        full = os.path.join(self.root, path.lstrip("/")) if in_root else path
        self.log(f"  write {full} ({len(content)} bytes)")
        if self.dry_run:
            return
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(content)
        os.chmod(full, mode)

    def append_file(self, path: str, content: str, *, in_root: bool = True) -> None:
        full = os.path.join(self.root, path.lstrip("/")) if in_root else path
        self.log(f"  append {full}")
        if self.dry_run:
            return
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a") as fh:
            fh.write(content)

    def makedirs(self, path: str, *, in_root: bool = True) -> None:
        full = os.path.join(self.root, path.lstrip("/")) if in_root else path
        if self.dry_run:
            self.log(f"  mkdir -p {full}")
            return
        os.makedirs(full, exist_ok=True)

    def exists(self, path: str, *, in_root: bool = True) -> bool:
        full = os.path.join(self.root, path.lstrip("/")) if in_root else path
        return os.path.exists(full)
