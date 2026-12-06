"""Restricted project terminal used by the local model tool-calling loop."""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Iterator

from dotenv import load_dotenv


class TerminalExecutionError(RuntimeError):
    """Raised when a terminal command cannot be safely started."""


class WorkspaceTerminal:
    """Run commands in a local shell with the project as the only writable host directory.

    Linux bubblewrap is required. Network access is blocked in isolated mode and
    shared from the host in lab mode. Secret and runtime data paths stay hidden.
    """

    def __init__(self, workspace: str | Path | None = None) -> None:
        self.workspace = Path(workspace or Path(__file__).resolve().parents[1]).resolve()
        load_dotenv(dotenv_path=self.workspace / ".env", override=False)
        self.bwrap = shutil.which("bwrap")
        self.mode = os.getenv("CTF_TERMINAL_MODE", "isolated").strip().lower()

    @property
    def network_enabled(self) -> bool:
        return self.mode == "lab"

    def run(self, command: str, cwd: str = ".") -> str:
        if not isinstance(command, str) or not command.strip():
            raise ValueError("command must be a non-empty shell command")
        if len(command) > 2000:
            raise ValueError("command exceeds 2000 characters")
        if self.mode not in {"isolated", "lab"}:
            raise TerminalExecutionError(
                "CTF_TERMINAL_MODE must be either 'isolated' or 'lab'."
            )
        if not self.bwrap:
            raise TerminalExecutionError(
                "Workspace terminal requires bubblewrap (bwrap) on Linux. "
                "Install bubblewrap to enable isolated command execution."
            )

        requested_cwd = Path(cwd)
        host_cwd = (
            (self.workspace / requested_cwd).resolve()
            if not requested_cwd.is_absolute()
            else requested_cwd.resolve()
        )
        if not host_cwd.is_relative_to(self.workspace):
            raise ValueError("cwd must stay inside the project workspace")
        relative_cwd = host_cwd.relative_to(self.workspace)
        if any(
            part in {".aws", ".data"} or part.startswith(".env")
            for part in relative_cwd.parts
        ):
            raise ValueError("cwd cannot be inside a hidden secrets directory")

        timeout_seconds = int(os.getenv("CTF_TERMINAL_TIMEOUT", "30"))
        output_limit = int(os.getenv("CTF_TERMINAL_OUTPUT_CHARS", "4000"))
        secret_files, secret_directories = self._secret_mounts()
        if self.network_enabled:
            print(f"\n[CTF lab terminal] $ {command}", flush=True)
        network_filter_context = nullcontext(None) if self.network_enabled else self._network_filter()
        try:
            with network_filter_context as network_filter:
                args = [
                    self.bwrap,
                    "--die-with-parent",
                    "--new-session",
                    "--unshare-user",
                    "--unshare-pid",
                    "--unshare-ipc",
                    "--unshare-uts",
                    "--clearenv",
                    "--ro-bind-try", "/usr", "/usr",
                    "--ro-bind-try", "/bin", "/bin",
                    "--ro-bind-try", "/lib", "/lib",
                    "--ro-bind-try", "/lib64", "/lib64",
                    "--proc", "/proc",
                    "--dev", "/dev",
                    "--tmpfs", "/tmp",
                    "--dir", "/workspace",
                    "--bind", str(self.workspace), "/workspace",
                    "--chdir",
                    "/workspace" if relative_cwd == Path(".") else f"/workspace/{relative_cwd.as_posix()}",
                    "--setenv", "PATH", "/workspace/.venv/bin:/usr/local/bin:/usr/bin:/bin",
                    "--setenv", "HOME", "/tmp",
                    "--setenv", "LANG", "C.UTF-8",
                    "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
                ]
                for relative_path in secret_directories:
                    args.extend(["--tmpfs", f"/workspace/{relative_path}"])
                for relative_path in secret_files:
                    args.extend(["--ro-bind", "/dev/null", f"/workspace/{relative_path}"])
                if network_filter is not None:
                    args.extend(["--seccomp", str(network_filter.fileno())])
                args.extend(["/bin/sh", "-c", command])

                completed = subprocess.run(
                    args,
                    cwd=self.workspace,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_seconds,
                    check=False,
                    pass_fds=(network_filter.fileno(),) if network_filter is not None else (),
                    env={
                        "PATH": "/workspace/.venv/bin:/usr/local/bin:/usr/bin:/bin",
                        "HOME": "/tmp",
                        "LANG": "C.UTF-8",
                        "PYTHONDONTWRITEBYTECODE": "1",
                    },
                )
        except TerminalExecutionError:
            raise
        except subprocess.TimeoutExpired as exc:
            output = exc.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            return f"Command timed out after {timeout_seconds} seconds.\n{output}"[:output_limit]
        except OSError as exc:
            raise TerminalExecutionError(f"Could not start workspace terminal: {exc}") from exc

        output = completed.stdout or ""
        if len(output) > output_limit:
            output = output[:output_limit] + "\n[output truncated]"
        if self.network_enabled and output:
            print(output.rstrip(), flush=True)
        return f"exit_code={completed.returncode}\n{output}"

    def write_file(self, path: str, content: str) -> str:
        """Write UTF-8 text to a workspace file without shell quoting."""
        if not isinstance(path, str) or not path.strip():
            raise ValueError("path must be a non-empty relative path")
        if not isinstance(content, str):
            raise ValueError("content must be text")
        if len(content) > 50000:
            raise ValueError("file content exceeds the 50000 character limit")
        relative_path = Path(path)
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError("path must stay inside the project workspace")
        if any(
            part in {".aws", ".data"} or part.startswith(".env")
            for part in relative_path.parts
        ):
            raise ValueError("writing to hidden secrets or runtime data paths is not allowed")

        target = self.workspace / relative_path
        resolved_parent = target.parent.resolve()
        if not resolved_parent.is_relative_to(self.workspace):
            raise ValueError("path must stay inside the project workspace")
        if target.is_symlink():
            raise ValueError("refusing to overwrite a symbolic link")
        if target.exists() and not target.is_file():
            raise ValueError("path must refer to a regular file")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {relative_path.as_posix()}"

    def _secret_mounts(self) -> tuple[list[str], list[str]]:
        """Find secrets and runtime database paths to hide inside the sandbox."""
        files: list[str] = []
        directories: list[str] = []
        protected_parents: list[Path] = []
        for path in self.workspace.rglob("*"):
            if any(parent in path.parents for parent in protected_parents):
                continue
            if path.name not in {".aws", ".data"} and not path.name.startswith(".env"):
                continue
            if path.is_symlink():
                raise TerminalExecutionError(
                    f"Cannot start terminal while secret path {path.name!r} is a symlink."
                )
            relative_path = path.relative_to(self.workspace).as_posix()
            if path.is_dir():
                directories.append(relative_path)
                protected_parents.append(path)
            elif path.is_file():
                files.append(relative_path)
        directories.sort(key=lambda item: (item.count("/"), item))
        files.sort(key=lambda item: (item.count("/"), item))
        return files, directories

    @staticmethod
    @contextmanager
    def _network_filter() -> Iterator[object]:
        """Build a libseccomp filter that rejects socket and network syscalls."""
        library_path = ctypes.util.find_library("seccomp")
        if not library_path:
            raise TerminalExecutionError(
                "Workspace terminal requires libseccomp to disable network access."
            )
        lib = ctypes.CDLL(library_path, use_errno=True)
        lib.seccomp_init.argtypes = [ctypes.c_uint32]
        lib.seccomp_init.restype = ctypes.c_void_p
        lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
        lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
        lib.seccomp_rule_add.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32
        ]
        lib.seccomp_rule_add.restype = ctypes.c_int
        lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.seccomp_export_bpf.restype = ctypes.c_int
        lib.seccomp_release.argtypes = [ctypes.c_void_p]

        # libseccomp actions: ALLOW = 0x7fff0000; ERRNO(EPERM) = 0x00050001.
        context = lib.seccomp_init(0x7FFF0000)
        if not context:
            raise TerminalExecutionError("Could not initialize the network syscall filter.")
        try:
            with tempfile.TemporaryFile() as filter_file:
                for name in (
                    "socket", "socketpair", "connect", "accept", "accept4", "bind",
                    "listen", "sendto", "recvfrom", "sendmsg", "recvmsg", "recvmmsg",
                    "sendmmsg", "io_uring_setup", "io_uring_enter", "io_uring_register",
                ):
                    syscall_number = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
                    if syscall_number < 0:
                        continue
                    result = lib.seccomp_rule_add(context, 0x00050001, syscall_number, 0)
                    if result != 0:
                        raise TerminalExecutionError(
                            f"Could not block network syscall {name} (libseccomp error {result})."
                        )
                if lib.seccomp_export_bpf(context, filter_file.fileno()) != 0:
                    raise TerminalExecutionError("Could not create the network syscall filter.")
                filter_file.seek(0)
                yield filter_file
        finally:
            lib.seccomp_release(context)
