# SPDX-FileCopyrightText: 2026 Marc Jose <marc@hahn-jose.de>
# SPDX-License-Identifier: MIT
"""Calls Git and other programs, and knows where the configuration of the user is."""

import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import SetupError

SYSTEMS = {"win32": "windows", "darwin": "macos"}
# Git sets these for its hooks. They would lead every call to the repository of the hook.
REPOSITORY = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX")


def system() -> str:
    return SYSTEMS.get(sys.platform, "linux")


def home() -> Path:
    # Git takes HOME, also on Windows, where Python would take USERPROFILE.
    return Path(os.environ.get("HOME") or Path.home())


def find_program(name: str, folders: str | None = None) -> str | None:
    """The path of a program. Unlike shutil.which, never one in the current folder: Windows looks
    there first, and a cloned repository could bring its own git.exe."""
    if Path(name).is_absolute():
        return name if Path(name).is_file() else None
    endings = os.environ.get("PATHEXT", ".EXE").split(os.pathsep) if system() == "windows" else [""]
    for folder in (os.environ.get("PATH", "") if folders is None else folders).split(os.pathsep):
        for ending in endings if Path(folder).is_absolute() else ():
            file = Path(folder, f"{name}{ending}")
            if file.is_file() and os.access(file, os.X_OK):
                return str(file)
    return None


def run(*command: str, cwd: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Runs a program without a shell. A missing one gives the code 127."""
    program = find_program(command[0])
    if program is None:
        return subprocess.CompletedProcess(command, 127, "", f"{command[0]} is not installed")
    environment = {name: value for name, value in os.environ.items() if name not in REPOSITORY}
    return subprocess.run([program, *command[1:]], cwd=cwd, input=stdin, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=environment)


def git(*arguments: str, cwd: Path | None = None, stdin: str | None = None) -> str:
    result = run("git", *arguments, cwd=cwd, stdin=stdin)
    if result.returncode:
        raise SetupError(f"git {arguments[0]}: {result.stderr.strip() or 'failed'}")
    return result.stdout


def version() -> tuple[int, int]:
    if not find_program("git"):
        raise SetupError("Git is not installed: https://git-scm.com/downloads")
    found = re.search(r"(\d+)\.(\d+)", git("--version"))
    return int(found[1]), int(found[2])


def has_program(name: str) -> bool:
    # The helpers for logins are in a folder of Git, not in PATH.
    return bool(find_program(name) or find_program(name, git("--exec-path").strip()))


def normal(key: str) -> str:
    """The name as Git compares it: only the part in the middle keeps upper and lower case."""
    section, _, rest = key.partition(".")
    middle, dot, name = rest.rpartition(".")
    return f"{section.lower()}.{middle}{dot}{name.lower()}"


@dataclass(frozen=True)
class Value:
    key: str
    value: str
    file: Path


def visible(key: str, value: str) -> str:
    """The setting for the output. A command, or a helper for logins with options, may hold a secret."""
    hidden = value.startswith("!") or key.lower().startswith("credential.") and " " in value.strip()
    return f"{key} = {'(a command, not shown)' if hidden else value}"


def values(repository: Path | None) -> list[Value]:
    """Everything set for the user, and for the repository if there is one, in the order of Git."""
    scopes = ("global", "local", "worktree") if repository else ("global",)
    with tempfile.TemporaryDirectory() as empty:
        cwd = repository or Path(empty)
        output = git("config", "--list", "--includes", "--show-scope", "--show-origin", "-z", cwd=cwd)
    found, fields = [], output.split("\0")
    for scope, origin, entry in zip(fields[::3], fields[1::3], fields[2::3], strict=False):
        if scope in scopes:
            key, newline, value = entry.partition("\n")
            # A name without a value means true.
            file = cwd / origin.removeprefix("file:")
            found.append(Value(normal(key), value if newline else "true", file.resolve()))
    return found


def global_files() -> list[Path]:
    """The files with the configuration of the user, in the order in which Git reads them."""
    chosen = os.environ.get("GIT_CONFIG_GLOBAL")
    if chosen is not None:
        if not chosen or Path(chosen) == Path(os.devnull):
            raise SetupError("GIT_CONFIG_GLOBAL turns the global configuration off. Unset it first.")
        return [Path(chosen)]
    files = [file for file in (config_folder() / "config", home() / ".gitconfig") if file.exists()]
    return files or [home() / ".gitconfig"]


def config_folder() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config") / "git"
