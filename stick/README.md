# The t3os installer

This folder builds the USB stick. To set up a PC, let an agent follow the
[playbook](../setup/PLAYBOOK.md), or [do it by hand](../docs/setup-by-hand.md).
This page is the reference for people who want to know or change how it works.

## How it works

1. `build.sh` downloads the Ubuntu 26.04 Server ISO and the
   [package layer](#package-layer) and checks them. It adds your settings and the files
   in `root/`. The result is `.cache/t3os-<version>-<commit>.iso`.
2. `flash.sh` writes the ISO to a USB drive and compares every byte.
3. The PC starts from the drive. `early.sh` picks the disk. It stops the install if an
   internal disk has partitions or a file system. Only the menu entry with ERASE skips
   this check, and it stops when there is more than one internal disk.
4. Ubuntu's own installer runs without network, with `autoinstall.yaml`. Then
   `late.sh` copies `root/` into the new system.
5. At the first start, `t3os-firstboot` sets up storage, the name, Tailscale,
   packages, agents, dev tools and the agent screens. It restarts the PC once.
6. `desktop.sh` and `github.sh` finish the setup over SSH.

## Before you build

- Use a spare PC. Back up its data and disconnect other drives. The installer
  picks the largest internal SSD of 60 GB or more, or else the largest internal disk.
  It needs 30 GB. It never picks a USB drive or an SD card.
- Ubuntu can update storage metadata while it starts, even when the installer
  refuses to continue. Disconnect a disk that must not change at all.
- Keep the USB drive, the ISO and `.cache` private. They hold the SSH host key of
  the PC, and the Wi-Fi password, Tailscale key and console password hash if you give
  them.
- There is no ISO to download. Each one is made for its owner.

## Settings

Put one `KEY=value` per line in the file named by `T3OS_CONFIG`. Quote values
with spaces or `#`. In this file, the builder accepts absolute paths and expands
`~/` and `$HOME/` even inside quotes, so `T3OS_LAYER="~/my layer"` works.

Environment variables override the file. Bash leaves a quoted `~` unchanged,
so run `T3OS_LAYER="$HOME/my layer" stick/build.sh` to use the same path.

Only `build.sh` reads the file. `find.sh`, `wait.sh`, `desktop.sh` and `secret.sh` also
use `T3OS_HOME`, but only from the environment. To change it, run
`export T3OS_HOME="$HOME/my-pc"` in each terminal before you run any of these scripts. If
it is only in the file, `find.sh` and `wait.sh` look for the SSH host key in the default
folder and do not find the PC. `WIFI_PASS_FILE` and `TS_AUTHKEY_FILE` have their own paths
and do not follow `T3OS_HOME`.

| Setting | Meaning | Default |
|---|---|---|
| `SSH_KEYS_FILE` or `GITHUB_USER` | Who can log in: the public keys in this file, or those on github.com/`<user>.keys`. One of them is required. | |
| `T3OS_USER` | Login name | This computer's user |
| `T3OS_NAME` | Full name | `T3OS_USER` |
| `T3OS_HOSTNAME` | Name of the PC | |
| `T3OS_HOSTNAME_PREFIX` | For several PCs from one stick: the prefix, and then the last 4 characters of the MAC address | `t3os` |
| `T3OS_TIMEZONE` | For example `Europe/Berlin` | This computer's zone |
| `T3OS_PASSWORD_HASH` | Password for the PC's own keyboard, from `openssl passwd -6`. The `openssl` of macOS cannot make it, the one from Homebrew can | Locked |
| `T3CODE_CHANNEL` | `stable` or `nightly`. You cannot go back from nightly until stable has caught up | `stable` |
| `WIFI_SSID`, `WIFI_PASS_FILE` | Wi-Fi with a normal password (WPA personal) | Ethernet only |
| `TS_AUTHKEY_FILE`, `TS_TAGS` | Tailscale auth key, or an OAuth client secret with its tags | Not joined |
| `T3OS_INSTALL_PING` | `0` turns off the [anonymous ping](../docs/security.md#what-t3os-sends) after the install. `DO_NOT_TRACK=1` does too | `1` |
| `T3OS_HOME` | Folder for the SSH host key, `known_hosts`, `secrets/` and `vnc-password`. Export it, do not set it only in the file | `~/.config/t3os` |
| `T3OS_LAYER` | A [package layer](#package-layer) that you built, or `none` | The one of the release |

## What it installs

- **Agents:** Claude Code, Codex, OpenCode, T3 Code
- **Languages:** Node (with Vite+, pnpm, Bun and fnm), Python (with uv), Go, Rust, and
  a C compiler
- **Tools:** Git, GitHub CLI, ripgrep, fd, jq, tmux, ffmpeg, ImageMagick, SQLite,
  just, delta, lazygit, tig, hyperfine, cloc, tokei, yt-dlp, btop, ccusage
- **Browsers:** Google Chrome, and Chromium for Playwright
- **Remote access:** OpenSSH, Tailscale, TigerVNC

It removes snap. Docker is not included. An agent can install it.

## Package layer

Most of the first start was downloading and installing packages. The package layer has
them already installed, so the PC gets them from the USB drive.

- Ubuntu's ISO holds the server as two layers of files, and its installer copies one on
  top of the other. `build.sh` adds ours as the third.
- A release has the layer as a file of about 1.2 GB. `layer.sha256` in the release has its
  checksum. A wrong file stops the build.
- The layer only saves time. First boot runs the same package steps with and without it,
  and gets what is newer. A Git clone has no layer, and neither has a build that could
  not download it. Then `build.sh` puts only the newer kernel on the ISO, and the PC
  downloads the rest.
- It has the packages from Ubuntu, the GitHub CLI and Tailscale. Chrome and the agents
  come from their makers at the first start.
- The package names are in `root/usr/local/lib/t3os/packages.sh`, for first boot and for
  the layer.

To build one, on Linux with `sudo` and `squashfs-tools`:

```sh
stick/layer.sh
T3OS_LAYER=stick/.cache/t3os-packages.squashfs stick/build.sh
```

`layer.sh` also writes `t3os-packages.txt`, the list of the packages with their source
packages. Each release has it too. `layer.sh` stops when the layer is too large for a
GitHub release (2 GiB), or when Ubuntu's installer could not use it. The installer has no
network and takes GRUB for UEFI from the ISO, so the packages in the layer must fit those
older ones.

## Storage

The installer uses one disk.

| Mount | Contents | Size |
|---|---|---|
| `/` | Ubuntu and `/tmp` | Up to 100 GiB, ext4 |
| Swap | More room when memory is full | 32 GiB or the size of the RAM, whichever is larger, but at most an eighth of the disk. On a disk of 128 or 256 GB, the file `/swap.img` |
| `/var/lib/t3` | `~/.t3/userdata` and `~/.t3/runtime` | A quarter of the rest, from 32 to 128 GiB, XFS |
| `/home` | Projects, worktrees, caches and agent data | Everything else, XFS |

- `/home` gets about 58 GB on a 128 GB disk, 102 GB on 256 GB, and 248 GB on 500 GB.
- T3 Code's database has its own volume, so a full `/home` cannot stop it. With
  less than 64 GiB left after swap, it stays on `/home`.
- Everything else is on one mount, because hard links do not work across mounts.
- If `/home` cannot mount, the PC still starts, and SSH uses a copy of the home
  folder on the root volume. The first login can then take 3 minutes.
- To put T3 Code's data on a second SSD, see the
  [playbook](../setup/PLAYBOOK.md#second-ssd-on-a-new-box).

## Screens

Each agent session can have its own X display, made by the `t3os-space` daemon.
The `desktop` MCP server asks for it at the first desktop action. The screen and
its apps end 30 minutes after the session ends. Apps that the desktop tools start
can use at most 6 GB of memory and 1 GB of swap for each screen.

- Shells and T3 Code start without a `DISPLAY`. A stuck X server can stop even a
  headless Chromium that inherits it.
- After an agent calls `screen_info`, its next shell command gets the display of
  its screen. `agent-shell.sh` does this, through `BASH_ENV` for Codex and a
  `SessionStart` hook for Claude Code. An explicit `DISPLAY` wins (for example
  from SSH or `xvfb-run`), except one inherited from an outer agent that started
  this one.
- A job in tmux belongs to no agent (`/etc/tmux.conf`). It still gets the `DISPLAY` of the
  shell that starts its tmux session, and then it ends with that screen.
- Shells also get the variables of the T3 Code service, such as `T3CODE_HOME`. If an
  agent starts a test copy of T3 Code, that copy can use your real data.
- Codex keeps one `desktop` process for each thread until its app server restarts. Each
  one uses about 15 MB.
- The main screen is `:99`, on VNC port 5999. Screen N is `:100+N`, on VNC port
  5910+N. `tailscale serve` shares the ports on your tailnet. If you already
  forward such a port to something else, that stays, and the screen is only on `localhost`.
- T3 Code ends an agent after **Stop**, and 2 to 8 minutes after its last answer. The
  next message starts it again, and its first desktop action gives it the same screen
  back. At most 3 screens wait like this. With more, the oldest one closes early.
- `t3os-spaced` keeps a silent viewer on each screen. With no viewer, Xvnc shows one
  frame a second, and apps that wait for each frame look frozen.

`t3os-space list` shows the open screens.

The screens are made for agents, who see them only in screenshots:

- **1440x900.** Chrome and the main window of T3 Code fill the screen. If a command
  gives Chrome a size, Chrome keeps it (`/usr/local/bin/google-chrome`).
- **The bar is at the bottom,** so a point in a full-size app is the same point on the
  screen. It names the open windows. The active one has a pink line.
- **Dark.** Apps and pages that follow the system start dark. The settings are
  `/etc/gtk-3.0/settings.ini`, `/etc/gtk-4.0/settings.ini` and `90_t3os.gschema.override`.
- The look is in `/usr/local/share/themes/t3os` (Openbox) and `/etc/xdg/t3os`
  (`tint2rc`, the menu and the terminal). `/usr/local/lib/t3os/panel` starts it.
  `stick/art/render.py` draws the picture from `stick/art/t3os.svg`.

The bar uses IBM Plex Sans Condensed, and the t3os mark comes from Special Gothic
Expanded One. Both have the SIL Open Font License, which is next to the fonts in
`/usr/local/share/fonts/t3os`. The t3os mark, the window buttons and the picture are
our own.

## Kernel

- The PC runs the newest kernel of the next Ubuntu release (Linux 7.3 from 26.10),
  because newer PCs need its drivers. Canonical signs it, so Secure Boot works.
- A pin limits that source to kernel packages. Security updates install by
  themselves and start at the next restart.
- At each start, `t3os-kernel-check` looks for a crash of the running kernel and
  for a network card without a driver. It shows an error on the console, at SSH
  login and in the doctor. It never changes the kernel.
- Ubuntu's own Linux 7.0 is installed too. [Known catches](../README.md#known-catches)
  says how to use it.

## Clock

A PC with an empty battery can have a very wrong clock, and then downloads fail.
First boot compares the clock with `https://pkgs.tailscale.com` and corrects it. It
accepts an expired certificate, but still checks who signed it and for which host.
After that, chrony keeps the time from the servers of Ubuntu and Cloudflare.

On a restricted network, allow outbound UDP 123 (NTP) and TCP 4460 (NTS) to them.

## Memory

Firmware can keep memory for a built-in GPU. One PC with a Ryzen AI Max+ 395 kept
64 of its 128 GB. The doctor warns when more than a quarter is missing. Lower the
GPU memory in the firmware setup. On that PC this also worked from Linux, after a
restart:

```sh
cat /sys/class/drm/card*/device/uma/carveout_options   # the choices
sudo fwupdmgr --no-reboot-check set-bios-setting com.amd-gpu.uma_carveout '(8 GB)'
```

## Version

`VERSION` in the root of the repo has the number and the stage. Each release gets a
new number, also a small fix. The commit in it is a placeholder. Git fills it in when
it makes a tarball, and in a clone `build.sh` asks Git. Without a commit the build
stops. If you changed files in `stick/`, the record says `"modified": true` and keeps
the commit that you started from.

`build.sh` writes the first line of `/var/lib/t3os/history.jsonl`, the one record of
what a PC was installed from and how it was updated:

```json
{"time":"2026-12-22T03:10:00Z","kind":"install","version":"0.0.1","stage":"alpha","commit":"a9ff2c4...","modified":false,"build":"20261222-024500","by":"installer"}
```

- `commit` has all 40 characters. `build` is the build ID, also in `/etc/t3os/build-id`.
- An update adds a line. In every line, `version`, `stage`, `commit` and `modified`
  say what the PC runs after that event. An update that stops halfway keeps the old ones.
- `null` means unknown. Never guess a commit.
- Trust the order of the lines more than the times. The installer has no network, so
  first boot sets the time of the first line, after it corrected the clock.
- No host names, user names or addresses.
- The file has the append-only flag, so only `>>` works, as root. After you add a
  line, update the console too: replace the one line in `/etc/issue.d/t3os.issue` that starts with
  `t3os `. The new text is `t3os $(/usr/local/lib/t3os/release)`.

## Install test

Run `tests/vm-install.sh` before you write a stick from changed code. It needs a
Linux host with KVM, about 12 GB of free memory and 30 GB of disk. The packages are
listed at the top of the script. It takes 15 to 30 minutes.

It builds an ISO with test keys and installs it from a virtual USB drive onto an
empty disk. The hardware clock is 400 days wrong, and time servers are blocked.
After first boot it checks the version, the kernels, the clocks, file permissions, services, the
storage layout, KVM access and `bin/t3os-doctor`.

A clone tests the installer without a package layer. To test one, set `T3OS_LAYER` to its
file.

It does not test Wi-Fi, a Tailscale join, real firmware or `desktop.sh`. The other
tests need no VM: `python3 -m unittest discover tests`.

## Files

| File | Runs | Does |
|---|---|---|
| `build.sh` | your computer | Builds the ISO. `build.sh fetch` only downloads Ubuntu and the package layer |
| `layer.sh` | Linux, for a release | Builds the [package layer](#package-layer) |
| `secret.sh` | your computer, in a terminal | Asks for a password or key and saves it for the build |
| `flash.sh` | your computer, in a terminal | Shows the USB drive, asks, then writes and checks it, with live progress in the terminal and `.cache/flash.status` |
| `find.sh` | your computer | Finds your PCs by their SSH host key, on the tailnet and the local network |
| `wait.sh` | your computer | Finds the PC by build ID and name, prints each first-boot step, follows address changes, and ends with `ready: <address>` |
| `desktop.sh` | your computer | Sets up the agent screens, VNC and the `desktop` MCP server. Later changes come with [an update](../UPDATING.md) |
| `github.sh` | your computer | Gives the PC its own GitHub login, which you approve in the browser. Adds a GitHub SSH key, sets your Git name and optional signing. It needs `gh` |
| `grub.cfg` | stick | The boot menu |
| `autoinstall.yaml` | installer | Answers for Ubuntu's installer. `build.sh` fills in the user and time zone |
| `early.sh` | installer, start | Picks the disk. Stops when an internal disk is not empty |
| `screen.sh` | installer | Draws the installer's screen: the steps, live copy progress, and one clear message with a code when it stops or breaks |
| `late.sh` | installer, end | Copies `root/`, the settings and the SSH keys, and the kernel when there is no package layer. Sets up `sudo` and the network |
| `install-linux-user.sh` | first boot | Dev tools in the home folder |
| `root/` | the PC | All files that t3os adds to Ubuntu |

The main files in `root/`:

| File | Does |
|---|---|
| `usr/local/sbin/t3os-firstboot` | All steps of the first start. Each step leaves a stamp in `/var/lib/t3os`, so a retry skips finished steps. The dev tools install next to the agent screen and the agents. A blocked website does not stop the other steps |
| `usr/local/lib/t3os/storage.sh` | Swap, T3 Code data and `/home` |
| `usr/local/lib/t3os/clock.py` | Corrects a wrong clock |
| `usr/local/lib/t3os/packages.sh` | The names of the packages, for first boot and `layer.sh` |
| `usr/local/lib/t3os/release` | Prints the version, such as `Alpha Release 0.0.1 (a9ff2c4)`, from the history |
| `usr/local/bin/t3os` | [The command for agents](../docs/daily-use.md#the-t3os-command): facts, guidance, reports and the record of updates. The topics of `t3os guide` are in `docs/guide.txt` |
| `usr/local/bin/t3os-space` | The daemon for agent screens |
| `usr/local/lib/t3os/desktop_mcp.py` | The `desktop` MCP server. It needs only Python |
| `usr/local/lib/t3os/agent-shell.sh` | Gives each shell command the display of its session |
| `etc/t3os/AGENTS.md` | What agents must know about the PC. Claude Code and Codex load it in each session |
| `etc/t3os/firewall.nft` | The [firewall](../docs/security.md#the-firewall). `t3os-firewall.service` loads it before the network starts |
| `etc/claude-code/managed-settings.json`, `etc/codex/hooks.json` | What runs when a session starts: `t3os update --notice`, and for Claude Code also `agent-shell.sh` |
| `usr/local/sbin/net-watchdog` | Repairs a lost network. It never restarts the PC |
| `usr/local/sbin/t3os-kernel-check` | The kernel error at each start |
| `etc/sysctl.d/90-t3os.conf` | Restart after a crash, more file watchers, sandboxes for browsers |
