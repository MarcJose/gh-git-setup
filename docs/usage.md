# Using gh-git-setup

`gh git-setup --help` lists every option. This page shows how they work together.

## Examples

```sh
# What would change
gh git-setup --dry-run

# Set up, with a question for what is missing
gh git-setup

# The same without questions
gh git-setup --name 'Ada Example' --email ada@example.com --signing ssh --key id_ecdsa

# With short commands, and a search for secrets before each commit
gh git-setup --with aliases --with secret-scan

# Another mail address and key for all repositories below a folder
gh git-setup --folder ~/work --email ada@work.example --signing smime

# Check it later
gh git-setup --check

# Take everything back
gh git-setup --remove
```

## Where it applies

| Option | Applies to | Written to |
|---|---|---|
| none | all your repositories | `~/.config/git/gh-git-setup.config` |
| `--folder DIR` | the repositories below a folder | a file of its own in `~/.config/git` |
| `--local` | the repository in the current folder | `.git/gh-git-setup.config` |

Your own file, such as `~/.gitconfig`, gets one entry that includes the written file. It comes first
there, so that everything you set yourself wins, now and later. For a folder, it comes last: what you
ask for with `--name`, `--email` or `--signing` has to win there. Your other values also win in the
folder.

`--local` is for your clone only. Git does not pass on settings with a repository, as they can run
commands. Git ignores a few settings there, and the output names them.

## The settings

In the output, `yours` marks a setting for which you have another value, which stays. `open` marks
what is not set up, with the reason.

| Area | Settings |
|---|---|
| Security | check received objects, no `git://` and `http://`, no hidden repositories, no file names that pose as `.git`, no guessed identity, safer force push, logins through `gh` and the keyring |
| Branches | `main` for new repositories, a pull that only moves forward, new branches without `--set-upstream`, deleted branches disappear, rebase with fixup commits and stacked branches, solved conflicts are remembered |
| Reading | clearer diffs, conflicts with the original, the diff in the commit message, the newest branches first, a question on typing mistakes |
| Systems | `LF` as line ending in repositories, long paths on Windows |

Some settings can get in your way:

- **No unencrypted protocols** also refuses servers in your own network that offer only `http://`.
- **No hidden repositories** refuses commands inside a bare repository, unless you name it with
  `git --git-dir`.
- **Pull without surprises** stops if both sides have commits. Then `git pull --rebase` or
  `git pull --no-rebase` decides.

`--without` turns one off by its name in the output, and `--with` turns it on again:

```sh
gh git-setup --without 'No unencrypted protocols'
```

## Groups

These are off until you ask for them with `--with`. gh-git-setup remembers the choice, and `--without`
takes it back.

| Group | |
|---|---|
| `aliases` | `git s`, `graph`, `last`, `signatures`, `amend`, `undo`, `pushf`, and `aliases`, which lists them |
| `ignore-file` | ignores the files of editors and operating systems in every repository |
| `large-repos` | speeds up repositories with many files |
| `secret-scan` | [gitleaks](https://gitleaks.io) looks at the staged changes before each commit |
| `sign-off` | adds `Signed-off-by` to every commit |

`secret-scan` and `sign-off` are hooks in the configuration, which Git knows from version 2.54 on. They
run in addition to the hooks of a repository.

With a sign-off, you certify the [Developer Certificate of Origin](https://developercertificate.org)
for a change. Turn `sign-off` on only if that is true for all your commits.

## Signing

| Kind | Needs | GitHub |
|---|---|---|
| `ssh` | Git 2.34 | needs the public key, as a key for signing |
| `gpg` | [GnuPG](https://gnupg.org), on Windows also [Gpg4win](https://gpg4win.org) | needs the public key, with your mail address in it |
| `smime` | `gpgsm`, a part of GnuPG, or [smimesign](https://github.com/github/smimesign) for the certificate store of Windows and macOS | checks the certificate authority |

- **On a terminal,** gh-git-setup looks for your keys and lists them with fingerprint, mail address and
  place: certificates, GPG keys, and SSH keys in `~/.ssh` and in the SSH agent. Enter takes the one with
  the star: one that GitHub knows, or that fits your mail address. Keys with Ed25519, other curves with
  256 bits or short RSA are in the list, but a new key is recommended instead. If Git has no name and mail address
  yet, it proposes those of a GPG key or certificate, otherwise your name on GitHub and the address with
  which GitHub hides your real one.
- **Without a key,** SSH is the shortest way: `--new-key` makes one, and `ssh-keygen` asks for its
  passphrase. A key for signing can be another one than that for the login.
- **New keys** are for signing only. `--new-key` makes the SSH key `~/.ssh/id_ecdsa_signing` with ECDSA
  and the curve P-384, which does not expire. Its passphrase is slower to
  guess than with the defaults of `ssh-keygen` if someone steals the file, so set one. `--new-key gpg` makes a GPG key with RSA and 4096 bits
  that is valid for two years. Keep a copy of it, as you need it to extend the key. The output has the
  commands.
- **Why not Ed25519:** nobody has published an attack, and such keys still work. Since December 2026,
  though, the NSA advises against curves with 256 bits, and the documentation of GitHub proposes the
  kinds named here. GitHub does not accept SSH keys that also withstand quantum computers yet.
- **With several keys,** `--key` takes the file name of an SSH key, a fingerprint or a mail address.
- **On GitHub,** a missing key makes your commits show as unverified. `--upload` uploads the public
  part, and on a terminal gh-git-setup asks for it. If `gh` lacks the right to do so, it offers to get
  it in the browser.
- **S/MIME** fits if your company gives you a certificate. GitHub knows public certificate authorities
  only, so commits with a certificate of an internal one show as unverified. A repository that takes
  signed commits only then refuses them.

At the end, gh-git-setup signs a commit in a temporary repository and checks it. For SSH, Git needs a
list of accepted keys for that, `~/.config/git/gh-git-setup.signers`. You can add the keys of others.

## Your own configuration

At the end of the output are values from your own configuration that are worth a look, such as a login
as plain text or a setting without effect. Secrets are not shown.

`--fix` takes out those that nobody misses: values without effect, and those for which gh-git-setup has
a better one. Before that, it copies your file to one with `.before-gh-git-setup-` and the time in its
name. `--remove` does not bring the values back, but the copy has them. The others are up to you, as a
login or a connection may depend on them:

```sh
gh git-setup --fix --dry-run
gh git-setup --fix
```

## Exit codes

| Code | |
|---|---|
| 0 | done, or no deviations |
| 1 | error, nothing or not everything was done |
| 2 | done, but signing or the upload does not work yet |
| 3 | `--check` found deviations |
