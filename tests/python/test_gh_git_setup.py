# SPDX-FileCopyrightText: 2026 Marc Jose <marc@hahn-jose.de>
# SPDX-License-Identifier: MIT
"""Tests with the Git that is installed, in an empty home folder and without network access:
tests/check.py --tests"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from gh_git_setup import cli, configfile, git, identity, plan
from gh_git_setup.errors import SetupError

# The variables that programs need on Windows. Everything else, such as GIT_CONFIG_GLOBAL, would
# lead the tests to the real configuration and keys of the person who runs them.
KEEP = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "TEMP", "TMP", "PROGRAMDATA", "PROGRAMFILES")
OWN = "[user]\n\tname = Own Name\n\temail = own@example.com\n[pull]\n\tff = false\n"


class FakeGitHub:
    """Answers in place of gh, and passes on every other program."""

    def __init__(self):
        self.keys, self.login_keys, self.uploads = [], [], []
        self.online, self.allowed, self.run = True, True, git.run

    def __call__(self, *command, **options):
        if command[0] != "gh":
            return self.run(*command, **options)
        if not self.online:
            return subprocess.CompletedProcess(command, 1, "", "not logged in")
        if command[1] in ("ssh-key", "gpg-key"):
            if not self.allowed:
                return subprocess.CompletedProcess(command, 1, "", 'needs the "write:ssh_signing_key" scope')
            self.uploads.append((command[1], options["stdin"]))
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[2] == "user":
            answer = "octo" if "--jq" in command else json.dumps({"id": 1, "login": "octo", "name": "Octo Cat"})
        else:
            name = command[2].split("/")[-1].partition("?")[0]
            kind = {"keys": self.login_keys, "ssh_signing_keys": [key for key in self.keys if "key" in key],
                    "gpg_keys": [key for key in self.keys if "key_id" in key]}
            answer = json.dumps(kind[name])
        return subprocess.CompletedProcess(command, 0, answer, "")


class TestCase(unittest.TestCase):
    def setUp(self):
        # Short, as the sockets of GnuPG have a limit for the path.
        base = None if os.name == "nt" else "/tmp"  # noqa: S108
        folder = tempfile.TemporaryDirectory(dir=base, ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        environment = {name: os.environ[name] for name in KEEP if name in os.environ}
        environment |= {"HOME": str(self.home), "USERPROFILE": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
                        "GNUPGHOME": self.gnupg_home()}
        self.enter(mock.patch.dict(os.environ, environment, clear=True))
        self.github = FakeGitHub()
        self.enter(mock.patch.object(identity, "run", self.github))
        # These programs ask on the terminal, and a test would wait for the answer.
        programs = self.enter(mock.patch.object(identity, "subprocess"))
        programs.run.side_effect = AssertionError("a test must not ask for a passphrase")
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.home)
        self.config = self.home / ".gitconfig"
        self.folder = self.home / ".config" / "git"
        self.written = self.folder / "gh-git-setup.config"

    def gnupg_home(self):
        path = (self.home / "gnupg").as_posix()
        # The gpg of Git for Windows wants /c/Users instead of C:/Users.
        return f"/{path[0].lower()}{path[2:]}" if os.name == "nt" else path

    def enter(self, context):
        self.addCleanup(context.__exit__, None, None, None)
        return context.__enter__()

    def run_cli(self, *arguments, code=0, answers=None):
        """Runs the program. With answers, it asks as on a terminal."""
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", side_effect=answers or []):
            stdin.isatty.return_value = answers is not None
            result = cli.main([*arguments])
        self.assertEqual(result, code, output.getvalue())
        return output.getvalue()

    def git(self, *arguments, cwd=None):
        return git.git(*arguments, cwd=cwd or self.home).strip()

    def make_ssh_key(self, name="id_test"):
        file = self.home / ".ssh" / name
        file.parent.mkdir(exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ecdsa", "-b", "384", "-N", "", "-C", "me", "-f", str(file)],
                       check=True)
        return " ".join(file.with_name(f"{name}.pub").read_text().split()[:2])

    def repository(self, name="demo"):
        folder = self.home / name
        folder.mkdir(parents=True)
        self.git("init", "--quiet", cwd=folder)
        return folder

    def files(self):
        return {file.relative_to(self.home).as_posix(): file.read_bytes()
                for file in self.home.rglob("*") if file.is_file()}


class SetupTest(TestCase):
    def test_sets_up_checks_and_removes(self):
        self.config.write_text(OWN)
        before = self.files()
        self.assertIn("deviation", self.run_cli("--check", code=3))
        self.run_cli()
        self.assertEqual(self.git("config", "init.defaultBranch"), "main")
        self.assertIn("0 deviation(s)", self.run_cli("--check"))
        self.assertIn("\n0 changed", self.run_cli())
        self.run_cli("--remove")
        self.assertEqual(self.files(), before)

    def test_dry_run_and_check_change_nothing(self):
        self.config.write_text(OWN)
        self.make_ssh_key()
        before = self.files()
        for mode, code in (("--dry-run", 0), ("--check", 3)):
            self.run_cli(mode, "--signing", "ssh", "--upload", "--with", "ignore-file", code=code)
        self.run_cli("--remove", "--dry-run")
        self.assertEqual(self.files(), before)
        self.assertEqual(self.github.uploads, [])

    def test_values_of_the_user_win(self):
        self.config.write_text(OWN)
        output = self.run_cli()
        self.assertIn("yours    Pull without surprises: pull.ff = false", output)
        self.assertEqual(self.git("config", "pull.ff"), "false")
        self.assertEqual(self.git("config", "user.email"), "own@example.com")
        # One that comes later wins as well.
        self.git("config", "--global", "fetch.prune", "false")
        self.assertEqual(self.git("config", "fetch.prune"), "false")

    def test_an_option_against_the_users_file_is_an_error(self):
        self.config.write_text(OWN)
        output = self.run_cli("--email", "new@example.com", code=1)
        self.assertIn("git config --global user.email 'new@example.com'", output)
        self.assertEqual(self.config.read_text(), OWN)

    def test_keeps_line_endings_mark_and_link(self):
        real = self.home / "dotfiles"
        text = "\ufeff[user]\r\n\tname = Zoë\r\n\temail = a@example.com\r\n".encode()
        real.write_bytes(text)
        try:
            self.config.symlink_to(real)
        except OSError:  # Windows without the right for links
            real = self.config
            real.write_bytes(text)
        self.run_cli()
        self.assertNotIn(b"\n", real.read_bytes().replace(b"\r\n", b""))
        self.assertEqual(self.git("config", "user.name"), "Zoë")
        self.assertEqual(self.git("config", "fetch.prune"), "true")
        self.assertEqual(self.config.is_symlink(), real != self.config)
        self.run_cli("--remove")
        self.assertEqual(real.read_bytes(), text)

    def test_uses_the_file_that_the_environment_names(self):
        other = self.home / "elsewhere"
        os.environ["GIT_CONFIG_GLOBAL"] = str(other)
        self.run_cli()
        self.assertIn("[include]", other.read_text())
        self.assertFalse(self.config.exists())

    def test_both_files_of_the_user_win(self):
        self.folder.mkdir(parents=True)
        (self.folder / "config").write_text("[fetch]\n\tprune = false\n")
        self.config.write_text("[column]\n\tui = never\n")
        self.run_cli()
        self.assertEqual(self.git("config", "fetch.prune"), "false")
        self.assertEqual(self.git("config", "column.ui"), "never")
        self.assertEqual(self.config.read_text(), "[column]\n\tui = never\n")

    def test_works_inside_a_hook(self):
        # Git sets GIT_DIR for hooks, which would lead --local to another repository.
        other, demo = self.repository("other"), self.repository()
        os.chdir(demo)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
            self.run_cli("--local")
        self.assertTrue((demo / ".git" / "gh-git-setup.config").exists())
        self.assertFalse((other / ".git" / "gh-git-setup.config").exists())


    def test_runs_nothing_from_the_current_folder(self):
        # A cloned repository could bring its own git.
        demo = self.repository()
        for name in ("git", "git.exe", "git.bat"):
            (demo / name).write_text("planted")
            (demo / name).chmod(0o755)
        os.chdir(demo)
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(["", ".", os.environ["PATH"]])}):
            self.assertNotEqual(Path(git.find_program("git")).parent, demo)
            self.run_cli("--local")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(["", "."])}):
            self.assertIsNone(git.find_program("git"))


class ChoiceTest(TestCase):
    def test_choices_are_remembered(self):
        self.run_cli("--with", "aliases", "--without", "line endings")
        self.run_cli()
        self.assertEqual(self.git("config", "alias.last"), "log -1 --stat")
        self.assertEqual(git.run("git", "config", "core.autocrlf").returncode, 1)
        self.assertIn("0 deviation(s)", self.run_cli("--check"))
        output = self.run_cli("--without", "aliases", "--with", "Line endings")
        self.assertIn("No longer set: alias.", output)
        self.assertEqual(self.git("config", "core.autocrlf"), "input")
        self.assertEqual(git.run("git", "config", "alias.last").returncode, 1)

    def test_unknown_or_contradicting_names(self):
        self.assertIn("no group or setting 'nope'", self.run_cli("--with", "nope", code=1))
        self.assertIn("both name 'aliases'", self.run_cli("--with", "aliases", "--without", "aliases", code=1))

    def test_an_old_git_gets_what_it_knows(self):
        with mock.patch.object(git, "version", return_value=(2, 30)):
            output = self.run_cli("--with", "sign-off")
        self.assertIn("open     Push new branches: needs Git 2.37, this is 2.30", output)
        self.assertIn("open     Sign off every commit: needs Git 2.54", output)
        self.assertNotIn("zdiff3", self.written.read_text())
        self.assertEqual(self.git("config", "push.useForceIfIncludes"), "true")

    def test_a_missing_program_is_named(self):
        with mock.patch.object(git, "has_program", return_value=False):
            output = self.run_cli()
        self.assertIn("open     GitHub login: needs gh, which is not installed", output)
        self.assertNotIn("credential", self.written.read_text())

    def test_the_ignore_file_of_the_user_stays(self):
        self.folder.mkdir(parents=True)
        (self.folder / "ignore").write_text("mine\n")
        self.assertIn("yours    Global ignore file", self.run_cli("--with", "ignore-file"))
        demo = self.repository()
        (demo / "mine").touch()
        self.assertEqual(self.git("status", "--porcelain", cwd=demo), "")

    def test_the_ignore_file_works(self):
        self.run_cli("--with", "ignore-file")
        demo = self.repository()
        (demo / ".DS_Store").touch()
        self.assertEqual(self.git("status", "--porcelain", cwd=demo), "")

    @unittest.skipIf(git.version() < (2, 54), "Git without hooks in the configuration")
    def test_sign_off(self):
        self.run_cli("--name", "Me", "--email", "me@example.com", "--with", "sign-off")
        demo = self.repository()
        for amend in ([], ["--amend"]):
            self.git("commit", "--quiet", "--allow-empty", "-m", "feat: one", *amend, cwd=demo)
            self.assertEqual(self.git("log", "-1", "--format=%B", cwd=demo),
                             "feat: one\n\nSigned-off-by: Me <me@example.com>")


class ScopeTest(TestCase):
    def test_folder_wins_only_there(self):
        self.config.write_text(OWN)
        inside, outside = self.repository("My work/demo"), self.repository("other")
        self.run_cli()
        output = self.run_cli("--folder", "My work", "--email", "work@example.com")
        self.assertIn("yours    Pull without surprises", output)
        self.assertEqual(self.git("config", "user.email", cwd=inside), "work@example.com")
        self.assertEqual(self.git("config", "user.name", cwd=inside), "Own Name")
        self.assertEqual(self.git("config", "user.email", cwd=outside), "own@example.com")
        # What applies everywhere already is not written again.
        written, = self.folder.glob("gh-git-setup-My-work-*.config")
        self.assertEqual(configfile.read(written), {"user.email": ["work@example.com"]})
        self.run_cli("--folder", "My work", "--check")
        self.run_cli("--folder", "My work", "--remove")
        self.assertEqual(self.git("config", "user.email", cwd=inside), "own@example.com")
        self.assertTrue(self.written.exists())

    def test_local(self):
        self.config.write_text(OWN)
        demo = self.repository()
        before = (demo / ".git" / "config").read_bytes()
        nested = demo / "src"
        nested.mkdir()
        os.chdir(nested)
        output = self.run_cli("--local", "--email", "demo@example.com")
        self.assertIn("open     No hidden repositories: Git takes this only for all repositories", output)
        self.assertEqual(self.git("config", "user.email", cwd=demo), "demo@example.com")
        self.assertEqual(self.config.read_text(), OWN)
        self.assertIn("0 deviation(s)", self.run_cli("--local", "--check"))
        self.run_cli("--local", "--remove")
        self.assertEqual((demo / ".git" / "config").read_bytes(), before)

    def test_places_that_do_not_exist(self):
        self.assertIn("needs a Git repository", self.run_cli("--local", code=1))
        self.assertIn("does not exist", self.run_cli("--folder", "nope", code=1))


class SigningTest(TestCase):
    def commit(self, *options):
        demo = self.repository()
        self.git("commit", "--quiet", "--allow-empty", "-m", "feat: one", *options, cwd=demo)
        return self.git("log", "-1", "--format=%G?", cwd=demo)

    def test_ssh(self):
        public = self.make_ssh_key()
        output = self.run_cli("--name", "Me", "--email", "me@example.com", "--signing", "ssh")
        self.assertIn("A test commit was signed and checked.", output)
        self.assertIn("gh git-setup --upload", output)
        self.assertEqual(self.commit(), "G")
        self.assertIn("Key on GitHub", self.run_cli("--upload"))
        self.assertEqual(self.github.uploads, [("ssh-key", public)])
        self.github.keys = [{"key": f"{public} comment"}]
        self.assertIn("ok       Key on GitHub", self.run_cli("--check"))
        self.assertIn("open     Signing: turned off", self.run_cli("--without", "signing"))
        self.assertIn("open     Signing: turned off", self.run_cli("--check"))
        self.assertIsNone(configfile.read(self.written).get("commit.gpgsign"))

    def test_keys_of_others_stay(self):
        self.make_ssh_key()
        self.run_cli("--name", "Me", "--email", "me@example.com", "--signing", "ssh")
        with plan.signers_file().open("a") as file:
            file.write("other@example.com ssh-ed25519 AAAA\n")
        self.run_cli()
        self.run_cli("--remove")
        self.assertIn("other@example.com", plan.signers_file().read_text())

    def test_several_keys_need_a_choice(self):
        self.make_ssh_key("one")
        self.make_ssh_key("two")
        self.assertIn("~/.ssh/one.pub", self.run_cli("--signing", "ssh", code=1))
        self.run_cli("--name", "Me", "--email", "me@example.com", "--signing", "ssh", "--key", "two")
        self.assertEqual(self.git("config", "user.signingKey"), "~/.ssh/two.pub")

    def test_a_key_that_cannot_sign(self):
        self.make_ssh_key()
        (self.home / ".ssh" / "id_test").write_text("broken")
        output = self.run_cli("--name", "Me", "--email", "me@example.com", "--signing", "ssh", code=2)
        self.assertIn("Signing does not work yet", output)

    def test_dialog(self):
        self.make_ssh_key()
        output = self.run_cli(answers=["x", "", "", "", "y"])
        self.assertRegex(output, r"  \*  1  SSH nistp384 +SHA256:\S+ +- +~/.ssh/id_test.pub\n")
        self.assertEqual(self.git("config", "user.name"), "Octo Cat")
        self.assertEqual(self.git("config", "user.email"), "1+octo@users.noreply.github.com")
        self.assertEqual(self.commit(), "G")
        self.assertEqual(len(self.github.uploads), 1)

    def test_the_list_of_keys(self):
        ssh = [identity.Key("ssh", f"~/.ssh/{name}.pub", name, public=f"ecdsa-sha2-nistp384 {name * 4}",
                            algorithm="nistp384") for name in "abc"]
        gpg = [identity.Key("gpg", number * 40, f"Me <{name}@example.com>, {number}")
               for name, number in (("me", "A"), ("old", "B"))]
        smime = identity.Key("smime", "C" * 40, "CN=me@example.com,O=Company, <me@example.com>")
        known = identity.Account((ssh[2].public,), (ssh[1].public,), ())
        everything = [smime, *gpg, *ssh]
        for keys, best in ((everything, ssh[2]), ([*gpg, *ssh[:2]], ssh[1]), ([smime, *gpg], gpg[0]),
                           ([smime, gpg[1]], None)):
            self.assertEqual(identity.recommend(keys, "me@example.com", known)[0], best)
        # Weak ones are listed, but not recommended, even if GitHub knows them.
        weak = [replace(key, algorithm="ed25519") for key in ssh]
        best, reason = identity.recommend([replace(gpg[0], algorithm="rsa2048"), *weak], "me@example.com", known)
        self.assertIsNone(best)
        self.assertIn("longer keys", reason)
        self.assertEqual(identity.recommend([*weak, gpg[0]], "me@example.com", known)[0], gpg[0])
        title, *lines = identity.table(everything, "me@example.com")
        self.assertEqual(title.split(), ["Type", "Fingerprint", "Email", "File"])
        self.assertEqual(lines[0].split(), ["S/MIME", "C" * 40, "me@example.com", "gpgsm", "keyring"])
        self.assertEqual(lines[2].split(), ["GPG", "B" * 40, "old@example.com", "GPG", "keyring"])
        self.assertLessEqual(max(map(len, identity.table(everything, None, 80))), 80)
        # Only one names the address, so it needs no --key.
        with mock.patch.object(identity, "all_keys", return_value=gpg):
            self.assertEqual(identity.find_key("gpg", None, "me@example.com"), gpg[0])
            with self.assertRaisesRegex(SetupError, "several keys"):
                identity.find_key("gpg", None, "else@example.com")

    def test_algorithms(self):
        folder = self.home / ".ssh"
        folder.mkdir()
        for options, name, weak in (("ed25519", "ed25519", True), ("ecdsa -b 256", "nistp256", True),
                                    ("ecdsa -b 384", "nistp384", False), ("rsa -b 2048", "rsa2048", True),
                                    ("rsa -b 3072", "rsa3072", False)):
            with self.subTest(name):
                file = folder / name
                subprocess.run(["ssh-keygen", "-q", "-N", "", "-t", *options.split(), "-f", str(file)], check=True)
                key, = identity.ssh_keys()
                self.assertEqual((key.algorithm, key.weak), (name, weak))
                file.with_name(f"{name}.pub").unlink()
        self.assertEqual(identity.ssh_algorithm("sk-ssh-ed25519@openssh.com AAAA"), "ed25519-sk")
        # The primary key is RSA, but the part that signs has a short curve.
        listed = ("sec:u:4096:1:AA:1:::u:::scESC:::+:::23::0:\nfpr:::::::::AAAA:\n"
                  "uid:u::::1::X::Me <me@example.com>::\nssb:u:255:22:BB:1::::::s:::+::ed25519::\nfpr:::::::::BBBB:\n")
        self.assertEqual(identity.colon_keys(listed), [("AAAA", "Me <me@example.com>", "ed25519")])

    def test_owner_of_a_key(self):
        for kind, label, owner in (
                ("gpg", "Ada Example (work) <ada@example.com>, Ada <old@example.com>, 1234",
                 ("Ada Example", "ada@example.com")),
                ("smime", "1.2.840=#6D61,CN=Ada Example,O=Company, <ada@example.com>, 1234",
                 ("Ada Example", "ada@example.com")),
                ("smime", "CN=ada@example.com,O=Company, 1234", ("", "ada@example.com")),
                ("ssh", "~/.ssh/id.pub (ada@example.com)", ("", ""))):
            with self.subTest(label):
                self.assertEqual(identity.Key(kind, "1234", label).owner, owner)

    def test_a_public_key_alone_is_not_offered(self):
        self.make_ssh_key()
        (self.home / ".ssh" / "id_test").unlink()
        self.assertEqual(identity.ssh_keys(), [])
        self.assertIn("Keys on this computer: none", self.run_cli("--dry-run"))

    def test_gets_the_right_to_upload(self):
        self.make_ssh_key()
        self.github.allowed = False

        def allow(scope):
            self.assertEqual(scope, "write:ssh_signing_key")
            self.github.allowed = True
            return True

        me = ("--name", "Me", "--email", "me@example.com", "--signing", "ssh")
        self.assertIn("gh auth refresh", self.run_cli(*me, "--upload", code=2))
        with mock.patch.object(identity, "get_right", side_effect=allow):
            self.assertIn("GitHub has the public key.", self.run_cli(*me, answers=["y", "y"]))
        self.assertEqual(len(self.github.uploads), 1)

    def test_dialog_without_a_key(self):
        self.github.online = False
        self.run_cli(answers=["0", "Me", "me@example.com"])
        self.assertEqual(self.git("config", "user.email"), "me@example.com")
        self.assertIsNone(configfile.read(self.written).get("user.signingkey"))

    def test_new_key(self):
        def keygen(command):
            self.assertNotIn("-N", command)  # ssh-keygen asks for the passphrase itself
            self.assertEqual(command[command.index("-a") + 1], "100")
            return git.run(command[0], "-q", "-N", "", *command[1:])

        with mock.patch.object(identity, "subprocess") as programs:
            programs.run.side_effect = keygen
            key = identity.new_ssh_key("me@example.com")
        self.assertEqual(key.id, f"~/.ssh/{identity.NEW_KEY}.pub")
        self.assertTrue(key.public.startswith("ecdsa-sha2-nistp384 "))
        self.run_cli("--name", "Me", "--email", "me@example.com", "--signing", "ssh", "--key", identity.NEW_KEY)
        self.assertEqual(self.commit(), "G")
        with self.assertRaisesRegex(SetupError, "exists already"):
            identity.new_ssh_key("me@example.com")
        self.assertIn("does not go with", self.run_cli("--new-key", "--dry-run", code=1))

    @unittest.skipUnless(shutil.which("gpg"), "GnuPG is not installed")
    def test_new_gpg_key(self):
        (self.home / "gnupg").mkdir(mode=0o700)
        self.addCleanup(git.run, "gpgconf", "--kill", "all")

        def generate(command):
            self.assertFalse({"--batch", "--passphrase"} & set(command))  # gpg asks for the passphrase itself
            return git.run(command[0], "--batch", "--passphrase", "", *command[1:])

        with mock.patch.object(identity, "subprocess") as programs:
            programs.run.side_effect = generate
            # No keys yet: 1 is a new SSH key, 2 a new GPG key.
            output = self.run_cli(answers=["2", "Me", "me@example.com", "y"])
        self.assertIn("A test commit was signed and checked.", output)
        self.assertIn("--export-secret-keys", output)
        self.assertEqual(self.commit(), "G")
        self.assertEqual([kind for kind, _ in self.github.uploads], ["gpg-key"])
        key, = identity.gpg_keys()
        self.assertEqual(self.git("config", "user.signingKey"), key.id)
        fields = git.run("gpg", "--list-secret-keys", "--with-colons").stdout.splitlines()
        primary = next(line for line in fields if line.startswith("sec")).split(":")
        self.assertEqual((primary[3], primary[11], primary[2]), ("1", "scSC", "4096"))
        self.assertEqual(round((int(primary[6]) - int(primary[5])) / 86400 / 365), 2)

    def test_no_new_key_without_effect(self):
        self.config.write_text(OWN + "[user]\n\tsigningKey = 1234\n")
        with mock.patch.object(identity, "subprocess") as programs:
            self.assertIn("wins over a new key", self.run_cli("--new-key", code=1))
            programs.run.assert_not_called()

    @unittest.skipUnless(shutil.which("gpg"), "GnuPG is not installed")
    def test_gpg(self):
        (self.home / "gnupg").mkdir(mode=0o700)
        self.addCleanup(git.run, "gpgconf", "--kill", "all")
        made = git.run("gpg", "--batch", "--passphrase", "", "--quick-generate-key", "Me <me@example.com>", "nistp384",
                       "sign")
        self.assertEqual(made.returncode, 0, made.stderr)
        # The dialog proposes the name and the address of the key, not those of GitHub.
        self.run_cli(answers=["", "", "", "n"])
        self.assertEqual(self.git("config", "user.email"), "me@example.com")
        self.assertEqual(self.git("config", "user.name"), "Me")
        self.run_cli("--remove")
        output = self.run_cli("--name", "Me", "--email", "me@example.com", "--signing", "gpg", "--upload")
        self.assertIn("A test commit was signed and checked.", output)
        self.assertEqual(self.commit(), "G")
        (kind, public), = self.github.uploads
        self.assertEqual(kind, "gpg-key")
        self.assertIn("BEGIN PGP PUBLIC KEY BLOCK", public)
        number = self.git("config", "user.signingKey")
        self.github.keys = [{"key_id": number[-16:], "subkeys": []}]
        self.assertIn("ok       Key on GitHub", self.run_cli("--check"))
        # With another address, GitHub shows the commits as unverified.
        self.repository("work")
        self.assertIn("does not name work@example.com",
                      self.run_cli("--folder", "work", "--email", "work@example.com", "--dry-run"))

    @unittest.skipUnless(shutil.which("gpgsm"), "gpgsm is not installed")
    def test_smime(self):
        folder = self.home / "gnupg"
        folder.mkdir(mode=0o700)
        self.addCleanup(git.run, "gpgconf", "--kill", "all")
        (folder / "gpgsm.conf").write_text("disable-crl-checks\n")
        # gpgsm always asks for a passphrase, so gpg makes the key without one.
        git.run("gpg", "--batch", "--passphrase", "", "--quick-generate-key", "me", "rsa2048", "sign")
        listed = git.run("gpg", "--list-secret-keys", "--with-colons", "--with-keygrip").stdout
        grip = next(line for line in listed.splitlines() if line.startswith("grp")).split(":")[9]
        request = (f"Key-Type: RSA\nKey-Grip: {grip}\nKey-Usage: sign\nSerial: random\nName-DN: CN=Me\n"
                   "Name-Email: me@example.com\n")
        made = git.run("gpgsm", "--batch", "--gen-key", "--output", str(folder / "me.crt"), stdin=request)
        self.assertEqual(made.returncode, 0, made.stderr)
        git.run("gpgsm", "--batch", "--import", str(folder / "me.crt"))
        key, = identity.smime_keys()
        (folder / "trustlist.txt").write_text(f"{key.id} S relax\n")
        git.run("gpgconf", "--kill", "gpg-agent")
        output = self.run_cli("--name", "Me", "--email", "me@example.com", "--signing", "smime")
        self.assertIn("A test commit was signed and checked.", output)
        self.assertIn("company", output)
        self.assertEqual(self.commit(), "G")


class CatalogTest(TestCase):
    def test_every_setting_reads_back_as_it_is(self):
        catalog = plan.load("settings.toml")
        names = [setting["name"].lower() for setting in catalog["setting"]] + list(catalog["groups"])
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual({setting["group"] for setting in catalog["setting"] if "group" in setting},
                             set(catalog["groups"]))
        for setting in catalog["setting"]:
            with self.subTest(setting["name"]):
                self.assertTrue(setting["why"])
                self.assertLessEqual(set(setting), {"name", "why", "set", "group", "since", "systems", "needs",
                                                    "global"})
                settings = plan.as_settings(setting["set"])
                self.written.parent.mkdir(parents=True, exist_ok=True)
                self.written.write_text(configfile.render([(setting["why"], settings)]))
                self.assertEqual(configfile.read(self.written),
                                 {git.normal(key): entries for key, entries in settings.items()})

    def test_git_knows_every_setting(self):
        known = {name.lower() for name in self.git("help", "--config").split()}
        for setting in plan.load("settings.toml")["setting"]:
            if git.version() < tuple(int(part) for part in setting.get("since", "0.0").split(".")):
                continue
            for key in setting["set"]:
                section, _, rest = key.partition(".")
                name = rest.rpartition(".")[2]
                if section == "alias" or key.startswith("fetch.fsck."):
                    continue
                with self.subTest(key):
                    self.assertTrue(any(entry.startswith(f"{section}.".lower()) and entry.endswith(f".{name}".lower())
                                        for entry in known) or key == "core.longPaths")

    def test_advice_without_secrets(self):
        self.config.write_text("[credential]\n\thelper = store --file x\n[url \"https://me:hunter2@example.com/\"]\n"
                               "\tinsteadOf = ex:\n[http \"https://a.example\"]\n"
                               "\textraHeader = Authorization: hunter2\n"
                               "[pull]\n\tff = only\n[help]\n\tautoCorrect = 30\n")
        output = self.run_cli("--dry-run")
        for text in ("plain text in a file", "address contains a password", "Holds a login", "autocorrect = 30"):
            self.assertIn(text, output)
        self.assertNotIn("hunter2", output)
        self.assertNotIn("pull.rebase", output)

    def test_commands_of_the_user_are_not_shown(self):
        for host in ("github.com", "gist.github.com"):
            self.git("config", "--global", f"credential.https://{host}.helper", "!f() { echo password=hunter2; }; f")
        with mock.patch.object(git, "has_program", return_value=True):
            output = self.run_cli("--dry-run")
        self.assertIn("credential.https://github.com.helper = (a command, not shown)", output)
        self.assertNotIn("hunter2", output)

    def test_fix(self):
        text = (OWN.replace("false", "only") + "\trebase = true\n# mine\n[help]\n\tautoCorrect = 30\n[core]\n"
                "\teol = lf\n\tautocrlf = input\n\teditor = vim\n[http]\n\tpostBuffer = 524288000\n"
                "\tsslVerify = false\n[remote \"origin\"]\n\tprune = true\n")
        self.config.write_text(text)
        before = self.files()
        self.run_cli("--fix", "--dry-run")
        self.assertEqual(self.files(), before)
        output = self.run_cli("--fix")
        copy, = self.home.glob(".gitconfig.before-*")
        self.assertEqual(copy.read_text(), text)
        self.assertEqual(self.git("config", "help.autoCorrect"), "prompt")
        for key in ("pull.rebase", "core.eol", "http.postBuffer", "remote.origin.prune"):
            self.assertEqual(git.run("git", "config", key).returncode, 1, key)
        # What has an effect that someone may need stays, and is named.
        self.assertIn("http.sslverify = false", output)
        for kept in ("# mine", "editor = vim", "sslVerify = false", "ff = only"):
            self.assertIn(kept, self.config.read_text())
        self.assertIn("0 deviation(s)", self.run_cli("--fix", "--check"))
        self.run_cli("--fix")
        self.assertEqual(len(list(self.home.glob(".gitconfig.before-*"))), 1)
        self.assertIn("does not go with", self.run_cli("--fix", "--folder", ".", code=1))

    def test_output_is_ascii(self):
        self.assertTrue(self.run_cli("--dry-run").isascii())


if __name__ == "__main__":
    unittest.main()
