# Changelog

All notable changes to gh-git-setup. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-26

The first release. gh-git-setup sets up Git on Linux, Windows and macOS, and checks it.

### Features

- Runs as an extension of the GitHub CLI: `gh git-setup`.
- Writes secure and convenient settings into a file of its own, which the user's configuration
  includes. The user's own values win.
- Shows every change beforehand with `--dry-run`, reports what differs with `--check`, and takes
  everything back with `--remove`.
- Works for all repositories, for those below a folder, or for a single one.
- Finds and lists the keys on the computer, and recommends one.
- Signs commits with SSH, GPG or S/MIME, makes an SSH or GPG key on request, uploads a public key to GitHub
  on request, and tries the result with a test commit.
- Makes new keys with ECDSA P-384 or RSA 4096. Keys with Ed25519, P-256 or short RSA can be chosen, but
  are not recommended.
- Has groups to turn on: aliases, a global ignore file, large repositories, a search for
  secrets and an automatic sign-off.
- Leaves out what the installed Git does not know, and names it.
- Points out risky values in the user's own configuration, without showing secrets.
- Takes values without effect or with a better default out of it with `--fix`, after a copy.
