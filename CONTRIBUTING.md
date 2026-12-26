# Contributing to gh-git-setup

Thank you for helping. Bug reports, ideas and code are all welcome. Everyone taking part follows
the [Code of Conduct](CODE_OF_CONDUCT.md). Security problems go through
[SECURITY.md](SECURITY.md), not public issues.

## Issues

Bugs and ideas go into the [issues](https://github.com/MarcJose/gh-git-setup/issues/new/choose), each
with its form. For a larger change, open an Idea first, so that you can agree on the way before you
spend time on it.

## Setting up

gh-git-setup needs Python 3.11 or newer, and no build. This runs it from the source:

```sh
./gh-git-setup --dry-run
```

The tests need nothing more. The other checks need some tools, on Arch Linux:

```sh
sudo pacman -S --needed git-cliff ruff vale reuse
sudo pacman -S --needed gitleaks actionlint shellcheck zizmor
```

Turn on the Git hooks once, so that the checks run before each commit and push:

```sh
git config core.hooksPath .githooks
```

## Adding a setting

A setting is a `[[setting]]` block in `src/gh_git_setup/settings.toml`, and a hint about the user's own
values an `[[advice]]` block in `src/gh_git_setup/advice.toml`. The top of each file explains the
entries. The names are those of [git config](https://git-scm.com/docs/git-config). The setup and the
check use the entry without more code, and the tests cover it.

Say with `since` which version of Git brought the setting or its value: an older Git stops with an
error at some values it does not know. The [release
notes](https://github.com/git/git/tree/master/Documentation/RelNotes) say it.

Try it with `--dry-run`. To try the rest, use an empty home folder, so that your own configuration
stays as it is:

```sh
home=$(mktemp -d)
env -i PATH="$PATH" HOME="$home" GNUPGHOME="$home" ./gh-git-setup --with aliases
```

Without `GNUPGHOME`, `gpg` would still talk to your own agent, which keeps new keys in your own folder.

## Making a change

- **Tests.** New behavior gets a test. Tests use the Git that is installed, in an empty
  home folder, and no network.
- **Options.** A new or changed option goes into `src/gh_git_setup/cli.py` and `docs/usage.md`.
- **Code.** Code, comments and commit messages are in English. Comments say why, not what. Vale
  checks the English against the Google developer documentation style, with the exceptions in
  `.vale.ini`. Words of the project that it does not know go into
  `.vale/styles/config/vocabularies/GhGitSetup/accept.txt`.
- **Layout.** [docs/architecture.md](docs/architecture.md) describes the files and how they work
  together.
- **License headers.** Every file names its copyright and license, in its first lines or in
  `REUSE.toml`.
- **Dependencies.** The program has none, and that should stay so.

## The checks

```sh
tests/check.py             # everything below but security
tests/check.py --tests     # the unit tests, which need only Python
tests/check.py --texts     # lints, version, license headers and prose
tools/security.py          # secrets, workflows, shell scripts
tools/update-pins.py       # renews the container images pinned in the workflows
```

`tools/security.py` skips tools that are not installed and names them at the end.

With the Git hooks turned on, the quick checks run before a commit: secrets in the staged changes,
the unit tests and the license headers. Before a push, `tests/check.py` and `tools/security.py` run
in full. The CI runs all of them for every pull request, the unit tests on Linux, Windows and macOS.

## Commits and pull requests

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org):

```
type(scope): what the change does, in the present tense

Why it is needed, and what a reviewer should know.
```

The types are `feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `build`, `ci`, `chore`, `style`
and `revert`. The scope is optional, such as `cli` or `signing`. A `!` after the type or scope marks
a change that breaks the options. The subject has at most 100
characters. The title of a pull request follows the same form.

Branch off `main` and open the pull request against it. Start the name of the branch with
`feature/`, `fix/`, `hotfix/`, `perf/`, `refactor/`, `docs/`, `test/`, `build/`, `ci/` or `chore/`,
in lower case, such as `fix/short-name`. Sign off every commit with `git commit -s`, which
certifies the [Developer Certificate of Origin](https://developercertificate.org), and sign it
with your key. A workflow checks the title, the branch and the commits.

[RELEASING.md](RELEASING.md) describes how the maintainers make a release.

Describe a change that users notice in `CHANGELOG.md`, in the section of the next release.

## License

gh-git-setup is under the [MIT license](LICENSE). By contributing, you agree to publish your
contribution under it.
