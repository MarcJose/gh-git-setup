# Security

gh-git-setup changes how Git works on your computer, and handles keys for signing. Reports of flaws are welcome, and each one gets serious attention.

## Reporting a vulnerability

Please report it privately, not in a public issue or pull request:

- through GitHub, under
  [Security → Report a vulnerability](https://github.com/MarcJose/gh-git-setup/security/advisories/new),
  the preferred way, or
- by mail to Marc Jose, [marc@hahn-jose.de](mailto:marc@hahn-jose.de).

Helpful are the version (`gh git-setup --version`), the steps that show the problem, and what an
attacker gains by it. A rough report is better than none.

You can expect an answer within a week. Once the problem is clear, a new release fixes it, and a
GitHub security advisory describes it. Unless you prefer otherwise, the advisory and the changelog
name you. Please keep the details private until the release is out. If a fix takes longer than 90
days, you and the maintainer agree on a date together.

## Supported versions

Fixes go into the newest release only.

## What counts

Among others:

- `--check` or `--dry-run` changing something.
- gh-git-setup changing a value of the user, or losing it.
- A setting that is less strict than the output says.
- A name of a folder, a key or a value in the configuration that makes gh-git-setup run something.
- A secret from the configuration in the output.
- A release that someone can replace without its checksums or signatures showing it.

A flaw in Git belongs to the [Git project](https://git-scm.com/community), and one in the GitHub CLI or
in GitHub to [GitHub](https://bounty.github.com).

## What gh-git-setup does

- It writes files of its own, and one entry into your configuration that includes them. Only with
  `--fix`, it takes values out of it, after a copy.
- It never sees a private key or a passphrase: `ssh-keygen`, `gpg` and `gpgsm` handle them.
- It makes or uploads a key only if you ask for it or agree.
- It talks to GitHub through `gh` only, and never sees your token. It asks for the public keys of your account and,
  if Git has no name for you yet, for your public profile.
- It sends no data to anyone else.
- It has no dependencies besides Python, Git and `gh`.
