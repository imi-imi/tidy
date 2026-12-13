# Code signing policy

**Status:** tidy has applied to the SignPath Foundation open source program. Once approved, Windows releases will be signed with:

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## What gets signed

- `tidy.exe`, attached to each [release](https://github.com/imi-imi/tidy/releases).
- It is built automatically by GitHub Actions ([release.yml](.github/workflows/release.yml)) from the source code in this repository, when the `VERSION` file changes on `main`.
- Only tidy's own program is signed. tidy has no installer and bundles no other programs.
- The Mac download, `tidy.dmg`, is not part of this program. It carries only the free "ad-hoc" signature every Mac app needs, not an Apple Developer ID, so Mac users confirm it once in Privacy & Security (see the README).

## Team roles

| Role | Members | What they do |
|---|---|---|
| Committers and reviewers | [Mimi (@imi-imi)](https://github.com/imi-imi) | Write and review all changes to the source code and build scripts |
| Approvers | [Mimi (@imi-imi)](https://github.com/imi-imi) | Approve each release before it is signed |

All team members use multi-factor authentication for GitHub and SignPath.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it.

tidy works only with files on your own computer. Its network actions are:

- **Update check:** when tidy starts, it asks GitHub (api.github.com) once for the version number of the newest release. Nothing about you or your files is sent. If a newer version exists, a small "tidy X is out" link appears at the bottom of the window. If you're offline, nothing happens. To turn it off, add `"check_updates": false` to `settings.json` (in `%APPDATA%\tidy` on Windows, `~/Library/Application Support/tidy` on a Mac).
- **Update now:** only when you click **Update now** in the update window, tidy downloads the new tidy.exe or tidy.dmg from this project's GitHub release, checks it's the exact file published there, and swaps it in for your copy. Nothing is sent about you or your files.
- **Links in the About window:** the **View on GitHub** button opens this project's page, and the **github.com/imi-imi** link opens the author's GitHub profile, in your web browser when you click them.
