# SPDX-FileCopyrightText: 2026 Marc Jose <marc@hahn-jose.de>
# SPDX-License-Identifier: MIT
"""The file that gh-git-setup writes, and the lines with which the user's own file includes it."""

import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from .errors import SetupError
from .git import git, home, normal

HEADER = """\
# Written by gh-git-setup, which replaces this file. Do not change it: put your own values into
# your own configuration, where they win. gh git-setup --remove takes everything back.
"""
MARK = "# Added by gh-git-setup:"
Settings = dict[str, list[str]]


def text(value) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
    plain = value and value == value.strip() and not set(value) & set('#;"\\\n\t')
    return value if plain else f'"{escaped}"'


def section(key: str) -> tuple[str, str]:
    """The line [section "middle"] and the last part of a name."""
    first, _, rest = key.partition(".")
    middle, dot, name = rest.rpartition(".")
    if not dot:
        return f"[{first}]", name
    middle = middle.replace("\\", "\\\\").replace('"', '\\"')
    return f'[{first} "{middle}"]', name


def render(blocks: list[tuple[str, Settings]]) -> str:
    """The text of a file; each block has a comment and its settings."""
    lines = [HEADER]
    for comment, settings in blocks:
        lines += [f"# {line}\n" for line in comment.splitlines()]
        current = None
        for key, entries in settings.items():
            title, name = section(key)
            if title != current:
                lines.append(f"{title}\n")
                current = title
            lines += [f"\t{name} = {quote(entry)}\n" for entry in entries]
        lines.append("\n")
    return "".join(lines).rstrip("\n") + "\n"


def read(file: Path) -> Settings:
    """The settings in a file that was written before."""
    found: Settings = {}
    if file.exists():
        for entry in filter(None, git("config", "--file", str(file), "--list", "-z").split("\0")):
            key, _, value = entry.partition("\n")
            found.setdefault(normal(key), []).append(value)
    return found


def write(file: Path, content: str) -> None:
    """Replaces a file at once, so that nobody finds half of it. A link stays a link."""
    file = file.resolve()
    file.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=file.parent, prefix=".gh-git-setup-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as new:
            new.write(content)
        if file.exists():
            shutil.copymode(file, name)
        os.replace(name, file)
    except BaseException:
        os.unlink(name)
        raise


def back_up(file: Path) -> None:
    """Copies the user's file next to it, with the same rights."""
    file = file.resolve()
    shutil.copy2(file, file.with_name(f"{file.name}.before-gh-git-setup-{datetime.now():%Y%m%d-%H%M%S}"))


def shown(path: Path) -> str:
    """A path as Git reads it on every system, short if it is in the home folder."""
    path, start = Path(os.path.abspath(path)), Path(os.path.abspath(home()))
    if path.is_relative_to(start):
        return f"~/{path.relative_to(start).as_posix()}"
    return path.as_posix()


def content(file: Path) -> str:
    try:
        with file.open(encoding="utf-8", newline="") as lines:
            return lines.read()
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError as error:
        raise SetupError(f"{file} is not in UTF-8, so gh-git-setup leaves it alone.") from error


def lines(target: str, title: str, first: bool) -> str:
    note = "the values below win over it" if first else "for these repositories, it wins over the values above"
    return f"{MARK} {note}\n{title}\n\tpath = {quote(target)}\n"


def included(file: Path, title: str, target: str) -> bool:
    key = f"{section_name(title)}.path"
    return target in read(file).get(normal(key), [])


def section_name(title: str) -> str:
    """The name for a line such as [includeIf "gitdir:~/work/"]."""
    return title.strip("[]").replace(' "', ".", 1).removesuffix('"')


def include(file: Path, block: str, first: bool) -> None:
    """Puts the block at the start or the end of the user's file; the rest stays as it is."""
    old = content(file)
    ending = "\r\n" if "\r\n" in old else "\n"
    block = block.replace("\n", ending)
    if first:
        # Git allows a byte order mark only at the very start.
        mark = "\ufeff" if old.startswith("\ufeff") else ""
        rest = old.removeprefix(mark)
        write(file, mark + block + (ending + rest if rest else ""))
    else:
        write(file, old + (ending if old and not old.endswith("\n") else "") + (ending if old else "") + block)


def exclude(file: Path, block: str) -> None:
    """Takes the block out again, with the empty line that came with it."""
    old = content(file)
    ending = "\r\n" if "\r\n" in old else "\n"
    block = block.replace("\n", ending)
    start = old.find(block)
    if start < 0:
        return
    before, after = old[:start], old[start + len(block):]
    if before.strip("\ufeff"):
        before = before.removesuffix(ending) if before.endswith(ending * 2) else before
    else:
        after = after.removeprefix(ending)
    write(file, before + after)
