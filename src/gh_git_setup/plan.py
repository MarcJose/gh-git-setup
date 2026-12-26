# SPDX-FileCopyrightText: 2026 Marc Jose <marc@hahn-jose.de>
# SPDX-License-Identifier: MIT
"""Compares the configuration of Git with what it should be."""

import hashlib
import os
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from . import configfile, git, identity
from .configfile import Settings, shown
from .errors import SetupError

HERE = Path(__file__).parent
OURS = "gh-git-setup"
SIGNING = "Signing"


@dataclass(frozen=True)
class Scope:
    """Where the settings apply: which file takes them, and which one of the user includes it."""

    text: str
    file: Path
    user_file: Path
    title: str
    target: str
    first: bool = True  # the include comes first, so that everything of the user wins
    repository: Path | None = None

    @property
    def block(self) -> str:
        return configfile.lines(self.target, self.title, self.first)


def signers_file() -> Path:
    """The keys that Git accepts for SSH signatures, one file for all scopes."""
    return git.config_folder() / f"{OURS}.signers"


def global_scope() -> Scope:
    file = git.config_folder() / f"{OURS}.config"
    return Scope("for all repositories of this user", file, git.global_files()[0], "[include]", shown(file))


def local_scope() -> Scope:
    found = git.run("git", "rev-parse", "--path-format=absolute", "--git-common-dir")
    if found.returncode:
        raise SetupError("--local needs a Git repository in the current folder.")
    folder = Path(found.stdout.rstrip("\n"))
    name = f"{OURS}.config"
    return Scope("for this repository", folder / name, folder / "config", "[include]", name, repository=Path.cwd())


def folder_scope(folder: Path) -> Scope:
    path = Path(os.path.abspath(folder.expanduser()))
    if not path.is_dir():
        raise SetupError(f"The folder {path} does not exist.")
    place = f"{shown(path).rstrip('/')}/"
    # Two folders can have the same name.
    name = re.sub(r"[^A-Za-z0-9-]", "-", path.name) + "-" + hashlib.sha256(place.encode()).hexdigest()[:6]
    file = git.config_folder() / f"{OURS}-{name}.config"
    kind = "gitdir" if git.system() == "linux" else "gitdir/i"
    title, _ = configfile.section(f"includeIf.{kind}:{place}.path")
    return Scope(f"for the repositories in {place}", file, git.global_files()[-1], title, shown(file), first=False)


@dataclass(frozen=True)
class Item:
    """A line of the output. `state` is ok, change, own, or left for what cannot be set here."""

    name: str
    state: str = "ok"
    detail: str = ""


@dataclass
class Plan:
    scope: Scope
    items: list[Item] = field(default_factory=list)
    blocks: list[tuple[str, Settings]] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    writes: list[Callable[[], None]] = field(default_factory=list)
    signing: tuple[str, str] | None = None  # the kind and the key that sign after the change
    upload: bool = False


@dataclass(frozen=True)
class Options:
    turn_on: tuple[str, ...] = ()
    turn_off: tuple[str, ...] = ()
    name: str | None = None
    email: str | None = None
    key: identity.Key | None = None
    upload: Callable[[str], bool] = lambda question: False  # whether a key may go to GitHub
    fix: tuple[git.Value, ...] = ()  # values of the user to take out
    new_gpg_key: bool = False


def load(name: str) -> dict:
    with (HERE / name).open("rb") as file:
        return tomllib.load(file)


def as_settings(entries: dict) -> Settings:
    return {key: [configfile.text(entry) for entry in (value if isinstance(value, list) else [value])]
            for key, value in entries.items()}


def is_ours(file: Path) -> bool:
    return file.name.startswith(OURS) and file.suffix == ".config"


class Values:
    """The configuration now, apart from the file that is to be written."""

    def __init__(self, scope: Scope, fix: tuple[git.Value, ...] = ()):
        self.old = configfile.read(scope.file)
        gone = {(entry.key, entry.file) for entry in fix}
        found = [entry for entry in git.values(scope.repository)
                 if entry.file != scope.file.resolve() and (entry.key, entry.file) not in gone]
        # What the user set, and what another run of this program set for all repositories.
        self.user = self._collect(entry for entry in found if not is_ours(entry.file))
        self.others = self._collect(entry for entry in found if is_ours(entry.file))
        winning = {scope.user_file.resolve()} if scope.repository else None
        self.winning = self._collect(entry for entry in found if not is_ours(entry.file)
                                     and scope.first and (winning is None or entry.file in winning))

    @staticmethod
    def _collect(entries) -> Settings:
        found: Settings = {}
        for entry in entries:
            found.setdefault(entry.key, []).append(entry.value)
        return found

    def own(self, key: str) -> str | None:
        return self.user.get(git.normal(key), [None])[-1]

    def now(self, key: str) -> str | None:
        """The value that applies, before the change."""
        key = git.normal(key)
        for source in (self.winning, self.old, self.user, self.others):
            if key in source:
                return source[key][-1]
        return None


def names(catalog: dict) -> dict[str, str]:
    """What --with and --without understand, in lower case."""
    known = [SIGNING, *catalog["groups"], *(setting["name"] for setting in catalog["setting"])]
    return {name.lower(): name for name in known}


def choose(catalog: dict, values: Values, options: Options) -> tuple[set[str], set[str]]:
    """The groups that are on and the settings that are off, remembered from the last run."""
    known = names(catalog)
    for name in (*options.turn_on, *options.turn_off):
        if name.lower() not in known:
            raise SetupError(f"There is no group or setting '{name}'. Groups: {', '.join(catalog['groups'])}. "
                             "--dry-run shows the settings.")
    turn_on, turn_off = ({known[name.lower()] for name in part} for part in (options.turn_on, options.turn_off))
    if both := turn_on & turn_off:
        raise SetupError(f"--with and --without both name '{min(both)}'.")
    chosen = (set(values.old.get(f"{OURS}.with", [])) | turn_on) - turn_off
    left_out = (set(values.old.get(f"{OURS}.without", [])) | turn_off) - turn_on
    return chosen & set(catalog["groups"]), left_out - set(catalog["groups"])


def make_plan(scope: Scope, options: Options, version: tuple[int, int]) -> Plan:
    plan, values, catalog = Plan(scope), Values(scope, options.fix), load("settings.toml")
    plan_fixes(plan, options.fix)
    groups, left_out = choose(catalog, values, options)
    chosen = {f"{OURS}.with": sorted(groups), f"{OURS}.without": sorted(left_out)}
    if groups or left_out:
        plan.blocks.append(("What was chosen with --with and --without.",
                            {key: entries for key, entries in chosen.items() if entries}))
    email = plan_identity(plan, values, options)
    if SIGNING in left_out:
        plan.items.append(Item(SIGNING, "left", "turned off"))
    else:
        plan_signing(plan, values, options, version, email)
    for setting in catalog["setting"]:
        if setting.get("group") in {None, *groups} and git.system() in setting.get("systems", [git.system()]):
            plan_setting(plan, values, setting, left_out, version)
    finish(plan, values)
    return plan


def plan_fixes(plan: Plan, fix: tuple[git.Value, ...]) -> None:
    """Takes values out of the user's files, after a copy of each."""
    for file in dict.fromkeys(entry.file for entry in fix):
        plan.writes.append(lambda file=file: configfile.back_up(file))
    for entry in fix:
        plan.items.append(Item(f"Take out of {shown(entry.file)}", "change", git.visible(entry.key, entry.value)))
        plan.writes.append(lambda entry=entry: git.git("config", "--file", str(entry.file), "--unset-all", entry.key))


def compare(plan: Plan, values: Values, name: str, why: str, settings: Settings, force: bool = False) -> None:
    """Adds the settings to the file. For most of them, a value of the user is left alone. Those that
    the user asked for by an option, with `force`, also replace one that is less specific."""
    wanted, own, changes = {}, [], []
    kept = values.winning if force else values.user
    for key, entries in settings.items():
        plain = git.normal(key)
        if plain in kept:
            if kept[plain][-1] != entries[-1]:
                own.append(git.visible(key, kept[plain][-1]))
            continue
        old = values.old.get(plain)
        # Another run has set this for all repositories. Twice would run a hook twice.
        if old is None and values.others.get(plain) == entries and plain not in values.user:
            continue
        wanted[key] = entries
        if old != entries:
            changes.append(f"{key} = {', '.join(entry for entry in entries if entry)}"
                           + (f" (now {', '.join(old)})" if old else ""))
    if wanted:
        plan.blocks.append((f"{name}: {why}", wanted))
    if changes:
        plan.items.append(Item(name, "change", "; ".join(changes)))
    elif own:
        plan.items.append(Item(name, "own", "; ".join(own)))
    else:
        plan.items.append(Item(name))


def refuse_conflict(scope: Scope, values: Values, wanted: Settings) -> None:
    """What the user asks for by an option must not lose silently against the user's own file."""
    for key, entries in wanted.items():
        now = values.winning.get(git.normal(key))
        if now and now[-1] != entries[-1]:
            where = "--local" if scope.repository else "--global"
            raise SetupError(f"Your own configuration has {git.visible(key, now[-1])}, "
                             "and gh-git-setup changes nothing there. "
                             f"To change it: git config {where} {key} '{entries[-1]}'")


def plan_identity(plan: Plan, values: Values, options: Options) -> str | None:
    """Name and mail address. Gives the address that applies after the change."""
    wanted = {}
    for key, option in (("user.name", options.name), ("user.email", options.email)):
        value = option or next(iter(values.old.get(git.normal(key), [])), None)
        if value:
            wanted[key] = [value]
        elif values.now(key) is None:
            plan.items.append(Item(key, "left", "not set"))
            plan.steps.append(f"Set {key}: gh git-setup --{key.removeprefix('user.')} ...")
    refuse_conflict(plan.scope, values, {key: entries for key, entries in wanted.items()
                                         if getattr(options, key.removeprefix("user."))})
    if wanted or (values.now("user.name") and values.now("user.email")):
        compare(plan, values, "Name and mail address", "They are part of every commit.", wanted, force=True)
    return wanted["user.email"][0] if "user.email" in wanted else values.now("user.email")


def plan_signing(plan: Plan, values: Values, options: Options, version: tuple[int, int], email: str | None) -> None:
    if options.key:
        wanted = options.key.settings()
        refuse_conflict(plan.scope, values, wanted)
    else:
        wanted = {key: entries for key, entries in values.old.items()
                  if key == "user.signingkey" or key == "gpg.format" or key.endswith(".program")}
    final = {git.normal(key): entries[-1] for key, entries in wanted.items()}
    form = final.get("gpg.format") or values.now("gpg.format") or "openpgp"
    kind = next((name for name, value in identity.FORMATS.items() if value == form), "gpg")
    number = final.get("user.signingkey") or values.now("user.signingKey")
    if not number and values.now("commit.gpgSign") == "true" and kind == "gpg":
        number = email  # GPG finds the key by the address
    if not number:
        plan.items.append(Item(SIGNING, "left", "no key chosen"))
        keys = identity.all_keys()
        found = "".join(f"\n  {line}" for line in identity.table(keys, email)) if keys else " none"
        plan.steps.append("Choose a key for signing: gh git-setup asks for it on a terminal, or use --signing."
                          f"\n--new-key makes an SSH key, --new-key gpg a GPG key, --without signing turns this off."
                          f"\nKeys on this computer:{found}")
        return
    if kind == "ssh" and version < (2, 34):
        raise SetupError("Signing with SSH needs Git 2.34 or newer.")
    if wanted:
        compare(plan, values, "Signing key", "The key that signs.", wanted, force=True)
    else:
        plan.items.append(Item("Signing key", "ok", f"{kind}, {number}"))
    always = {"commit.gpgSign": ["true"]}
    if version >= (2, 23):
        always["tag.gpgSign"] = ["true"]
    compare(plan, values, "Sign commits and tags", "Shows that they come from you.", always)
    plan.signing = (kind, number)
    if kind == "ssh":
        plan_signers(plan, values, number, email)
    if kind == "gpg" and email and "@" not in number:
        key = next((key for key in identity.gpg_keys() if key.id.lower().endswith(number.lower().rstrip("!"))), None)
        if key and key.fits(email) is False:
            plan.steps.append(f"The key {number} does not name {email}. GitHub shows such commits as unverified:\n"
                              f"gpg --quick-add-uid {number} 'NAME <{email}>', then upload the key again.")
    if options.new_gpg_key:
        plan.steps.append("Keep a copy of the new GPG key in a safe place. Without it, a lost key cannot be extended:\n"
                          f"gpg --armor --output backup.asc --export-secret-keys {number}\n"
                          "gpg has also made a certificate to revoke it, in openpgp-revocs.d in its folder.\n"
                          f"To extend it in two years: gpg --quick-set-expire {number} 2y\n"
                          "Then delete the key on GitHub and add it again: https://github.com/settings/keys")
    plan_github(plan, options, kind, number)


def plan_signers(plan: Plan, values: Values, number: str, email: str | None) -> None:
    """Without this list, Git signs with SSH, but cannot check a signature."""
    public = identity.public_key("ssh", number)
    if not (public and email):
        return
    name, file = "Accepted signers", signers_file()
    compare(plan, values, name, "Git checks SSH signatures with this list. You can add others to it.",
            {"gpg.ssh.allowedSignersFile": [shown(file)]})
    if values.own("gpg.ssh.allowedSignersFile") not in (None, shown(file)):
        return
    line, now = f'{email} namespaces="git" {public}', configfile.content(file)
    if line not in now.splitlines():
        plan.items.append(Item(f"Your key in {shown(file)}", "change"))
        before = now if not now or now.endswith("\n") else f"{now}\n"
        plan.writes.append(lambda: configfile.write(file, f"{before}{line}\n"))


def plan_github(plan: Plan, options: Options, kind: str, number: str) -> None:
    name = "Key on GitHub"
    if kind == "smime":
        plan.items.append(Item(name, "ok", "not needed, GitHub checks the certificate authority"))
        plan.steps.append("GitHub knows public certificate authorities only. If your certificate comes from your\n"
                          "company, your commits show as unverified, and a repository for signed commits refuses them.")
        return
    known = identity.account() if "@" not in number or kind == "ssh" else None
    if known and known.has(kind, number):
        plan.items.append(Item(name))
    elif known is None:
        plan.items.append(Item(name, "left", "unknown, as gh did not get an answer (gh auth status)"))
    elif options.upload(f"Upload the public key {number} to GitHub, so that your commits show as verified?"):
        plan.upload = True
        plan.items.append(Item(name, "change", "upload for signing"))
    else:
        plan.items.append(Item(name, "left", "missing, so your commits show as unverified"))
        plan.steps.append("Upload the public key to GitHub: gh git-setup --upload")


def plan_setting(plan: Plan, values: Values, setting: dict, left_out: set[str], version: tuple[int, int]) -> None:
    name = setting["name"]
    folder = shown(git.config_folder())
    settings = as_settings(setting["set"])
    settings = {key: [entry.replace("{folder}", folder) for entry in entries] for key, entries in settings.items()}
    since = tuple(int(part) for part in setting.get("since", "0.0").split("."))
    everywhere = plan.scope.first and not plan.scope.repository
    if name in left_out:
        reason = "turned off"
    elif version < since:
        reason = f"needs Git {setting['since']}, this is {version[0]}.{version[1]}"
    elif "needs" in setting and not git.has_program(setting["needs"]):
        reason = f"needs {setting['needs']}, which is not installed"
    elif setting.get("global") and not everywhere and any(values.now(key) != entries[-1]
                                                          for key, entries in settings.items()):
        reason = "Git takes this only for all repositories: gh git-setup without --local or --folder"
    else:
        reason = None
    if reason:
        plan.items.append(Item(name, "left", reason))
        return
    if "core.excludesFile" in settings and values.own("core.excludesFile") is None:
        default = git.config_folder() / "ignore"
        if default.exists():
            plan.items.append(Item(name, "own", f"{shown(default)}, which Git reads by itself"))
            return
        file, text = git.config_folder() / f"{OURS}.ignore", configfile.content(HERE / "ignore")
        if everywhere and configfile.content(file) != text:
            plan.items.append(Item(f"List in {shown(file)}", "change"))
            plan.writes.append(lambda: configfile.write(file, text))
    compare(plan, values, name, setting["why"], settings)


def finish(plan: Plan, values: Values) -> None:
    """Adds what is no longer wanted, the file itself and the line that includes it."""
    scope, wanted = plan.scope, {}
    for _, settings in plan.blocks:
        for key, entries in settings.items():
            wanted.setdefault(git.normal(key), []).extend(entries)
    gone = [key for key in values.old if key not in wanted and not key.startswith(f"{OURS}.")]
    if gone:
        plan.items.append(Item("No longer set", "change", ", ".join(gone)))
    if wanted != values.old:
        if not any(item.state == "change" for item in plan.items):
            plan.items.append(Item("Remembered choice", "change"))
        plan.writes.append(lambda: configfile.write(scope.file, configfile.render(plan.blocks)))
    if wanted and not configfile.included(scope.user_file, scope.title, scope.target):
        plan.items.append(Item(f"Include in {shown(scope.user_file)}", "change", scope.target))
        plan.writes.append(lambda: configfile.include(scope.user_file, scope.block, scope.first))


def remove(scope: Scope, dry_run: bool) -> list[str]:
    """Takes back what was written for the scope. The user's own values and all keys stay, and so
    does a list of signers with more than one of them."""
    done = []
    if configfile.included(scope.user_file, scope.title, scope.target):
        done.append(f"The lines in {shown(scope.user_file)} that include {scope.target}")
        if not dry_run:
            configfile.exclude(scope.user_file, scope.block)
            if configfile.included(scope.user_file, scope.title, scope.target):
                raise SetupError(f"The lines in {scope.user_file} that include {scope.target} were changed. "
                                 "Take them out by hand, then run this again.")
    files = [scope.file]
    folder = git.config_folder()
    if not scope.repository and not [file for file in folder.glob(f"{OURS}*.config") if file != scope.file]:
        files.append(folder / f"{OURS}.ignore")
        # With more than one line, it may hold the keys of others that the user added.
        if len(configfile.content(signers_file()).splitlines()) < 2:
            files.append(signers_file())
    for file in filter(Path.exists, files):
        done.append(shown(file))
        if not dry_run:
            file.unlink()
    return done


@dataclass(frozen=True)
class Advice:
    value: git.Value
    why: str
    secret: str | None  # what to show in place of a secret
    fix: bool

    def __str__(self) -> str:
        shown_value = self.secret or git.visible(self.value.key, self.value.value)
        return f"{shown_value} ({shown(self.value.file)})\n{self.why}" + ("\n--fix takes it out." if self.fix else "")


def advice() -> list[Advice]:
    """What stands out in the user's own configuration."""
    found = [entry for entry in git.values(None) if not is_ours(entry.file)]
    last = {entry.key: entry.value for entry in found}
    notes = []
    for entry in load("advice.toml")["advice"]:
        others = entry.get("and", {}).items()
        if not all(re.search(pattern, last.get(git.normal(key), ""), re.I) for key, pattern in others):
            continue
        for value in found:
            if fnmatchcase(value.key.lower(), entry["name"].lower()) and re.search(entry.get("value", ""), value.value,
                                                                                   re.I):
                secret = entry["name"] if entry.get("secret") else None
                notes.append(Advice(value, entry["why"], secret, entry.get("fix", False)))
    return list(dict.fromkeys(notes))
