# Contributing

t3os is small on purpose.

We are much more bottlenecked by review capacity than we are creativity, tokens or code. It
takes more effort to review a PR than it does to create one in the vast majority of cases.

So who should contribute? People who run t3os and hit a specific bug themselves.

Things we are explicitly NOT interested in (and we will close):

- New features, also the ones under [Not solved yet](docs/why.md#not-solved-yet)
- Support for hardware that Ubuntu does not support
- A second way to do the same thing
- Anything that an agent can do or explain by itself
- Anything that makes the setup longer

In case we haven't made this clear: The reason to contribute is fixing bugs. If you want
anything from the list above, ask first in
[Ideas discussions](https://github.com/pingdotgg/t3os/discussions/categories/ideas). You are
free to fork.

## The best way to help

**Bug reports are the best help.** Use the
[issue form](https://github.com/pingdotgg/t3os/issues/new/choose), and say which PC you have.
If we ask for more information and get no reply in 7 days, the issue is closed.

An agent on the PC can also send `t3os feedback`. That is private and anonymous, so we cannot
answer it. Open an issue if you want an answer.

Then help us find things we can close.

- **Duplicates.** Comment with a link to the original issue or PR.
- **Fixed bugs.** If an open issue no longer happens on the newest release, say so and give the
  version.
- **Dead PRs.** If a PR is superseded or abandoned, link what replaced it.

A +1 on an existing PR is ALWAYS better than another PR. Search the open PRs before you start.
If one covers your bug, react to it, test it, and comment with what you saw.

## Rules for a PR

These rules apply to every PR from outside the team, drafts included. A PR that follows the
rules can still be closed. We do not owe a review or a merge.

### Fix a bug

A PR must fix a bug. A crash, a regression, a real performance problem, and wrong docs are bugs.
A change to how t3os behaves is a feature, even when the PR calls it a fix.

A small fix for an obvious bug needs no issue. For a larger fix, link the issue that shows the
bug. A maintainer can ask you to open a PR that is not a bug fix. Link the request.

### One problem per PR

Fix one problem. Include every change that fix needs, also the tests and the docs. Cleanup,
refactors, and a second fix go in their own PRs.

### Show that it works

Say how you found the bug, how you checked the fix, and what you saw. "Tests pass" is not
evidence. Upload screenshots to the PR. Do not commit them.

### The system on the PC

Agents install the newest release as root on people's PCs. So a change to the system there is
Theo's call: `stick/root`, the installer, storage, the firewall, SSH, `sudo` and updates.

It also needs proof from a real PC, or from a VM with `tests/vm-install.sh`. Say which one, what
you ran, and what you saw. If you could not run it, say so.

### Models we do not accept

The same ones as in [T3 Code](https://github.com/pingdotgg/t3code/blob/main/CONTRIBUTING.md#models).
We use only the model the PR names.

<a id="open-pr-limit"></a>

### 3 open PRs per person

You can have 3 open PRs. A fourth is closed when you open it. Get one merged or closed, then
open it again as a new PR.

Vouched contributors in [.github/VOUCHED.td](.github/VOUCHED.td) are exempt.

## Bans

- If we decide that you spam us with automation, you will be banned.
- If you make our lives harder as reviewers and maintainers, you will be banned. Examples are
  repeated pings, a fight over a closure, and a second account to get around a limit.

## When your PR is closed

Fix the problem and comment on the PR, or open a focused replacement PR that links the old one.

## Check your change

```sh
python3 -m unittest discover tests
git grep -lIE '^(#!.*(/|[[:space:]])(ba|da)?sh([[:space:]]|$)|# shellcheck shell=)' | xargs shellcheck --severity=warning --exclude=SC2010
tests/private-check.sh
```

A change to what the installer or first boot does needs the full install test,
`tests/vm-install.sh`. It needs a Linux machine with KVM, 12 GB of free RAM and 30 GB
of disk, and takes about 20 minutes. If you cannot run it, say so in the PR.

A change to `stick/layer.sh` or to the package lists also needs the test with a layer:

```sh
stick/layer.sh
T3OS_LAYER=$PWD/stick/.cache/t3os-packages.squashfs tests/vm-install.sh
```

The Release workflow builds the layer in the same way, tests it, and publishes that file.

`main` can be broken. People install the [newest release](https://github.com/pingdotgg/t3os/releases/latest).
