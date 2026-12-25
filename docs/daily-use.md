# Daily use

In these examples the PC is called `t3os`, and `ssh t3os` works. Commands that
start with `bin/` or `stick/` run on your own computer, in the `~/t3os` folder.

## Give it work

- **T3 Code:** click **New thread**, pick the PC as the environment, and choose a
  project or **No project** (needs no repository). For a quick check, ask "What
  is the name of this computer, and which folder are you in?".
- **SSH:** run `ssh t3os`, then `claude` or `codex`. Start `tmux` first if the work
  must go on after you close the connection.

Keep projects in `~/Code` on the PC.

To open a web server that an agent started, use the **Servers** list of the thread
in T3 Code. Without T3 Code, run `ssh -L 3000:localhost:3000 t3os` and open
<http://localhost:3000>.

Optional setup in T3 Code:

- **Link computers:** open **Settings → Environments → Linked environments → Link**
  so agents on one computer can send work to the other (one-way unless you tick
  **Also link … back**).
- **Copy settings:** to change only the PC, pick it under **Applying settings for …**
  at the top of Settings. To copy a value to every connected computer, choose
  **All environments**, open the layers icon next to a differing setting, and click
  **Apply to all** (offline computers keep their values).
- **More providers:** open **Settings → Providers**, choose the PC, turn on a provider
  such as Antigravity, install it there if missing, and click **Sign in**.
- **Skills:** copy your skills from `~/.claude/skills`, `~/.codex/skills`, or
  `~/.agents/skills` to the PC after checking them for passwords and local paths.

## Watch an agent

An agent gets a private screen when it first needs one. It goes away when the
session ends. There is also one main screen that is always there.

With Tailscale, open `vnc://t3os:5999` in a VNC viewer. A Mac has one: in Finder,
choose **Go → Connect to Server**. Without Tailscale, run
`ssh -L 5999:localhost:5999 t3os` and open `vnc://localhost:5999`.

The password is in `~/.config/t3os/vnc-password` on the computer that you used for
the setup.

- Click **t3os** in the bar at the bottom, or press Super+A, and choose a screen. It
  opens for watching only.
- To use the mouse and keyboard there, press F8 (on a Mac, fn+F8), choose **Options**,
  then **Input**, and turn off **View only**. To go back, press F8 and choose
  **Disconnect**. If F8 opens the menu of your own viewer, such as TigerVNC, choose
  **Send F8** in it first.
- You can also open a screen directly: `vnc://t3os:5911` is screen 1,
  `vnc://t3os:5912` is screen 2.
- For your own picture on all screens, save it on the PC as
  `~/.config/t3os/wallpaper.png`. New screens use it. For the main screen, also run
  `systemctl --user restart t3os-panel`.

## Updates

These update by themselves: Claude Code and Codex each hour, and Ubuntu security
fixes, Chrome, the GitHub CLI and Tailscale each day. Running agents keep their
version until they end, and an open Chrome keeps its version until it closes. An
update of Tailscale restarts it. This can end an SSH session over Tailscale, so use
`tmux` for work that must go on.

A new Linux kernel starts at the next restart. The PC never restarts for an update, so
restart it now and then. It waits for a restart if
`ssh t3os ls /var/run/reboot-required` finds a file.

You update these:

| What | How |
|---|---|
| T3 Code | The **Update** button in T3 Code, or `ssh -t t3os t3 update` |
| Other Ubuntu fixes | `ssh -t t3os 'sudo apt update && sudo apt full-upgrade'` |
| t3os itself | Tell an agent on the PC: `Update t3os. Run "t3os update" and follow it.` |

An agent updates t3os, not a script. It reads the release notes, compares them with
your PC, and applies what fits. It keeps the settings that you changed.

- **Nothing starts without your yes.** When a new release is out, an agent tells you,
  at most about once a day. Say no, and you hear nothing more about that release.
- **It does not restart the PC or T3 Code.** It tells you when that is needed.
- **To see what happened,** run `ssh t3os t3os info`. It shows the installed version and
  each update since, also one that did not finish. The record is
  `/var/lib/t3os/history.jsonl`, and it stays on the PC.
- **To go back,** ask an agent to restore the files in `/var/lib/t3os/backup`. That does
  not undo package updates.
- **The disk layout never changes.** That needs a new install.

## Restart or turn off

```sh
ssh t3os sudo reboot
ssh t3os sudo poweroff
```

A short press on the power button does nothing. T3 Code starts again by itself
after a restart.

After a power cut the PC [may stay off](../README.md#the-pc-stays-off-after-a-power-cut).

## Which version it runs

The PC shows it on its screen and at each SSH login: `t3os Alpha Release 0.0.1 (a9ff2c4)`.
The part in brackets is the Git commit. To look it up, add it to
`https://github.com/pingdotgg/t3os/commit/`.

```sh
ssh t3os cat /var/lib/t3os/history.jsonl
```

The first line says what the PC was installed from, and the last line what it runs
now. The file stays on the PC.

## The `t3os` command

Your agents use it, and you can too: `ssh t3os t3os info`.

| Command | Does |
|---|---|
| `t3os info` | Version, updates and hardware of the PC, and if a newer release is out |
| `t3os guide` | [Known catches](../README.md#known-catches) from the newest release. It also works offline |
| `t3os feedback` | Writes a report about t3os. It is sent only after you say yes |
| `t3os update` | What a newer release changes, and how an agent applies it |
| `t3os doctor` | The check below, on the PC itself |

The command prints and records. It never changes the system by itself.

## Check the PC

```sh
bin/t3os-doctor t3os
```

The doctor changes nothing on the PC. It prints a line for each problem. Look at each
line with `FAIL`. Some lines with `WARN`
[are normal](../README.md#the-doctor-prints-warnings-on-a-healthy-pc).

## When something is wrong

First read [Known catches](../README.md#known-catches), or give that link to your
agent. It has the problems with hardware, the kernel, Tailscale and T3 Connect.

**The screen says `dev tools incomplete`.** A download failed. See which one:

```sh
ssh t3os 'grep -E "MISS|failed" /var/lib/t3os/tools.log'
```

Let your agents finish before the next command, because it restarts the PC at the end,
also when a download fails again. It installs what is missing and updates the screen:

```sh
ssh t3os 'sudo rm -f /var/lib/t3os/done /var/lib/t3os/tools.done && sudo systemctl start t3os-firstboot'
```

**The screen says `incomplete, ... failed`.** A website was blocked or down. The rest is
installed. This runs the failed steps again, and restarts the PC at the end:

```sh
ssh t3os 'sudo rm /var/lib/t3os/done && sudo systemctl start t3os-firstboot'
```

**First boot stops at a step.** It tries again every 20 seconds. Read the log:

```sh
ssh t3os 'tail -n 20 /var/lib/t3os/*.log'
```

**The screen says `Tailscale not joined`.** The key on the stick was wrong, too old or
used before. On your own network, run this and open the link. The second command shares
the agent screens on your tailnet:

```sh
ssh -t t3os 'sudo tailscale up --operator=$USER'
stick/desktop.sh t3os
```

**The PC does not answer.** Look at its screen. It shows its address and an error,
if there is one. On your own network, try `ssh -o HostName=t3os.local t3os`.
`stick/find.sh` searches your network for the PC. You cannot log in at its own
keyboard, unless you set `T3OS_PASSWORD_HASH`
[before the install](../stick/README.md#settings).

**You have a new Wi-Fi network or password.** Connect Ethernet and open the Wi-Fi
file with `ssh -t t3os sudo nano /etc/t3os/wifi.yaml`. It must look like this, with
the same spaces at the start of each line. Then run
`ssh t3os sudo chmod 600 /etc/t3os/wifi.yaml` and restart the PC.

```yaml
      access-points:
        "Home Network":
          password: "your password"
```

**The disk gets full.** Agents keep large files in `~/.cache`, and nothing deletes
them. `ssh t3os 'du -sh ~/.cache/* | sort -h | tail'` shows the largest folders.

**The memory gets full.** T3 Code limits its agents, but the kernel can still stop T3
Code itself. To protect it, run `ssh t3os t3 service protect --yes` and then
`ssh t3os t3 service restart`.

**No agent can open a screen.** This closes the open agent screens and starts the
service again:

```sh
ssh t3os systemctl --user restart t3os-spaced
```

## Change the name of the PC

Run this on the PC. SSH over Tailscale stops for a moment.

```sh
new=my-pc
sudo sed -i "s/^127\.0\.1\.1 .*/127.0.1.1 $new/" /etc/hosts
sudo hostnamectl set-hostname "$new"
sudo sed -i "s/^\(  t3os: .*ssh [^@]*@\)[^ ]*/\1$new/" /etc/issue
sudo tailscale set --hostname=
sudo systemctl restart avahi-daemon tailscaled
```

A name that you set in the Tailscale admin console wins. Change the name in your
`~/.ssh/config` too.

## Remove t3os

There is no uninstall. You install another system over it.

1. Push your work to Git, and copy other files from the PC.
2. Do the steps in [If you lose the PC or the stick](security.md#if-you-lose-the-pc-or-the-stick).
   They remove its keys and logins from your accounts.
3. Start the installer of another system, such as Windows or Ubuntu, and let it
   erase the disk.
4. On your own computer, delete `~/t3os`, `~/.config/t3os` and the `Host t3os`
   part of `~/.ssh/config`. Keep them if you have another t3os PC.
5. Write over the USB drive.
