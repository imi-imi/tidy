# Code signing policy

**Status:** tidy has applied to the SignPath Foundation open source program. Once approved, Windows releases will be signed with:

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## What gets signed

- `tidy.exe`, attached to each [release](https://github.com/imi-imi/tidy/releases).
- It is built automatically by GitHub Actions ([release.yml](.github/workflows/release.yml)) from the source code in this repository, when the `VERSION` file changes on `main`.
- Only tidy's own program is signed. tidy has no installer and bundles no other programs.

## Team roles

| Role | Members | What they do |
|---|---|---|
| Committers and reviewers | [Mimi (@imi-imi)](https://github.com/imi-imi) | Write and review all changes to the source code and build scripts |
| Approvers | [Mimi (@imi-imi)](https://github.com/imi-imi) | Approve each release before it is signed |

All team members use multi-factor authentication for GitHub and SignPath.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it.

tidy works only with files on your own computer. The only network actions are in the About window: the **View on GitHub** button opens this project's page, and the **github.com/imi-imi** link opens the author's GitHub profile, in your web browser when you click them.
