# SPDX-FileCopyrightText: 2026 Marc Jose <marc@hahn-jose.de>
# SPDX-License-Identifier: MIT
"""Command line interface."""

import argparse
import contextlib
import os
import shutil
import sys
from pathlib import Path

from . import __version__, git, identity
from .errors import SetupError
from .plan import (
    SIGNING,
    Options,
    Plan,
    Scope,
    Values,
    advice,
    folder_scope,
    global_scope,
    load,
    local_scope,
    make_plan,
    remove,
)

OK, ERROR, WARNINGS, DEVIATIONS = 0, 1, 2, 3


def build_parser() -> argparse.ArgumentParser:
    groups = load("settings.toml")["groups"]
    parser = argparse.ArgumentParser(
        prog="gh git-setup", allow_abbrev=False,
        description="Set up Git on this computer with secure and convenient settings, or check it. "
                    "Your own values stay, unless you use --fix.",
        epilog="Exit codes: 0 done, 1 error, 2 done, but signing does not work, 3 --check found deviations.",
    )
    parser.add_argument("--version", action="version", version=f"gh-git-setup {__version__}")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="only report deviations, change nothing")
    mode.add_argument("--dry-run", action="store_true", help="only show what would change")
    parser.add_argument("--fix", action="store_true",
                        help="also take values without effect or with a better default out of your own configuration, "
                             "after a copy of it")
    parser.add_argument("--remove", action="store_true", help="take back what gh git-setup wrote")

    where = parser.add_argument_group("where it applies (default: all repositories)").add_mutually_exclusive_group()
    where.add_argument("--local", action="store_true", help="only the repository in the current folder")
    where.add_argument("--folder", type=Path, metavar="DIR", help="all repositories below this folder")

    group = parser.add_argument_group("settings")
    group.add_argument("--with", action="append", default=[], dest="turn_on", metavar="NAME",
                       help="turn on a group, or a setting that --without turned off; repeatable. Groups: "
                            + "; ".join(f"{name}: {text}" for name, text in groups.items()))
    group.add_argument("--without", action="append", default=[], dest="turn_off", metavar="NAME",
                       help="turn off a group, or a setting by its name in the output; repeatable")

    group = parser.add_argument_group("you")
    group.add_argument("--name", help="your name in commits")
    group.add_argument("--email", help="your mail address in commits")
    group.add_argument("--signing", choices=identity.FORMATS, help="kind of the key that signs your commits")
    group.add_argument("--key", metavar="KEY", help="which one: file name of an SSH key, fingerprint, or mail address")
    group.add_argument("--new-key", nargs="?", const="ssh", choices=("ssh", "gpg"),
                       help="make a new key for signing (default: ssh)")
    group.add_argument("--upload", action="store_true", help="upload the public key to GitHub if it is missing there")
    return parser


def ask(question: str, default: str = "") -> str:
    try:
        return input(f"{question}{f' [{default}]' if default else ''}: ").strip() or default
    except EOFError:
        print()
        return default


def agree(question: str) -> bool:
    return ask(f"{question} (y/n)").lower() in ("y", "yes")


def ask_for_key(email: str | None) -> identity.Key | None:
    """Shows the keys that are there. Enter takes the recommended one."""
    print("\nA signature shows that a commit comes from you. Looking for keys that can sign ...\n")
    keys = identity.all_keys()
    best, reason = identity.recommend(keys, email, identity.account())
    recommended = keys.index(best) + 1 if best else len(keys) + 1
    lines = []
    if keys:
        title, *lines = identity.table(keys, email, shutil.get_terminal_size().columns - 8)
        print(f"        {title}")
    lines.append("Make a new SSH key, only for signing")
    if identity.gpg_program():
        lines.append("Make a new GPG key, only for signing")
    for number, line in enumerate(lines, 1):
        print(f"  {'*' if number == recommended else ' '} {number:>2}  {line}")
    print("     0  Do not sign for now")
    print(f"\n  * recommended{f': {reason}' if reason else ''}\n")
    while True:
        try:
            answer = input(f"Which one should sign your commits? [{recommended}]: ").strip() or str(recommended)
        except EOFError:
            answer = "0"
        if answer.isdecimal() and int(answer) <= len(lines):
            break
    if answer == "0":
        return None
    if int(answer) <= len(keys):
        return keys[int(answer) - 1]
    return identity.Key("new", "ssh" if int(answer) == len(keys) + 1 else "gpg", "")


def make_key(kind: str, name: str | None, email: str | None, values: Values) -> identity.Key:
    # Before there is a key that then has no effect.
    for setting in ("user.signingkey", "gpg.format"):
        if values.winning.get(setting, [identity.FORMATS[kind]])[-1] != identity.FORMATS[kind]:
            raise SetupError(f"Your own configuration has {setting} = {values.winning[setting][-1]}, which wins over "
                             "a new key. Take it out first.")
    if not email or kind == "gpg" and not name:
        raise SetupError("The new key needs a mail address, and for GPG a name: --email, --name")
    if kind == "ssh":
        return identity.new_ssh_key(email)
    key = identity.new_gpg_key(name, email)
    print(f"\nThe new GPG key {key.id} is valid for two years.")
    return key


def read_options(args: argparse.Namespace, values: Values, interactive: bool, fix: tuple[git.Value, ...]) -> Options:
    name, email, key, made = args.name, args.email, None, None
    # The key comes first, as one for GPG or S/MIME belongs to a name and a mail address.
    turned_off = SIGNING.lower() in (entry.lower() for entry in args.turn_off)
    if args.new_key:
        if args.check or args.dry_run:
            raise SetupError("--new-key makes a key, so it does not go with --check or --dry-run.")
        if args.signing not in (None, args.new_key) or args.key:
            raise SetupError("--new-key does not go with another key.")
        key = identity.Key("new", args.new_key, "")
    elif args.signing:
        key = identity.find_key(args.signing, args.key, email or values.now("user.email"))
    elif args.key:
        raise SetupError("--key needs --signing ssh, gpg or smime as well.")
    elif interactive and not turned_off and not values.now("user.signingKey") and not values.now("commit.gpgSign") \
            and SIGNING not in values.old.get("gh-git-setup.without", []):
        key = ask_for_key(email or values.now("user.email"))
    if key and turned_off:
        raise SetupError("--without signing does not go with a key.")
    ask_name = interactive and not (name or values.now("user.name"))
    ask_email = interactive and not (email or values.now("user.email"))
    if ask_name or ask_email:
        proposal = key.owner if key else ("", "")
        if not all(proposal):
            proposal = [mine or other for mine, other in zip(proposal, identity.suggested() or ("", ""), strict=True)]
        print()
        if ask_name:
            name = ask("Your name in commits", proposal[0])
        if ask_email:
            email = ask("Your mail address in commits, which is public", proposal[1])
    if key and key.kind == "new":
        made = key.id
        key = make_key(made, name or values.now("user.name"), email or values.now("user.email"), values)
    turn_on = [*args.turn_on, SIGNING] if key else args.turn_on
    upload = (lambda question: True) if args.upload else agree if interactive else (lambda question: False)
    return Options(tuple(turn_on), tuple(args.turn_off), name, email, key, upload, fix, new_gpg_key=made == "gpg")


def report(plan: Plan, change: str) -> int:
    """Prints the plan and gives the number of changes."""
    labels = {"ok": "ok", "own": "yours", "left": "open", "change": change}
    for item in plan.items:
        print(f"{labels[item.state]:<8} {item.name}" + (f": {item.detail}" if item.detail else ""))
    return sum(item.state == "change" for item in plan.items)


def report_list(title: str, entries: list[str]) -> None:
    if entries:
        print(f"\n{title}")
    for number, entry in enumerate(entries, 1):
        print(f"\n{number}. " + entry.replace("\n", "\n   "))


def apply(plan: Plan, interactive: bool) -> int:
    for write in plan.writes:
        write()
    code = OK
    if plan.upload:
        try:
            missing = identity.upload(*plan.signing)
            if missing and interactive and agree("\ngh may not upload keys for signing yet. Allow it in the browser?") \
                    and identity.get_right(missing):
                missing = identity.upload(*plan.signing)
            if missing:
                raise SetupError("gh may not upload the key yet. Allow it, then run gh git-setup --upload:\n"
                                 f"gh auth refresh --hostname github.com --scopes {missing}")
            print("\nGitHub has the public key.")
        except SetupError as error:
            print(f"\n{error}")
            code = WARNINGS
    if plan.signing:
        signed, message = identity.try_signing(plan.scope.file, plan.scope.repository)
        if not signed:
            print(f"\nSigning does not work yet, so your next commit would fail:\n{message}")
            return WARNINGS
        print("\nA test commit was signed" + (f", but Git cannot check it:\n{message}" if message else " and checked."))
    return code


def choose_scope(args: argparse.Namespace) -> Scope:
    if args.folder:
        return folder_scope(args.folder)
    return local_scope() if args.local else global_scope()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Names from keys and certificates can have letters that the console of Windows does not know.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        # gpg asks for the passphrase there if there is no window for it.
        if sys.stdin.isatty() and hasattr(os, "ttyname") and "GPG_TTY" not in os.environ:
            with contextlib.suppress(OSError):
                os.environ["GPG_TTY"] = os.ttyname(sys.stdin.fileno())
        version, scope = git.version(), choose_scope(args)
        print(f"Git {version[0]}.{version[1]}, {scope.text}\n")
        if args.remove:
            if args.check or args.fix:
                raise SetupError("--remove goes with --dry-run, not with --check or --fix.")
            done = remove(scope, args.dry_run)
            for name in done:
                print(f"{'would go' if args.dry_run else 'gone':<8} {name}")
            print(f"\n{len(done)} removed" if not args.dry_run else "\nNothing was changed")
            return OK
        interactive = sys.stdin.isatty() and not (args.check or args.dry_run)
        if args.fix and (args.local or args.folder):
            raise SetupError("--fix is for your own configuration, so it does not go with --local or --folder.")
        fix = tuple(entry.value for entry in advice() if entry.fix) if args.fix else ()
        options = read_options(args, Values(scope, fix), interactive, fix)
        plan = make_plan(scope, options, version)
        changes = report(plan, "differs" if args.check else "would" if args.dry_run else "change")
        code = OK
        if args.check:
            print(f"\n{changes} deviation(s)")
            code = DEVIATIONS if changes else OK
        elif args.dry_run:
            print(f"\n{changes} change(s) planned, nothing was changed")
        else:
            code = apply(plan, interactive)
            print(f"\n{changes} changed")
        report_list("To do by hand:", plan.steps)
        report_list("Worth a look in your own configuration:",
                    [str(entry) for entry in advice() if entry.value not in fix])
        return code
    except SetupError as error:
        print(f"Error: {error}", file=sys.stderr)
    except OSError as error:
        print(f"Error: {error.strerror}: {error.filename}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nStopped", file=sys.stderr)
    return ERROR
