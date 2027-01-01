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

## v0.0.9

A large release with fixes for agent screens, Ubuntu updates, second accounts, VMs and the
doctor. Escape now stops an agent that types, agents do not wait for Tailscale, and GTK apps open
at once. An Ubuntu upgrade no longer stops at the login screen, and it keeps the signed kernel to
go back to. 73 of the 90 changes come from the community. Thank you!

### On a box you already have

**login-screen: Ubuntu updates no longer stop at `/etc/issue`**
- Why: `/etc/issue` belongs to Ubuntu's `base-files` package, so an Ubuntu point release
  stopped `apt-get full-upgrade` with a prompt or replaced the t3os login screen. Moving t3os
  to `/etc/issue.d/t3os.issue` leaves `/etc/issue` as Ubuntu ships it. First boot also shows
  a yellow screen when Tailscale fails to join
- Do: install `/usr/local/lib/t3os/console` (and `/usr/local/bin/t3os` in `t3os-command`). Do
  this item before `t3os update done`, because `t3os` updates the version line in
  `/etc/issue.d/t3os.issue`. Run:

  ```sh
  sudo dpkg --force-confold --configure -a
  sudo sh -c 'mkdir -p /etc/issue.d && if grep -q "^  t3os: " /etc/issue; then
    cp /etc/issue /etc/issue.d/t3os.issue && . /etc/os-release && printf "%s %s\n\n" "$PRETTY_NAME" "\\n \\l" >/etc/issue; fi'
  [ -e /etc/issue.d/t3os.issue ] || sudo /usr/local/lib/t3os/console "ready: ssh $(id -un)@$(hostname)"
  sudo agetty --reload
  ```

  The line with `console` is for a PC where Ubuntu already replaced the login screen
- Restarts: nothing (reloads the console login screen only)
- Check: `dpkg --verify base-files` prints no line with `/etc/issue`,
  `grep -c '^  t3os: ' /etc/issue.d/t3os.issue` prints `1`, and
  `grep -c -e '/etc/issue.d/t3os.issue' -e 'Tailscale not joined:' /usr/local/lib/t3os/console`
  prints `2`

**signed-kernel: `apt full-upgrade` keeps the signed backup kernel**
- Why: when a new Linux 7.3 kernel came out, `sudo apt full-upgrade` replaced the previous
  7.3 kernel with an unsigned copy, which does not boot with Secure Boot on
- Do: install `/etc/apt/preferences.d/t3os-kernel`. If this PC already lost a signed kernel, these
  commands get it back. If not, they change nothing. If the unsigned one is the kernel that runs now
  (`uname -r`), do not run them yet: write them under `pending`, for after the next restart

  ```sh
  sudo apt-get update
  dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' 'linux-image-unsigned-7.3.*' 2>/dev/null |
    sed -n 's/^ii *linux-image-unsigned-/linux-image-/p' | xargs -r sudo apt-get install -y
  ```
- Restarts: nothing
- Check: `grep -c 'linux-image-unsigned-7\.3\.\*' /etc/apt/preferences.d/t3os-kernel` prints
  `1`, and after the commands `dpkg -l 'linux-image-unsigned-7.3.*' | grep ^ii` prints nothing

**apt-lock-wait: `apt-get` waits for another agent to finish installing packages**
- Why: when two agents ran `apt-get install` at the same time, the second failed at once on
  the dpkg lock instead of waiting
- Do: install the new file `/etc/apt/apt.conf.d/55t3os-lock` (mode 644)
- Restarts: nothing
- Check: `grep -c 'DPkg::Lock::Timeout "600"' /etc/apt/apt.conf.d/55t3os-lock` prints `1`

**screen-services: a second account no longer takes over or loops the screen services**
- Why: the four screen services started in every account that logged in. A second account
  failed in a loop, or took `/tmp/t3os-spaces` first and left the main account with no
  screens. Also, `t3os-spaced` stayed stopped after an unexpected SIGTERM instead of
  restarting. And after an update, the picture on the main screen kept showing the old
  version until `t3os-panel` restarted
- Do: install `/etc/systemd/user/t3os-display.service`,
  `/etc/systemd/user/t3os-panel.service`, `/etc/systemd/user/t3os-spaced.service`,
  `/etc/systemd/user/t3os-wm.service` and `/etc/tmpfiles.d/t3os-spaces.conf`, and do
  `screen-daemon` and `desktop-tools` too. Run `systemctl --user daemon-reload` in each
  account that is logged in. Only when another account has these services too
  (`pgrep -a -u <account> Xvnc` prints something): people can use its screens now, so ask
  first; after a yes, run `systemctl --user stop t3os-spaced t3os-panel t3os-wm t3os-display`
  in that account. In each such case, write a restart of the PC under `pending` so the t3os
  account has all screens. After `t3os update done`, if `t3os-panel` is active, run
  `systemctl --user restart t3os-panel` so the main screen shows the new version
- Restarts: `t3os-panel` (after `t3os update done`, closes no apps). The `t3os-spaced`
  restart is in `screen-daemon`. Stopping the services in another account closes its screens
  after the user says yes
- Check: `grep -c 'T3OS_USER=' /etc/systemd/user/t3os-display.service /etc/systemd/user/t3os-panel.service /etc/systemd/user/t3os-spaced.service /etc/systemd/user/t3os-wm.service`
  prints `1` for all four files, `grep -c '^Restart=always$' /etc/systemd/user/t3os-spaced.service`
  prints `1`, and `grep -c '^R! /tmp/t3os-space\[s\]$' /etc/tmpfiles.d/t3os-spaces.conf`
  prints `1`

**screen-daemon: agents do not wait for Tailscale, user forwards stay, and more screen fixes**
- Why: the screen service replaced or removed user forwards on ports 5911 to 5950, and agents
  waited for each other when Tailscale did not answer. Also: an agent screen slowed to 1
  frame a second after a resize; closing a screen logged failures for Openbox and the bar;
  two agents downloading a file with the same name lost one; a killed X server blocked its
  screen number; the t3os menu was empty when `/tmp/t3os-spaces` was missing; the error for a
  foreign `/tmp/t3os-spaces` told agents to delete it; and `t3os-space view` help missed the
  steps to take over
- Do: install `/usr/local/bin/t3os-space` (and `/usr/local/lib/t3os/desktop_mcp.py` in
  `desktop-tools`). When `t3os-space list` is empty, run
  `systemctl --user restart t3os-spaced` (this one restart covers `screen-services` and
  `screen-daemon`). A screen stays in the list for up to 30 minutes after its session; if you
  cannot wait, write the restart and the next step under `pending`. After that restart or a
  restart of the PC: 0.0.8 kept no records, so its forwards can stay for ever. In
  `tailscale serve status --json`, look for ports 5911 to 5950 that go to the same port on
  `localhost` and have no file in `~/.local/state/t3os/forwards/`. They are from 0.0.8 or
  from the user: ask the user, then run `tailscale serve --tcp=<port> off`. Tell the user
  that Chrome on an agent screen now saves downloads in `~/Downloads/screen-<N>/`
- Restarts: the screen service (`t3os-spaced`), which closes every agent screen and its apps
- Check: `grep -c 'state/t3os/forwards' /usr/local/bin/t3os-space` prints `1`

**desktop-tools: Escape stops typing, clicks and keys stay in order, and more fixes**
- Why: pressing Escape did not stop `type_text`, and waiting clicks or keys still ran after a
  stop; when a screen died while an agent typed, the rest of the text could go to the new
  screen; a click, drag or key during typing split text or
  triggered shortcuts; a drag past the left edge left the mouse button down; a killed server
  left spare keys taken so non-ASCII typing failed on a resumed screen; `screen_info` used
  the local host name instead of the Tailscale name and did not wait for a new forward; after
  `t3os-spaced` restarted, an agent could not get a new screen or missed the notice;
  `windows` split a title with a line break across rows; apps on a shared screen stayed in a
  deleted project folder; the error for `/tmp/t3os-spaces` owned by another user told agents
  to delete it; and `env -u DISPLAY` did not stay headless in child shells on shared screens
- Do: install `/usr/local/lib/t3os/desktop_mcp.py`, `/usr/local/lib/t3os/wait_button.py` and
  `/usr/local/lib/t3os/agent-shell.sh`
- Restarts: nothing (only new agent sessions and new shells pick up the changes)
- Check: `grep -c -e 'notifications/cancelled' -e 'def tailnet_host' /usr/local/lib/t3os/desktop_mcp.py`
  prints `2`, `grep -c 'click or drag' /usr/local/lib/t3os/wait_button.py` prints `1`, and
  `grep -Fc 'T3OS_SCREEN="$_t3os_key $T3OS_DISPLAY"' /usr/local/lib/t3os/agent-shell.sh`
  prints `1`

**agent-notes-and-openbox: fast clicks after non-Latin text, no Print error, and working sudo check**
- Why: agents ran `sudo -n -v`, which can fail even when passwordless `sudo` works; clicks
  waited seconds after typing in non-Latin alphabets because Openbox rebound shortcuts on
  each keymap change; Print, Alt+Print and Super+E opened an error dialog that took the
  keyboard; and an emoji in `/etc/t3os/AGENTS.md` stopped Codex from reading its config
- Do: save `/etc/codex/managed_config.toml` and `/etc/xdg/t3os/openbox-rc.xml` if they have
  local changes. Install `/etc/t3os/AGENTS.md` and `/usr/local/sbin/t3os-desktop-setup`, then
  run `sudo t3os-desktop-setup` and put local changes back. New screens use the new Openbox
  settings at once; on an already open screen (such as `:99`), run
  `DISPLAY=:99 openbox --reconfigure`
- Restarts: nothing (`openbox --reconfigure` keeps windows open; new agent sessions read the
  new notes)
- Check: `grep -c 'sudo -n true' /etc/t3os/AGENTS.md /etc/codex/managed_config.toml` prints
  `1` for both files, and
  `grep -c 'rebindOnMappingNotify' /usr/local/sbin/t3os-desktop-setup /etc/xdg/t3os/openbox-rc.xml`
  prints `1` for both files

**portal-delay: GTK apps open at once on agent screens when a desktop portal is installed**
- Why: GTK apps on agent screens waited more than a minute for a portal that cannot start
  without a display in the user session
- Do: install the new file
  `/usr/local/share/dbus-1/services/org.freedesktop.portal.Desktop.service` (mode 644). The
  folders `/usr/local/share/dbus-1` and `/usr/local/share/dbus-1/services` can be new; give
  them mode 755, or D-Bus cannot read the file and nothing changes. Then run
  `systemctl --user reload dbus`. If no desktop is logged in, also run
  `systemctl --user stop xdg-desktop-portal`. If somebody made a `portals.conf` with
  `default=none` because of this problem, it can go
- Restarts: nothing
- Check: `grep -c 'xdg-desktop-portal.service' /usr/local/share/dbus-1/services/org.freedesktop.portal.Desktop.service`
  prints `2`. If no desktop is logged in,
  `busctl --user --timeout=5 call org.freedesktop.portal.Desktop /org/freedesktop/portal/desktop org.freedesktop.DBus.Peer Ping`
  fails at once with `exited with status 1` (if it says `Connection timed out`, check the
  folder modes; if they are right, an app still waits for the portal, so try again after 2
  minutes)

**tmux-env: closing an agent's screen no longer stops other people's tmux jobs**
- Why: when an agent started the tmux server, all sessions inherited its variables, so
  closing that agent's screen also stopped other agents' and users' tmux jobs
- Do: install the new file `/etc/tmux.conf` (mode 644). If `/etc/tmux.conf` already exists on
  the PC, merge the new lines into it instead of replacing it. If a tmux server is already
  running, load it from a shell that is not an agent's: `tmux source-file /etc/tmux.conf`
- Restarts: nothing (running tmux sessions stay open)
- Check: `grep -c 'update-environment T3OS_SCREEN' /etc/tmux.conf` prints `1`

**terminal-names: tmux and nano start over SSH from Ghostty and kitty**
- Why: Ubuntu does not know the names `xterm-ghostty` and `xterm-kitty` that these two
  terminals send over SSH
- Do: install the new file `/etc/tmpfiles.d/t3os-terminals.conf` (mode 644), then run
  `sudo systemd-tmpfiles --create t3os-terminals.conf`
- Restarts: nothing
- Check: `grep -c 'xterm-ghostty' /etc/tmpfiles.d/t3os-terminals.conf` prints `1`, and
  `infocmp xterm-ghostty` and `infocmp xterm-kitty` each print a description

**vm-power-button: the host of a VM can turn it off with the virtual power button**
- Why: Proxmox, Incus and other hosts stop a VM with its virtual power button, which t3os
  ignored, so the host waited up to 3 minutes and then cut power
- Do: install the new file `/etc/systemd/system/t3os-vm-power-key.service` (mode 644) and
  `/etc/systemd/logind.conf.d/90-t3os.conf` (keep any local changes in `90-t3os.conf`). Then
  run `sudo systemctl daemon-reload`, `sudo systemctl enable --now t3os-vm-power-key.service`
  and `sudo systemctl reload systemd-logind`. Do this on each PC, as a new install does. Outside a
  VM, systemd skips the service, and a short press on the button still does nothing
- Restarts: nothing
- Check: `grep -c '^ConditionVirtualization=vm$' /etc/systemd/system/t3os-vm-power-key.service`
  prints `1`, `grep -c 't3os-vm-power-key.service' /etc/systemd/logind.conf.d/90-t3os.conf`
  prints `1`, and `systemctl is-enabled t3os-vm-power-key.service` prints `enabled`. In a VM,
  `busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandlePowerKey`
  prints `s "poweroff"`, or the value that the user chose

**codex-hourly-update: the hourly Codex update no longer stops open Codex terminals**
- Why: `codex update` now restarts the shared Codex server inside the hourly service, and
  systemd stops that server when the job ends, disconnecting open Codex terminals
- Do: install `/usr/local/bin/t3os-update-agents`
- Restarts: nothing (counts from the next hourly run)
- Check: `grep -c 'packages/standalone' /usr/local/bin/t3os-update-agents` prints `1`

**network-scripts: network watchdog handles hung tailscaled, and Wi-Fi changes keep networkd access**
- Why: `net-watchdog` waited for ever when `tailscaled` hung and stopped repairing a lost
  network; `t3os-wifi` ran `netplan apply` with `umask 077`, blocking `systemd-networkd` from
  reading its `.network` files
- Do: install `/usr/local/sbin/net-watchdog` and `/usr/local/sbin/t3os-wifi`
- Restarts: nothing (each runs on its next timer or Wi-Fi change)
- Check: `grep -c 'timeout 10 tailscale' /usr/local/sbin/net-watchdog` prints `1`, and
  `grep -c '^umask 022$' /usr/local/sbin/t3os-wifi` prints `1`

**t3os-command: it names an update that was stopped, and a feedback report stays as the user saw it**
- Why: `t3os update` did not name stopped updates, so later updates treated half-applied
  files as local changes; two agents drafting the same feedback report could overwrite each
  other or lose the sent mark; a report could show a Wi-Fi name with a special space;
  `t3os update done` and `t3os update told` crashed when the notice cache was unwritable, and
  two sessions could overwrite an acknowledgment; a full disk stopped `t3os guide` and
  `t3os update`; and `--help` did not list the doctor's requests
- Do: install `/usr/local/bin/t3os` (before `t3os update done`)
- Restarts: nothing
- Check: `grep -c -e 'def unfinished' -e 'def saved_draft' -e '/etc/issue.d/t3os.issue' /usr/local/bin/t3os`
  prints `3`

**doctor: stronger redaction, new warnings, and fewer false alarms**
- Why: shared reports now hide PEM private keys, short IPv6 addresses, `~/.t3/projects` and
  `~/.t3/scratch` names, login names in systemd mount units, and escaped Wi-Fi or full names.
  New checks warn when VNC listens outside loopback and tailnet, when Codex has an old copy
  of `AGENTS.md`, when a release was withdrawn, when a kernel task hung in I/O wait, and when
  `ps` fails. False alarms are gone for Vite+ Node processes, encrypted backup drives,
  single-quoted Codex settings, example headers in multiline Codex instructions, macOS
  Tailscale paths on Linux, home-folder Python files during SSH probes, and duplicate or slow
  Git `tmp_pack` scans
- Do: install `/usr/local/bin/t3os-doctor`
- Restarts: nothing
- Check: `grep -c -e 'def mask_private_keys' -e 'def codex_has_manifest' -e 'def mask_ipv6' /usr/local/bin/t3os-doctor`
  prints `3`

**firstboot-scripts: safer dev-tool and GitHub key downloads on retries**
- Why: if first boot or the dev-tool installer runs again, a failed download no longer runs
  half of an installer or replaces a working GitHub CLI key, and a missing release tag skips
  the broken download. Installing `storage.sh` keeps the installed files in sync with the
  release (its swap-file layout is for new installs only)
- Do: install `/usr/local/sbin/t3os-firstboot`, `/usr/local/lib/t3os/packages.sh`,
  `/usr/local/lib/t3os/storage.sh` and `/usr/local/share/t3os/install-linux-user.sh`. Do not
  run `t3os-firstboot` or `storage.sh`
- Restarts: nothing
- Check: `grep -Fc 'bash <<<"$script"' /usr/local/sbin/t3os-firstboot` prints `1`,
  `grep -Fc 'mv "$key.new" "$key"' /usr/local/lib/t3os/packages.sh` prints `1`,
  `grep -Fc 'root_gib()' /usr/local/lib/t3os/storage.sh` prints `1`, and
  `grep -Fc 'run_installer()' /usr/local/share/t3os/install-linux-user.sh` prints `1`

### New installs only

- **More space for `/home` on 128 and 256 GB disks:** swap is now `/swap.img` on `/` when `/`
  keeps at least 40 GiB, giving `/home` about a third more space. Updates never change disks.
- **Full firmware storage:** the installer checks free EFI variable space before erasing the
  disk and installs GRUB to `EFI/BOOT` when less than 4 KB is left, or stops before erasing.
- **`stick/build.sh` and `stick/secret.sh`:** an environment setting wins over its paired
  setting in `build.env`; checks work in a Turkish locale and without a UTF-8 locale; a colon
  or control character in `T3OS_NAME` stops the build instead of the install; emoji in
  `T3OS_NAME` stay intact; and deleting a file marks a release build as modified.
- **`stick/flash.sh`:** flushes Linux disk buffers before comparing, so verification reads
  the USB drive instead of memory.
- **Install screen:** step lines fit 80 columns even with a long disk model name.
- **Setup scripts (`wait.sh`, `desktop.sh`, `github.sh`):** `wait.sh` skips an already ready
  PC even if its first probe is silent; `desktop.sh` finishes after a viewer resizes the main
  screen, keeps one Codex desktop table when quoted or spaced, and leaves an existing port
  5999 forward alone; `github.sh` checks the PC's own key without forwarding the setup
  computer's SSH agent and fails when GitHub login or SSH fails.
- **Setup prompt and docs:** the setup prompt extracts into a temporary folder so retries
  work after a failed download, and Codex users can verify login without calling Claude.

## v0.0.8

A small release that uses less CPU and memory. Screenshots, the cleanup of agent screens and
idle agents all cost less now, and agents look at the limits of their own job before a large
build. 14 of the 17 changes come from the community. Thank you!

### On a box you already have

**agent-notes: agents check the limits of their job, and background jobs keep their variables**
- Why: a build can run out of memory while the PC still has free RAM, because its job has a limit of
  its own. The notes now say how to see it. And systemd replaced `${VAR}` in a `bash -c '...'`
  command before Bash saw it, so a background job got an empty value
- Do: install `/etc/t3os/AGENTS.md`, then run `sudo t3os-desktop-setup` to give Codex the new text
- Restarts: nothing (only new agent sessions read it)
- Check: `grep -c -e 'EffectiveMemoryMax' -e '--expand-environment=no' /etc/t3os/AGENTS.md /etc/codex/managed_config.toml`
  prints a number above 0 for both files

**desktop-tools: a screenshot takes less than half the CPU time, and idle agents use less memory**
- Why: the strongest PNG compression took more time than the rest of the screenshot. And the
  desktop server of each agent, which stays open, used 1.4 MB for a library that it does not need
- Do: install `/usr/local/lib/t3os/desktop_mcp.py`
- Restarts: nothing (only new agent sessions pick up the change)
- Check: `grep -c -e 'png:compression-level=1' -e 'os.urandom(4)' /usr/local/lib/t3os/desktop_mcp.py`
  prints `2`

**screen-cleanup: closing an agent's screen takes less CPU time**
- Why: it split up the environment of every process of the user, many times in a row
- Do: install `/usr/local/bin/t3os-space`. When no agent uses a screen, run
  `systemctl --user restart t3os-spaced`
- Restarts: the screen service, which closes every agent screen and its apps. It works without the
  restart too, but then the change counts from the next start
- Check: `grep -c 'envs: dict\[int, bytes\]' /usr/local/bin/t3os-space` prints `1`

**t3os-command: withdrawn guides go away, and `t3os feedback` tells more**
- Why: `t3os update` left the guide of a withdrawn release in the cache when there was nothing to
  install. A report said "Failed checks: none" when the doctor did not run. And a log that was cut in
  the middle of a character stopped the report
- Do: install `/usr/local/bin/t3os`
- Restarts: nothing
- Check: `grep -c 'def prune_guides' /usr/local/bin/t3os` prints `1`

**doctor: four wrong results less**
- Why: it read example settings in the instructions of Codex as real ones. It called a dev server in
  tmux or screen an orphan. It did not know a lid setting with a hyphen, such as
  `suspend-then-hibernate`. And a shared result could show the real host name behind an SSH alias
- Do: install `/usr/local/bin/t3os-doctor`
- Restarts: nothing
- Check: `grep -c 'tmux|SCREEN' /usr/local/bin/t3os-doctor` prints `1`

**nvidia: a graphics card can stay on Linux 7.3**
- Why: the old advice was to go back to Linux 7.0
- Do: nothing by yourself. Tell the user that `t3os guide catches` has new steps. Nobody has tested
  them with a real card
- Only when: `lspci -nn | grep -i nvidia` prints a line
- Restarts: nothing
- Check: nothing

### New installs only

- **Your name** can have an emoji in it. It stopped the install before.
- **`stick/build.sh`** checks the Ubuntu image about 4 times faster on Linux.
- **`stick/github.sh`** no longer tries to add a signing key that GitHub already has.

## v0.0.7

An agent now keeps its screen, with Chrome and its logins, when T3 Code stops it and starts it
again. A broken hardware watchdog can no longer restart a PC forever, and more laptops get
Wi-Fi at the first start. Most of the 49 changes come from the community again. Thank you!

### On a box you already have

**services-stay-off: `t3os-desktop-setup` does not turn disabled services on again**
- Why: an update runs it, and it turned the screen, the panel and `t3os-spaced` on again when the
  user had disabled them
- Do: install `/usr/local/sbin/t3os-desktop-setup` and `/usr/local/sbin/t3os-firstboot`. Do this
  item first, because the next one runs `t3os-desktop-setup`. Do not run `t3os-firstboot`
- Restarts: nothing
- Check: `grep -c -e '--enable-services' /usr/local/sbin/t3os-desktop-setup /usr/local/sbin/t3os-firstboot`
  prints `1` for both files

**keep-screens: an agent keeps its screen when T3 Code starts it again**
- Why: T3 Code ends an agent after Stop, and 2 minutes after its last answer. Its screen closed
  with it, with every app and a login that the user had just done. Now the screen waits 30 minutes
  for its session, and at most 3 screens wait. Also: apps that start in the background stay open, a
  viewer no longer changes the size of the screen, and an agent does not get a screen number that
  another program uses
- Do: install `/usr/local/bin/t3os-space`, `/etc/systemd/user/t3os-spaced.service` and
  `/etc/t3os/AGENTS.md`, and do the item `desktop-tools` too. Run `sudo t3os-desktop-setup` to give
  Codex the new text. When no agent uses a screen, run `systemctl --user daemon-reload` and
  `systemctl --user restart t3os-spaced`. Tell the user that a login on an agent screen now stays
  for up to 30 minutes after the session ends
- Restarts: the screen service, which closes every agent screen and its apps
- Check: `grep -c 'def take_back' /usr/local/bin/t3os-space` prints `1`

**desktop-tools: eight fixes in the tools for agent screens**
- Why: after text with a letter such as `é`, the next text went into the old field, not the one
  that was clicked. `key` sent F1 to F12 with Alt. `type_text` lost line breaks. `drag` did not
  drop on web pages. The first `screen_info` failed on a busy PC. One window with a strange title
  hid all others. A screenshot could show a screen that was already replaced. And no app opened
  after the folder of the session was deleted
- Do: install `/usr/local/lib/t3os/desktop_mcp.py` and the new file
  `/usr/local/lib/t3os/wait_button.py`. Without the second one, every click fails
- Restarts: nothing (only new agent sessions pick up the change)
- Check: `grep -c 'wait_button.py' /usr/local/lib/t3os/desktop_mcp.py` prints `1`, and
  `ls /usr/local/lib/t3os/wait_button.py` shows the file

**links: links that programs open stay on the agent's screen**
- Why: `xdg-open` used the Chrome entry from Google's package. So a link opened on another screen,
  or stopped at a licence dialog
- Do: install `/usr/local/share/applications/com.google.Chrome.desktop`
- Restarts: nothing
- Check: `grep -c '^Exec=google-chrome ' /usr/local/share/applications/com.google.Chrome.desktop`
  prints `1`

**watchdog-loop: a broken hardware watchdog no longer restarts the PC again and again**
- Why: t3os loads the driver of the hardware watchdog, which restarts a PC that hangs. On some PCs,
  such as the Lenovo IdeaPad S145 (AMD Ryzen 5 3500U), it restarts the PC after 2 seconds, at every
  start. Now t3os stops after one bad start and tries again after 30 days. It also does not load the
  driver in rescue mode or during first boot. For a PC that is in the loop now, see "Known catches"
  in the README
- Do: install `/etc/systemd/system/hw-watchdog-load.service`, then run
  `sudo systemctl daemon-reload`. Run `sudo systemctl reenable hw-watchdog-load.service` only when
  `systemctl is-enabled hw-watchdog-load.service` prints `enabled`. If it prints `disabled`, somebody
  turned it off: leave it off
- Restarts: nothing. The new service counts from the next start
- Check: `ls -d /etc/systemd/system/*.wants/hw-watchdog-load.service` prints one line, with
  `multi-user.target.wants`, or no line on a PC where it is off

**wifi: blocked Wi-Fi connects, and a typo does not replace settings that work**
- Why: some laptops start with Wi-Fi blocked (rfkill), and then it never connected. And a mistake
  in `/etc/t3os/wifi.yaml` replaced the working settings at the next start
- Do: install `/usr/local/sbin/t3os-wifi`
- Only when: `/etc/t3os/wifi.yaml` exists. A block with rfkill no longer stays after a restart. If
  the user keeps Wi-Fi off that way, turn it off as "Known catches" in the README says for the
  MediaTek card, with Ethernet connected
- Restarts: nothing. It runs at the next start
- Check: `grep -c 'netplan generate --root-dir' /usr/local/sbin/t3os-wifi` prints `1`

**apple-ssd: the SSD of 2015 MacBook Pros no longer turns read-only**
- Why: large writes fail on this Apple SSD since Linux 6.17
- Do: install `/etc/udev/rules.d/90-t3os-apple-ssd.rules`. Write a restart under `pending`
- Only when: `lspci -d 144d:a801` prints a line
- Restarts: nothing now. The rule counts from the next start
- Check: after the restart, `cat /sys/block/sda/queue/max_sectors_kb` prints `1280` (`sda` is the SSD)

**t3box: first boot does not run again on a PC from before 0.0.1**
- Why: these builds have the file `/var/lib/t3box/done`, and the new unit did not know it. So first
  boot ran again on a PC that was in use
- Do: install `/etc/systemd/system/t3os-firstboot.service` and
  `/etc/systemd/system/chrony-wait.service.d/90-t3os.conf`, then run `sudo systemctl daemon-reload`
- Only when: `/var/lib/t3box/done` exists
- Restarts: nothing
- Check: `systemctl cat t3os-firstboot chrony-wait | grep -c '/var/lib/t3box/done'` prints `2`

**t3os-command: safer updates, and a list of them**
- Why: `t3os update start` could record another release than the one that was checked, when a new
  one came out in between. A release that was taken back was still announced when GitHub did not
  answer. And `t3os info` now lists each update
- Do: install `/usr/local/bin/t3os`
- Restarts: nothing
- Check: `grep -c 'Update target' /usr/local/bin/t3os` prints `1`

**doctor: new warnings, fewer wrong ones, and it starts no other program**
- Why: it started any program that the settings of Claude Code named as the desktop server. It now
  warns when the clock is not synchronized, when a tool for the screens is missing and when the PC
  has no hardware watchdog. Reports hide the MAC address in the name of a network adapter. And
  several checks gave a wrong result, for example when it ran in a project with a file `types.py`
- Do: install `/usr/local/bin/t3os-doctor`
- Restarts: nothing
- Check: `t3os doctor` shows no new problem for `screen.desktop-mcp`. If it says that Claude Code or
  Codex must start the desktop server with `/usr/bin/python3`, correct the command in
  `~/.claude.json` or `~/.codex/config.toml`. `no hardware watchdog found` is normal in a virtual
  machine

**wallpaper: a new wallpaper replaces the old one, also when its file is older**
- Why: after `mv` or `cp -p`, an older picture in `~/.config/t3os/wallpaper.png` did not show
- Do: install `/usr/local/lib/t3os/panel`
- Restarts: nothing. Each new screen uses it, and the main screen after its next start
- Check: `grep -c 'touch -r' /usr/local/lib/t3os/panel` prints `2`

### New installs only

- **Names and passwords:** a login name such as `null` or `true` works, and so does a Wi-Fi password
  with an emoji.
- **Chromium for Playwright:** when its download fails, setup tries again and says that something is
  missing. It said "ready" before.
- **The ready screen** stays green when the PC's name has the word "incomplete" in it.
- **`wait.sh`** waits for the right PC when several are set up from one stick.
- **`desktop.sh`** no longer breaks the settings of Codex when the header of the desktop table has a
  comment.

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
