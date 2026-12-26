# Instructions for coding agents

gh-git-setup sets up and checks the configuration of Git. This page has only what the documents do not say,
or what is easy to miss.

## Read first

| For | Read |
|---|---|
| setting up, the checks, commits | [CONTRIBUTING.md](CONTRIBUTING.md) |
| where code belongs, and why | [docs/architecture.md](docs/architecture.md) |
| what the user sees | [docs/usage.md](docs/usage.md) |
| a release | [RELEASING.md](RELEASING.md) |

## Principles

- What can be data stays data: a setting goes into `settings.toml`, a hint into `advice.toml`.
- What is set is also checked, from the same entry.
- The user's own values change only with `--fix`. What gh-git-setup writes is in files of its own,
  and the user's file gets one entry that includes them.
- What cannot be set up is named in the output, with the reason.
- The documentation of Git decides how something works, not memory: read it, then try it.

## Making a change

1. Branch from `main`, with one subject for each pull request.
2. A fix needs a test of the behavior that failed. Take the fix out once and see the test fail.
3. Describe what users notice in `CHANGELOG.md`, and a new or changed option in `docs/usage.md` as well.
4. Run `tests/check.py`, and `tools/security.py` for the security checks, which the first leaves out.
5. Commit with `--signoff`.

## Leave to a person

- Merging, tags, releases and publishing.
- Pushing to `main`, force-pushing, and skipping the Git hooks.
- Running gh-git-setup with a real home folder without `--check` or `--dry-run`.
- Making or uploading keys.

## Easy to miss

- Another `HOME` is not enough to try something: `GIT_CONFIG_GLOBAL`, `XDG_CONFIG_HOME` and `GNUPGHOME`
  may still lead to the real files. Use `env -i`, as in [CONTRIBUTING.md](CONTRIBUTING.md).
- Git sets `GIT_DIR` for its hooks. `run` in `git.py` takes it out, and the tests run in a hook as well.
- The output has ASCII characters only, as the console of Windows may not show others.
- No secrets, private mail addresses or names of organizations in commits, issues and pull requests.
