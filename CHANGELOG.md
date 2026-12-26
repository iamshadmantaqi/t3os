# Changelog

The setup prompt always gets the newest release. An agent updates an installed PC from
these notes, with [UPDATING.md](UPDATING.md).

**How to write an entry.** "On a box you already have" has one item for each change that
an installed box needs, or the word "Nothing". The agent reads the diff too, so say what
the diff does not: why, when to skip it, what it closes, and how to see that it worked.

```text
**short-name: what changes, in a few words**
- Why: what goes wrong without it
- Do: the steps, or "install the changed files"
- Only when: what must be true on the box. Leave this out if it is for every box
- Restarts: what closes or restarts, or "nothing"
- Check: a command and what it must show
```

"New installs only" lists changes that an installed box cannot get, such as the disk
layout.

## v0.0.6

Most of this release comes from people who tried t3os and sent fixes. Agents no longer get in
each other's way: windows, Chrome pages, tmux sessions and shared ports stay with the agent
that they belong to. Typed text keeps letters such as `é`, the red screen of a failed install
shows the real error, and the network works in Hyper-V.

### On a box you already have

**own-screens: an agent never gets the windows, the Chrome page or the port of another one**
- Why: screens use the numbers `:101` to `:140` again and again. The shells of the last agent
  could still use a number, so its apps opened on the screen of the next one. Chrome from a
  command opened on the screen where Chrome ran first. When several screens opened or closed at
  once, some were not shared on the tailnet, or stayed shared. And the end of one screen also
  stopped agents that this agent had started, and the tmux sessions of everybody
- Do: install `/usr/local/bin/t3os-space`, `/usr/local/bin/google-chrome` and
  `/usr/local/share/applications/t3os-chrome.desktop`. When no agent uses a screen, run
  `systemctl --user restart t3os-spaced`. Tell the user that Chrome from a command no longer has
  the sign-ins from the main screen: each agent screen has its own profile, as with `open_url`
- Restarts: the screen service, which closes every agent screen and its apps
- Check: `grep -c 'def listens' /usr/local/bin/t3os-space` and
  `grep -c 'cache/t3os/spaces' /usr/local/bin/google-chrome` both print `1`

**desktop-tools: five fixes in the tools for agent screens**
- Why: `type_text` lost letters such as `é` at random and still answered `ok`. `key` answered
  `ok` for names that it does not know, such as `Enter`. `windows` gave a position that was too
  low by the title bar. `screen_info` gave a tailnet address that nobody could open when
  Tailscale did not share the screen, and named a shared screen (`T3OS_DISPLAY`) that did not run
- Do: install `/usr/local/lib/t3os/desktop_mcp.py`
- Restarts: nothing (only new agent sessions pick up the change)
- Check: `grep -cE 'def (type_with_spare_keys|shared_on_tailnet|check_screen)' /usr/local/lib/t3os/desktop_mcp.py`
  prints `3`

**web-pages: agents test web pages in a headless browser**
- Why: agents opened plain web pages with the desktop tools, which is slower. They still use the
  screen for a login, or when the user wants to watch
- Do: install `/etc/t3os/AGENTS.md`, then run `sudo t3os-desktop-setup` to give Codex the new text
- Restarts: nothing (only new agent sessions read it)
- Check: `grep -c 'headless Chrome' /etc/t3os/AGENTS.md /etc/codex/managed_config.toml` prints a
  number above 0 for both files

**go-cargo-path: programs from `go install` and `cargo install` are found**
- Why: `~/go/bin` and `~/.cargo/bin` were not in PATH, so a program that installed fine
  was "command not found". Do not run `t3os-firstboot` again for this
- Do: as the user, run
  `sed -i '/^export PATH="\$HOME\/\.local\/bin:\$HOME\/\.local\/share\/vite-plus\/bin:/s|\$HOME/\.local/bin:|&$HOME/.cargo/bin:$HOME/go/bin:|' ~/.bashrc`
- Only when: `grep -c '^export PATH=.*HOME/.cargo/bin.*HOME/go/bin' ~/.bashrc` prints `0`. If
  the user changed the PATH line, add what is missing by hand
- Restarts: nothing. New shells and new SSH sessions have it
- Check: `bash -lc 'echo "$PATH"'` shows `/.cargo/bin` and `/go/bin`

**doctor-checks: the doctor looks at the VNC password and at Codex, and hides more names**
- Why: it said that you can watch the screen when the VNC password was missing. A Codex entry for
  the desktop tools that was disabled or broken passed as long as Claude Code worked. And a report
  could still have the user name and the project name in the name of a Claude Code folder
- Do: install `/usr/local/bin/t3os-doctor`
- Restarts: nothing
- Check: `t3os doctor` shows no new problem for `screen.vnc` and `screen.desktop-mcp`. If
  `desktop-mcp` names Codex, correct `[mcp_servers.desktop]` in `~/.codex/config.toml`

**guide-withdrawn: `t3os guide` never shows advice from a withdrawn release**
- Why: with no network, or after a failed download, it could show the guide of a release that was
  taken back
- Do: install `/usr/local/bin/t3os`
- Restarts: nothing
- Check: `grep -c 'never a withdrawn one' /usr/local/bin/t3os` prints `1`

### New installs only

- **The red screen shows the real error:** when Ubuntu's installer itself breaks, the screen no
  longer says "No error text".
- **Hyper-V:** the network works there, because t3os also uses network cards with names such as
  `eth0`.
- **`wait.sh` and `find.sh`:** `wait.sh` no longer loses the first answer of the PC, and `find.sh`
  finds a PC over Tailscale when the setup computer has no other network.
- **A link as package layer:** `build.sh` puts the file on the installer, not the link.

## v0.0.5

Two fixes from a security review. SSH keeps passwords off even when another settings
file allows them. Another account on the PC can no longer take over the agents' screens.
Also: an agent can drag a window by its title bar, `env -u DISPLAY` stays headless in child
scripts, and `t3os info` keeps the notes of the last update.

### On a box you already have

**ssh-first: the t3os SSH settings win over other files**
- Why: sshd keeps the first value that it reads, and `50-cloud-init.conf` sorted before
  `90-t3os.conf`. An install has passwords off in both files, so nothing was open. But a
  cloud-init file that allows passwords would have won
- Do: `sudo mv /etc/ssh/sshd_config.d/90-t3os.conf /etc/ssh/sshd_config.d/00-t3os.conf &&
  sudo sshd -t && sudo systemctl reload ssh`
- Only when: `/etc/ssh/sshd_config.d/90-t3os.conf` exists
- Restarts: nothing (open SSH sessions stay)
- Check: `ls /etc/ssh/sshd_config.d` lists `00-t3os.conf`, and
  `sudo sshd -T | grep -i '^passwordauthentication'` prints `passwordauthentication no`

**screen-owner: agent screens use only the user's own folder in /tmp**
- Why: the screen service, the desktop tools and the agents' shells trusted
  `/tmp/t3os-spaces`, whoever made it. Another account on the PC that made the folder
  first got the control socket, and with it commands that run as the user
- Do: install `/usr/local/bin/t3os-space`, `/usr/local/lib/t3os/desktop_mcp.py` and
  `/usr/local/lib/t3os/agent-shell.sh`. When no agent uses a screen, run
  `systemctl --user restart t3os-spaced`
- Restarts: the screen service, which closes every agent screen and its apps. An agent
  session that is open keeps the old desktop tools until it ends
- Check: `stat -c '%U %a' /tmp/t3os-spaces` prints the user's name and `700`

**screens-without-tailscale: agent screens work when Tailscale is missing or stuck**
- Why: a new screen ran `tailscale serve` and waited for it. Without Tailscale the screen
  did not start, and with a Tailscale that did not answer it never came
- Do: nothing more. `t3os-space` from screen-owner has it
- Restarts: nothing more than screen-owner
- Check: `grep -c 'def tailscale_serve' /usr/local/bin/t3os-space` prints `1`

**window-drag: a drag on a title bar moves the window**
- Why: the `drag` tool moved the mouse in one step, and Openbox needs a second one before
  it moves a window. A click from another tool call could also end a drag
- Do: nothing more. `desktop_mcp.py` from screen-owner has it
- Restarts: nothing (only new agent sessions pick up the change)
- Check: `grep -c mouse_lock /usr/local/lib/t3os/desktop_mcp.py` prints `2`

**headless-child-scripts: `env -u DISPLAY` stays headless in child Bash scripts**
- Why: a Bash script that a headless command started got the agent's screen back, so an
  app that should have had no screen opened on it
- Do: nothing more. `agent-shell.sh` from screen-owner has it
- Restarts: nothing
- Check: `grep -c 'removed on purpose' /usr/local/lib/t3os/agent-shell.sh` prints `1`

**update-notes: `t3os info` keeps what waits since the last update**
- Why: the line "Waits since the last update" went away as soon as the history got
  another entry, such as a report
- Do: install `/usr/local/bin/t3os`
- Restarts: nothing
- Check: `grep -c 'reversed(entries)' /usr/local/bin/t3os` prints `1`

**doctor-node: the doctor says so when `node` does not start**
- Why: a `node` on `PATH` that failed to run counted as a working one
- Do: install `/usr/local/bin/t3os-doctor`
- Restarts: nothing
- Check: `grep -c 'node --version failed' /usr/local/bin/t3os-doctor` prints `1`

**background-jobs: agents start background work in the right folder, with their tools**
- Why: `systemd-run --user` alone starts a job in the home folder with a short `PATH`, so
  a script did not find the project, `node`, `uv` or `claude`
- Do: install `/etc/t3os/AGENTS.md`, then run `sudo t3os-desktop-setup` to give Codex the
  new text
- Restarts: nothing (only new agent sessions read it)
- Check: `grep -c 'E PATH' /etc/t3os/AGENTS.md /etc/codex/managed_config.toml` prints a
  number above 0 for both files

### New installs only

- **`.DS_Store` on a Mac:** files that Finder makes in the t3os folder no longer count as
  local changes, and no longer go on the PC.
- **A stopped drive write says so:** when `flash.sh` is stopped or its terminal closes,
  `flash.status` says that it failed. A drive that was written and checked no longer
  counts as failed when the eject fails.

## v0.0.4

On an installed PC, an agent started from another agent's shell now gets its own private
screen. New installs also start with a calm message instead of Linux boot output, and
mistakes in the settings stop the build instead of the install.

### On a box you already have

**nested-agent-screens: a nested agent gets its own screen instead of the outer agent's**
- Why: when Claude Code started Codex from its shell (or the other way round), the inner
  agent's shell commands used the outer agent's `DISPLAY`, so apps it opened were missing
  from its own screenshots
- Do: install `/usr/local/lib/t3os/agent-shell.sh`,
  `/etc/claude-code/managed-settings.json`, `/usr/local/sbin/t3os-desktop-setup`, and
  `/usr/local/bin/t3os-doctor`, then run `sudo t3os-desktop-setup` to update Codex settings
- Restarts: nothing (only new agent sessions pick up the change)
- Check: `grep T3OS_AGENT /etc/codex/managed_config.toml` prints `"codex"`, and
  `t3os doctor` prints no `screen.agent-shell` line

**tailscale-off: Tailscale stays off after you disable it**
- Why: after `systemctl disable --now tailscaled`, the network watchdog started it again
  within a few minutes. `tailscale down` was not affected
- Do: install `/usr/local/sbin/net-watchdog`
- Restarts: nothing
- Check: `grep is-enabled /usr/local/sbin/net-watchdog` prints a line

### New installs only

- **Mistakes stop earlier:** `build.sh` refuses a Wi-Fi password of the wrong length and a
  time zone that does not exist, and names how many SSH keys it skipped. `flash.sh` refuses
  a USB drive that is too small. A failed build or download leaves nothing half done.
- **Old time zone names:** a computer that uses one, such as `Asia/Calcutta` on a Mac, no
  longer makes an installer that Ubuntu stops.
- **Calm start screen:** the installer shows a short "Starting t3os" message until the
  t3os screen appears, sending normal Linux boot messages to Alt+F9 while keeping serious
  kernel errors on the main screen.

## v0.0.3

On an installed PC, this fixes false orphan warnings in `t3os doctor`. New installs
also get live progress for slow steps and a clearer setup flow.

### On a box you already have

**doctor-orphans: a dev server in its own service is no longer flagged as an orphan**
- Why: `jobs.orphans` warned about dev servers older than a day that run in their own
  systemd service (for example from `systemd-run --user`), even though only leaked
  processes in a scope or in `t3code.service` are orphans
- Do: install `/usr/local/bin/t3os-doctor`
- Restarts: nothing
- Check: `t3os doctor` prints no `jobs.orphans` line for a dev server running in its
  own `.service` unit. A leaked dev server still prints one

### New installs only

- **Live progress during slow steps:** `flash.sh` shows percentage progress while
  writing and checking the USB drive, the installer screen shows live file copy
  progress during Ubuntu install, `wait.sh` follows first boot from your computer,
  and the time estimates reflect the package layer.
- **Setup flow:** each PC gets its own Codex sign-in, only this computer can log in
  over SSH by default, the setup plan is shorter and clearer, pairing links stay
  out of chat, and setup ends with a first task.

## v0.0.2

Apps on an agent's screen run at full speed when nobody watches.

### On a box you already have

**screen-speed: apps no longer crawl or freeze on a screen that nobody watches**
- Why: with no VNC viewer, Xvnc shows one frame a second. An app that draws with OpenGL
  and waits for each frame then looks frozen, and WebGL pages are slow
- Do: install `/usr/local/bin/t3os-space` and run `systemctl --user restart t3os-spaced`.
  The daemon then keeps a silent viewer on each screen
- Restarts: `t3os-spaced`, which closes every agent's screen and its apps. Wait until
  `t3os-space list` is empty, or write it under `pending`
- Check: with no viewer, `DISPLAY=:99 timeout 7 glxgears` shows about 60 FPS, not 1. If
  somebody started an app with `vblank_mode=0` because of this, that is not needed any more

### New installs only

Nothing.

## v0.0.1

Alpha Release 0.0.1, the first public release.

### On a box you already have

Nothing.

### New installs only

**The firewall.** An update leaves it off, because it could close a port that somebody uses
from the internet. The doctor then warns about `sandbox.firewall`, and that is expected.
Tell the user that `t3os guide firewall` says how to turn it on.
