# SPDX-FileCopyrightText: 2026 Marc Jose <marc@hahn-jose.de>
# SPDX-License-Identifier: MIT
"""The keys for signing: which ones there are, and whether GitHub knows them."""

import base64
import hashlib
import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import SetupError
from .git import find_program, git, home, run, system

# In the order of the output.
NAMES = {"smime": "S/MIME", "gpg": "GPG", "ssh": "SSH"}
FORMATS = {"ssh": "ssh", "gpg": "openpgp", "smime": "x509"}
# The best kind first: curves with 384 bits or more before those with 256, see NEW_SSH_KEY. GitHub does
# not take ssh-mldsa44-ed25519 yet, the kind that is safe from quantum computers as well.
SSH_KINDS = ("ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com", "ssh-ed25519",
             "sk-ecdsa-sha2-nistp256@openssh.com", "ecdsa-sha2-nistp256", "ssh-rsa")
# Gpg4win has its own keys, which the gpg that comes with Git does not see.
WINDOWS_GNUPG = ("C:/Program Files/GnuPG/bin", "C:/Program Files (x86)/GnuPG/bin")
# What the documentation of GitHub proposes. Since December 2026, the NSA advises against curves with 256
# bits, such as Ed25519, for signatures.
NEW_SSH_KEY = ("-t", "ecdsa", "-b", "384")
# Makes each guess of the passphrase slower if someone steals the file. Unlocking takes about half a second.
KEY_ROUNDS = ("-a", "100")
NEW_GPG_KEY = "rsa4096"
NEW_KEY = "id_ecdsa_signing"
NEW_KEY_VALID = "2y"  # of a GPG key; its owner can extend it at any time
SCOPES = {"ssh": "write:ssh_signing_key", "gpg": "write:gpg_key"}


def is_weak(algorithm: str) -> bool:
    """Whether it is not recommended any more: curves with 256 bits, see NEW_SSH_KEY, short RSA keys, and
    DSA. GitHub takes no new SSH keys with RSA below 3072 bits."""
    name = algorithm.lower()
    if name.startswith("rsa"):
        return int(name[3:] or 0) < 3072
    return name.startswith("dsa") or "25519" in name or "256" in name


@dataclass(frozen=True)
class Key:
    """A key for signing. `id` is what goes into user.signingKey."""

    kind: str
    id: str
    label: str
    program: str | None = None  # if it is not the one that Git takes by itself
    public: str | None = None  # of an SSH key: the kind and the key itself
    algorithm: str = ""  # such as nistp384 or rsa4096, if it is known

    @property
    def weak(self) -> bool:
        return is_weak(self.algorithm)

    @property
    def fingerprint(self) -> str:
        """As GitHub shows it for SSH, and as gpg and gpgsm do for the others."""
        if self.kind != "ssh":
            return self.id
        digest = hashlib.sha256(base64.b64decode(self.public.split()[1])).digest()
        return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")

    @property
    def emails(self) -> list[str]:
        """The addresses in the key, or in the comment of an SSH key."""
        return list(dict.fromkeys(re.findall(r"[^\s<>(),=]+@[^\s<>(),=]+", self.label)))

    @property
    def owner(self) -> tuple[str, str]:
        """Name and mail address in a GPG key or a certificate, as far as they are there."""
        if self.kind not in ("gpg", "smime"):
            return "", ""
        # Such as "Ada Example (work) <ada@example.com>", or "CN=Ada Example,O=Company".
        found = re.match(r"([^<(]+)" if self.kind == "gpg" else r"(?:.*?,)?\s*CN=([^,]+)", self.label)
        name = found[1].strip() if found else ""
        return "" if "@" in name else name, next(iter(self.emails), "")

    @property
    def place(self) -> str:
        if self.kind == "ssh":
            return "SSH agent" if self.id.startswith("key::") else self.id
        if self.program == "smimesign":
            return "certificate store"
        return "GPG keyring" if self.kind == "gpg" else "gpgsm keyring"

    def fits(self, email: str | None) -> bool | None:
        """Whether the key names the address, which GitHub asks of GPG and S/MIME. None if unknown."""
        if self.kind == "ssh":
            return True
        return f"<{email.lower()}>" in self.label.lower() if email and "<" in self.label else None

    def settings(self) -> dict[str, list[str]]:
        found = {"gpg.format": [FORMATS[self.kind]], "user.signingKey": [self.id]}
        if self.program:
            found[f"gpg.{FORMATS[self.kind]}.program"] = [self.program]
        return found


def ssh_keys() -> list[Key]:
    """The keys whose private part is there, in a file or an agent such as a password manager."""
    found = {}
    for line in run("ssh-add", "-L").stdout.splitlines():
        kind, public, comment = split_public(line)
        if kind in SSH_KINDS:
            found[public] = Key("ssh", f"key::{public}", f"from the SSH agent ({comment or kind})", public=public,
                                algorithm=ssh_algorithm(public))
    folder = home() / ".ssh"
    for file in sorted(folder.glob("*.pub")) if folder.is_dir() else []:
        kind, public, comment = split_public(file.read_text(encoding="utf-8", errors="replace"))
        if kind in SSH_KINDS and (public in found or file.with_suffix("").exists()):
            found[public] = Key("ssh", f"~/.ssh/{file.name}", f"~/.ssh/{file.name} ({comment or kind})", public=public,
                                algorithm=ssh_algorithm(public))
    return sorted(found.values(), key=lambda key: SSH_KINDS.index(key.public.split()[0]))


def split_public(line: str) -> tuple[str, str, str]:
    kind, data, comment = [*line.strip().split(maxsplit=2), "", "", ""][:3]
    return kind, f"{kind} {data}", comment


def ssh_algorithm(public: str) -> str:
    kind, _, data = public.partition(" ")
    if kind == "ssh-rsa":
        # Three fields, each after its length: the kind, the exponent and the modulus.
        rest = base64.b64decode(data)
        for _ in range(2):
            rest = rest[4 + int.from_bytes(rest[:4]):]
        return f"rsa{int.from_bytes(rest[4:]).bit_length()}"
    name = kind.partition("@")[0].removeprefix("sk-").removeprefix("ssh-").removeprefix("ecdsa-sha2-")
    return f"{name}-sk" if kind.startswith("sk-") else name


def colon_algorithm(field: list[str]) -> str:
    """The numbers are those of OpenPGP."""
    names = {"1": f"rsa{field[2]}", "3": f"rsa{field[2]}", "17": f"dsa{field[2]}"}
    return names.get(field[3], field[16])


def colon_keys(output: str) -> list[tuple[str, str, str]]:
    """Fingerprint, owners and algorithm of the keys that can sign, from the list of gpg or gpgsm."""
    found, algorithms, usable, fingerprint = {}, {}, False, ""
    for line in output.splitlines():
        field = [*line.split(":"), *[""] * 17]
        if field[0] in ("sec", "crs"):
            # The state is one letter: expired, revoked, disabled or invalid. A capital
            # S says that the key or one of its parts can sign, as does s in a certificate.
            usable, fingerprint = field[1] not in ("e", "r", "d", "i") and "s" in field[11].lower(), ""
            algorithm = colon_algorithm(field)
        elif field[0] == "ssb" and fingerprint and "s" in field[11] and field[1] not in ("e", "r", "d", "i"):
            algorithms[fingerprint].append(colon_algorithm(field))
        elif field[0] == "fpr" and usable and not fingerprint:
            fingerprint = field[9]
            algorithms[fingerprint] = [algorithm]
        elif field[0] == "uid" and usable and fingerprint:
            found.setdefault(fingerprint, []).append(field[9].replace("\\x3a", ":"))
    # A key is as strong as the weakest of its parts that sign.
    return [(number, ", ".join(owners), min(algorithms[number], key=lambda name: not is_weak(name)))
            for number, owners in found.items()]


def gnupg_keys(kind: str, name: str) -> list[Key]:
    """The keys of gpg or gpgsm. The program is only noted if it is not the one that Git takes."""
    programs = [None]
    if system() == "windows":
        programs = [*(path for folder in WINDOWS_GNUPG if Path(path := f"{folder}/{name}.exe").exists()), None]
    found = {}
    for program in programs:
        output = run(program or name, "--batch", "--list-secret-keys", "--with-colons", "--fingerprint").stdout
        for number, owner, algorithm in colon_keys(output):
            found.setdefault(number, Key(kind, number, f"{owner}, {number[-16:]}", program, algorithm=algorithm))
    return list(found.values())


def gpg_keys() -> list[Key]:
    return gnupg_keys("gpg", "gpg")


def smime_keys() -> list[Key]:
    """The certificates of gpgsm, and those that smimesign finds in the store of Windows or macOS."""
    found = gnupg_keys("smime", "gpgsm")
    for block in run("smimesign", "--list-keys").stdout.split("ID:")[1:] if system() != "linux" else ():
        number = block.split(maxsplit=1)[0]
        owner = re.search(r"Subject:\s*(.+)", block)
        if number.lower() not in [key.id.lower() for key in found]:
            found.append(Key("smime", number, owner[1].strip() if owner else number, "smimesign"))
    return found


def all_keys(kind: str | None = None) -> list[Key]:
    makers = {"smime": smime_keys, "gpg": gpg_keys, "ssh": ssh_keys}
    return [key for name, make in makers.items() if kind in (None, name) for key in make()]


def find_key(kind: str, wanted: str | None, email: str | None = None) -> Key:
    """The key that the user names, or the only one of its kind, or the only one for the address."""
    keys = all_keys(kind)
    if wanted:
        plain = wanted.replace(" ", "").removeprefix("0x").lower()
        name = Path(wanted).name.removesuffix(".pub")
        matches = [key for key in keys if wanted in (key.id, key.fingerprint)]
        if kind == "ssh":
            matches = matches or [key for key in keys if Path(key.id).name.removesuffix(".pub") == name]
        else:
            matches = matches or [key for key in keys if key.id.lower().endswith(plain)]
            matches = matches or [key for key in keys if wanted.lower() in map(str.lower, key.emails)]
        # For SSH, the folder decides if a whole path is given.
        if not matches and kind == "ssh" and Path(wanted).expanduser().is_file():
            public, _, _ = Path(wanted).expanduser().absolute().as_posix().partition(".pub")
            type_, data, comment = split_public(Path(f"{public}.pub").read_text(encoding="utf-8"))
            if type_ in SSH_KINDS:
                return Key("ssh", f"{public}.pub", comment or type_, public=data, algorithm=ssh_algorithm(data))
        keys = matches
    elif kind != "ssh" and len(keys) > 1:
        fitting = [key for key in keys if key.fits(email)]
        keys = fitting if len(fitting) == 1 else keys
    if len(keys) == 1:
        return keys[0]
    if not keys:
        hint = {"ssh": "--new-key makes one.", "gpg": "gpg --full-generate-key makes one.",
                "smime": "You get a certificate from your company or a certificate authority."}[kind]
        raise SetupError(f"No key for {kind}{f' matches {wanted!r}' if wanted else ''}. {hint}")
    raise SetupError(f"There are several keys for {kind}. Choose one with --key and its fingerprint:\n"
                     + "\n".join(table(keys, email)))


def new_ssh_key(email: str) -> Key:
    """Makes an SSH key. ssh-keygen itself asks for the passphrase."""
    file = home() / ".ssh" / NEW_KEY
    if file.exists() or file.with_name(f"{NEW_KEY}.pub").exists():
        raise SetupError(f"{file} exists already. Use it with --signing ssh --key {NEW_KEY}")
    file.parent.mkdir(mode=0o700, exist_ok=True)
    program = find_program("ssh-keygen")
    if not program:
        raise SetupError("ssh-keygen is not installed. It is part of OpenSSH, and of Git for Windows.")
    if subprocess.run([program, *NEW_SSH_KEY, *KEY_ROUNDS, "-C", email, "-f", str(file)]).returncode:
        raise SetupError("ssh-keygen made no key.")
    _, public, _ = split_public(file.with_name(f"{NEW_KEY}.pub").read_text(encoding="utf-8"))
    return Key("ssh", f"~/.ssh/{NEW_KEY}.pub", NEW_KEY, public=public, algorithm=ssh_algorithm(public))


def new_gpg_key(name: str, email: str) -> Key:
    """Makes a GPG key that can only sign. gpg itself asks for the passphrase."""
    if any(address in "<>" for address in name + email):
        raise SetupError("Name and mail address must not contain < or >.")
    before = {key.id for key in gpg_keys()}
    program = gpg_program()
    if not program:
        raise SetupError("GnuPG is not installed: https://gnupg.org/download/, on Windows https://gpg4win.org")
    if subprocess.run([program, "--quick-generate-key", f"{name} <{email}>", NEW_GPG_KEY, "sign",
                       NEW_KEY_VALID]).returncode:
        raise SetupError("gpg made no key.")
    made = [key for key in gpg_keys() if key.id not in before]
    if len(made) != 1:
        raise SetupError("The new GPG key was not found. Choose it with --signing gpg --key.")
    return made[0]


def gpg_program() -> str | None:
    """The gpg for a new key: that of Gpg4win if it is there, as gpg_keys looks there first."""
    known = [f"{folder}/gpg.exe" for folder in WINDOWS_GNUPG] if system() == "windows" else []
    return next(filter(None, map(find_program, [*known, "gpg"])), None)


def public_key(kind: str, number: str) -> str:
    """The public part of the key in user.signingKey."""
    if kind == "gpg":
        plain = number.lower().removeprefix("0x").rstrip("!")
        program = next((key.program for key in gpg_keys() if key.id.lower().endswith(plain)), None)
        return run(program or "gpg", "--armor", "--export", number).stdout
    if number.startswith("key::"):
        return number.removeprefix("key::")
    if number.startswith("ssh-"):
        return number
    file = home() / number.removeprefix("~/") if number.startswith("~/") else Path(number)
    if file.suffix != ".pub":
        file = file.with_name(f"{file.name}.pub")
    try:
        return split_public(file.read_text(encoding="utf-8"))[1]
    except OSError:
        return ""


@dataclass(frozen=True)
class Account:
    """What GitHub knows: public SSH keys for signing and for the login, and long IDs of GPG keys."""

    signing: tuple[str, ...]
    login: tuple[str, ...]
    gpg: tuple[str, ...]

    def has(self, kind: str, number: str, public: str | None = None) -> bool:
        if kind == "ssh":
            return (public or public_key(kind, number)) in self.signing
        return any(number.rstrip("!").lower().endswith(entry) for entry in self.gpg)


def account() -> Account | None:
    """The keys of the account of gh. None if there is no answer."""
    login = run("gh", "api", "user", "--jq", ".login")
    answers = []
    for name in ("ssh_signing_keys", "keys", "gpg_keys") if not login.returncode else ():
        answer = run("gh", "api", f"users/{login.stdout.strip()}/{name}?per_page=100")
        if answer.returncode:
            return None
        answers.append(json.loads(answer.stdout))
    if not answers:
        return None
    signing, for_login, gpg = answers
    # A key can sign with one of its parts, but GitHub gets both together.
    numbers = [entry["key_id"].lower() for key in gpg for entry in (key, *key.get("subkeys", []))]
    ssh = [tuple(" ".join(key["key"].split()[:2]) for key in keys) for keys in (signing, for_login)]
    return Account(*ssh, tuple(numbers))


def recommend(keys: list[Key], email: str | None, known: Account | None) -> tuple[Key | None, str]:
    """The best key with the reason, if one is sure to work with GitHub."""
    choices, weak = [], False
    for key in keys:
        # GitHub shows a commit as unverified if its GPG key does not name the address. Without one
        # yet, that of the key is proposed. Whether GitHub accepts the authority behind a
        # certificate is unknown here.
        if key.kind == "smime" or not key.fits(email or key.owner[1]):
            continue
        if key.weak:
            weak = True
            continue
        if known and known.has(key.kind, key.id, key.public):
            choices.append((0, key, "GitHub knows it for signing already"))
        elif known and key.public in known.login:
            choices.append((1, key, "you log in to GitHub with it"))
        elif key.kind == "ssh":
            choices.append((2, key, "GitHub takes an SSH key for any of your mail addresses"))
        else:
            choices.append((3, key, "it names your mail address" if email else "it has your name and mail address"))
    _, key, reason = min(choices, key=lambda choice: choice[0], default=(
        0, None, "GitHub and the NSA now advise longer keys than those above" if weak else ""))
    return key, reason


def table(keys: list[Key], email: str | None, width: int | None = None) -> list[str]:
    """A title and a line for each key. Fingerprints are shorter if the lines do not fit the width."""
    rows = [("Type", "Fingerprint", "Email", "File")]
    for key in keys:
        emails = sorted(key.emails, key=lambda entry: entry.lower() != (email or "").lower())
        more = f" (+{len(emails) - 1})" if len(emails) > 1 else ""
        name = f"{NAMES[key.kind]} {key.algorithm}".rstrip()
        rows.append((name, key.fingerprint, (emails[0] if emails else "-") + more, key.place))

    def lines() -> list[str]:
        widths = [max(len(row[column]) for row in rows) for column in range(4)]
        return ["  ".join(cell.ljust(size) for cell, size in zip(row, widths, strict=True)).rstrip() for row in rows]

    if width and max(map(len, lines())) > width:
        rows[1:] = [(kind, f"{number[:19]}..." if kind.startswith("SSH") else number[-16:], *rest)
                    for kind, number, *rest in rows[1:]]
    return lines()


def upload(kind: str, number: str) -> str:
    """Uploads the public key. Gives the right that gh lacks for it, or nothing."""
    public = public_key(kind, number)
    if not public:
        raise SetupError(f"The public key of {number} was not found.")
    command = ["ssh-key", "add", "-", "--type", "signing", "--title", "gh git-setup"] if kind == "ssh" else \
        ["gpg-key", "add", "-"]
    result = run("gh", *command, stdin=public)
    if result.returncode and "scope" in result.stderr:
        return SCOPES[kind]
    if result.returncode:
        raise SetupError(f"GitHub did not take the key: {result.stderr.strip()}")
    return ""


def get_right(scope: str) -> bool:
    """gh itself asks GitHub for the right, in the browser."""
    program = find_program("gh")
    return bool(program) and subprocess.run([program, "auth", "refresh", "--hostname", "github.com", "--scopes",
                                             scope]).returncode == 0


def suggested() -> tuple[str, str] | None:
    """Name and mail address from GitHub; the address is the one that hides the real one."""
    answer = run("gh", "api", "user")
    if answer.returncode:
        return None
    user = json.loads(answer.stdout)
    return user["name"] or user["login"], f"{user['id']}+{user['login']}@users.noreply.github.com"


def try_signing(file: Path, repository: Path | None) -> tuple[bool, str]:
    """Signs a commit in a repository of its own that is deleted again. Whether that worked, and
    what Git says if it could not sign the commit or not check it."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        options = ["-c", f"include.path={file.absolute().as_posix()}"]
        # The values of the repository itself win over the file.
        for key in ("user.name", "user.email", "user.signingKey", "gpg.format") if repository else ():
            value = run("git", "config", "--get", key, cwd=repository)
            if not value.returncode:
                options += ["-c", f"{key}={value.stdout.rstrip()}"]
        git("init", "--quiet", "--template=", folder)
        tree = git("mktree", cwd=Path(folder), stdin="").strip()
        signed = run("git", *options, "commit-tree", "-S", "-m", "test", tree, cwd=Path(folder))
        if signed.returncode:
            return False, signed.stderr.strip()
        checked = run("git", *options, "verify-commit", signed.stdout.strip(), cwd=Path(folder))
        return True, "" if not checked.returncode else checked.stderr.strip() or "no answer"
