# Architecture

gh-git-setup is one Python package that needs nothing but the standard library. What it sets up is
described in TOML files, and the code compares that with the configuration of Git.

## The way through the program

1. `main` in `cli.py` reads the options and chooses the scope: all repositories, a folder or a
   single one. On a terminal, it asks for what is missing.
2. `make_plan` in `plan.py` reads the configuration and compares it with the desired state. The result
   has the lines for the output, the content of the file and the steps to do by hand.
3. `--check` and `--dry-run` print the plan. Otherwise `apply` writes the files and signs a test
   commit.
4. At the end come the steps to do by hand, and the advice on the user's own values.

## The files

| File in `src/gh_git_setup/` | Holds |
|---|---|
| `settings.toml` | the settings, and the groups for `--with` |
| `advice.toml` | values that are worth a look |
| `ignore` | the global list of ignored files |
| `cli.py` | the options, the questions and the output |
| `plan.py` | the scopes, the plan, the removal and the advice |
| `configfile.py` | the written file, and the entry that includes it |
| `identity.py` | the keys, GitHub and the test commit |
| `git.py` | the calls of programs, and where the configuration is |

## Decisions

- **A file of its own.** The user's file gets one entry and stays the same otherwise, with its
  comments, line endings and links. That makes the removal exact.
- **The user wins.** The entry is at the start of the first file that Git reads, so that every other
  value comes later. For a folder, it is at the end. There, the file leaves out what the user has set.
- **An option that would have no effect is an error.** If the user's file has another value, the
  message has the command that changes it.
- **The file remembers the choices.** `--with` and `--without` are in a section `[gh-git-setup]`, which
  Git ignores. A later run and `--check` need no options.
- **Nothing twice.** What a run for all repositories has set is not written again for a folder. A hook
  would otherwise run twice.
- **The version decides.** An older Git stops with an error at some values, such as `zdiff3`. Each
  setting therefore names the version that brought it.
- **The sign-off comes after the editor.** The hook is `commit-msg`. An earlier one would put the line
  where the subject goes.
- **Programs handle the keys.** gh-git-setup sees public keys only.
- **No further packages.** The program is small, and each package would be one more to trust.
