# t3os

This file is for agents that change this repo. Is your task something else?

- **To set up a PC,** follow [setup/PLAYBOOK.md](setup/PLAYBOOK.md).
- **[stick/root/etc/t3os/AGENTS.md](stick/root/etc/t3os/AGENTS.md)** is not for you. It is a part
  of the product: the installer puts it on the PC, for the agents that work there.

t3os is small on purpose, and its code runs as root on people's PCs. Make the smallest change
that fixes the bug.

## Before you start

Read [CONTRIBUTING.md](CONTRIBUTING.md). Search the open issues and PRs. If somebody already
fixes this bug, or the change is on the list of things that we do not want, tell your user and
stop.

## Never

- **Never try a script on the computer that you work on.** `stick/flash.sh` erases a drive, and
  most scripts in `stick/` change the PC that they run on or connect to. Use the tests, or a VM.
- **Never open a PR or an issue** unless your user asks you to.
- **Never commit private data,** such as names, addresses or keys. `tests/private-check.sh` finds
  some of it.
- **Do not raise the number in `VERSION`.** A release does that.

## Check your change

```sh
python3 -m unittest discover tests
git grep -lIE '^(#!.*(/|[[:space:]])(ba|da)?sh([[:space:]]|$)|# shellcheck shell=)' | xargs shellcheck --severity=warning --exclude=SC2010
tests/private-check.sh
```

For one file, run `(cd tests && python3 -m unittest test_setup)`. Python code uses only the
standard library, and must also run on Python 3.9.

`tests/vm-install.sh` does a full install in a VM. [CONTRIBUTING.md](CONTRIBUTING.md#check-your-change)
says when you need it. It uses 12 GB of RAM and 30 GB of disk, so ask your user first.

## Pull requests

- Title: a conventional commit in plain language, such as `fix(stick): first boot no longer waits
  for time servers`.
- Body: fill in the [template](.github/pull_request_template.md). Write what you ran and what you
  saw, and what you could not check. End with the model and harness that did the work.
