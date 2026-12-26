# gh-git-setup

[![CI](https://github.com/MarcJose/gh-git-setup/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/MarcJose/gh-git-setup/actions/workflows/ci.yml?query=branch%3Amain)
[![Security](https://github.com/MarcJose/gh-git-setup/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/MarcJose/gh-git-setup/actions/workflows/security.yml?query=branch%3Amain)
[![License: MIT](https://img.shields.io/github/license/MarcJose/gh-git-setup)](LICENSE)

gh-git-setup sets up Git on Linux, Windows and macOS: secure, up to date and convenient, with signed
commits. It is an extension of the [GitHub CLI](https://cli.github.com), written in Python without
further packages, and the counterpart of [gh-repo-setup](https://github.com/MarcJose/gh-repo-setup),
which sets up the repositories.

```console
$ gh git-setup --dry-run
Git 2.98, for all repositories of this user

ok       Name and mail address
would    Sign commits and tags: commit.gpgSign = true; tag.gpgSign = true
would    No unencrypted protocols: protocol.git.allow = never; protocol.http.allow = never
yours    Pull without surprises: pull.ff = false
would    Conflicts with the original: merge.conflictStyle = zdiff3

3 change(s) planned, nothing was changed
```

The output here is shortened.

## What it does

- **Leaves your configuration alone.** The settings go into a file of their own, which yours includes.
  Your own values win, and `--remove` takes everything back.
- **Signs commits.** It finds your keys for SSH, GPG and S/MIME, recommends one or makes a new SSH key,
  uploads it to GitHub if you agree, and tries it with a test commit.
- **Shows before it acts.** `--dry-run` names every change, and `--check` reports what differs.
- **Works where you want.** For all repositories, for those below a folder, such as `~/work` with
  another mail address, or for a single one.
- **Fits your Git.** What your version does not know yet is left out and named.
- **Finds weak spots.** It points out risky values in your own configuration, such as passwords as
  plain text, and `--fix` takes out those without effect or with a better default.
- **Grows without code.** A new setting is an entry in a TOML file.

## Install

gh-git-setup needs the GitHub CLI, [Git](https://git-scm.com) and Python 3.11 or newer:

```sh
gh extension install MarcJose/gh-git-setup
```

Look at the result first, then apply it. If a name, a mail address or a key is missing, it asks:

```sh
gh git-setup --dry-run
gh git-setup
```

[docs/usage.md](docs/usage.md) has the settings and the other options.

## Add a setting

This block in [src/gh_git_setup/settings.toml](src/gh_git_setup/settings.toml) is all it takes. The
setup, `--dry-run` and `--check` read the same entry:

```toml
[[setting]]
name = "Push new branches"
why = "The first push of a branch needs no --set-upstream."
set = { "push.autoSetupRemote" = true }
since = "2.37"
```

## Documentation

- [docs/usage.md](docs/usage.md): settings, options, signing and exit codes
- [docs/architecture.md](docs/architecture.md): the parts of the program and how they work together
- [docs/releases.md](docs/releases.md): what a release contains and how to check it
- [CHANGELOG.md](CHANGELOG.md): what changed in each release
- [CONTRIBUTING.md](CONTRIBUTING.md): testing and submitting changes
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md): how to treat each other
- [SECURITY.md](SECURITY.md): reporting vulnerabilities privately

## License

MIT, see [LICENSE](LICENSE). The copyright of each file is in its header or in `REUSE.toml`.

gh-git-setup is an independent project and not affiliated with GitHub or the Git project.
