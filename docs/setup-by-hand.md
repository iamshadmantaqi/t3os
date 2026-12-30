# Set up by hand

These are the steps that the setup agent does for you. You need a Mac or Linux
computer, the PC, and a USB drive of 8 GB or more. Read
[Security](security.md) first.

Run the commands on your own computer, in a terminal.

## 1. Get the files

First install the tools that you need:

- **Mac:** run `xcode-select --install`, and then `brew install xorriso` with
  [Homebrew](https://brew.sh).
- **Ubuntu or Debian:** run `sudo apt install python3 curl xorriso`.
- **Fedora:** run `sudo dnf install xorriso`.
- **Arch:** run `sudo pacman -S libisoburn`.

Then get t3os:

```sh
sh -c 'd=$(mktemp -d ~/.t3os.XXXXXX) && curl -fsSL https://github.com/pingdotgg/t3os/releases/latest/download/t3os.tar.gz | tar xzf - -C "$d" && mv "$d/t3os" ~ && rmdir "$d"'
cd ~/t3os
```

If you have an old `~/t3os` folder, rename it first. Old files must not get into the
installer.

If `~/.ssh/id_ed25519.pub` does not exist, make a key with
`ssh-keygen -t ed25519`. The PC accepts only this key. If you give it a passphrase, run
`ssh-add` before step 5, because the scripts cannot ask for it.

## 2. Write the settings

Make the file `~/.config/t3os/build.env`:

```sh
mkdir -p ~/.config/t3os/secrets && chmod -R go= ~/.config/t3os
cat > ~/.config/t3os/build.env <<'EOF'
SSH_KEYS_FILE=~/.ssh/id_ed25519.pub
T3OS_HOSTNAME=t3os
EOF
```

Change `t3os` to a name for this PC, such as `minisforum-1`. Each PC needs its own name. The
examples below say `t3os`, so use your name there too.

This is enough for a PC on Ethernet. The login name on the PC is your login name
on this computer. Add lines for more:

| Line | What it does |
|---|---|
| `T3OS_USER=sam` | Another login name |
| `T3OS_TIMEZONE=Europe/Berlin` | Another time zone |
| `WIFI_SSID="Home Network"` and `WIFI_PASS_FILE=~/.config/t3os/secrets/wifi` | Joins this Wi-Fi network |
| `TS_AUTHKEY_FILE=~/.config/t3os/secrets/tailscale` | Joins your tailnet with a [Tailscale auth key](https://login.tailscale.com/admin/settings/keys) |
| `T3OS_INSTALL_PING=0` | Turns off the [anonymous ping](security.md#what-t3os-sends) after the install. `DO_NOT_TRACK=1` works too |

Make a Tailscale key that is **not** reusable. It works once, so nobody can use it
again if you lose the stick.

These commands ask for the Wi-Fi password and the Tailscale key, and write the two
files. You do not see what you type.

```sh
stick/secret.sh wifi
stick/secret.sh tailscale
```

All settings are at the top of [`stick/build.sh`](../stick/build.sh).

## 3. Make the stick

```sh
T3OS_CONFIG=~/.config/t3os/build.env stick/build.sh
```

The first time, this downloads about 4 GB: Ubuntu, and the packages that t3os adds. If it
says that it could not get the packages, the stick still works, and the PC downloads them
in step 4. It ends with `built ... (build <id>)`.
Write down the ID.

Plug in the USB drive and find its name:

```sh
diskutil list external physical        # Mac, for example disk4
lsblk -d -o NAME,TRAN,SIZE,MODEL       # Linux, for example sdb
```

Write the installer to it. **This erases the whole drive.** The command shows the
drive first. Check the model and the size, and then type `erase`.

```sh
stick/flash.sh disk4
```

It asks for the password of your computer. Wait for `wrote and verified`.

## 4. Install

1. Copy every file you want to keep from the PC to another place.
2. Disconnect all other drives from the PC. The installer picks the disk by
   itself. Do not connect a disk with an older Ubuntu again before you read
   [this](../README.md#the-pc-does-not-start-with-a-disk-from-an-older-ubuntu).
3. Plug in the stick and the Ethernet cable. Turn the PC on.
4. Open the boot menu and choose the USB drive. The key is often F7, F11 or F12.
   A PC with an empty disk usually starts the stick by itself.
5. If the disk is empty, the install starts after 5 seconds. If not, it stops and
   names the disk. Then restart, press a key during the countdown, and choose the
   entry with **ERASE**. It works only with one internal disk.
6. The PC installs for about 5 minutes and restarts. Take out the stick when the screen
   goes black, not before. If you pull it out earlier, the install stops with an error.
7. It now downloads and installs the tools. This usually takes 5 to 15 minutes,
   longer on a slow network (10 to 30 minutes without the package layer). The screen
   shows each step. At the end it says `ready`, and the PC restarts one more time.
   Wait for that.
8. If you want the PC to start by itself after a power cut, open its firmware settings
   now and turn on "restore on AC power loss" or a similar setting.

## 5. Connect

To follow first boot from your computer, run `stick/wait.sh <user> <build-id> t3os`
with the build ID from step 3. It prints `ready: <address>` when the PC is done.
Or run `stick/find.sh` once the PC is ready to get its address.

Add this to `~/.ssh/config` (if an entry for `t3os` exists, change it; `ssh` uses
only the first match):

```text
Host t3os
  HostName <address>
  User <user>
  UserKnownHostsFile ~/.config/t3os/known_hosts
```

The address can change. `t3os.local` is often better on your own network. With
Tailscale, use `t3os`.

Before step 6, and again if you change `HostName` to the Tailscale name, confirm
both the hostname and the build ID from step 3 (an old PC can hold the name or
address, and all PCs from this computer share one SSH host key):

```sh
ssh t3os 'hostname; cat /etc/t3os/build-id'
```

## 6. Finish

Set up the agent screens:

```sh
stick/desktop.sh t3os
```

Sign in to what you use. Each command prints a link or a code. Open it in the
browser on your computer.

```sh
ssh -t t3os claude auth login
ssh -t t3os codex login --device-auth
ssh -t t3os gh auth login --hostname github.com --git-protocol ssh --web
```

If OpenAI refuses device code login for Codex, turn on device code login in your ChatGPT
security settings (or workspace permissions), or run
`ssh -L 1455:localhost:1455 t3os codex login` and open the link it prints on this
computer. Do not copy `~/.codex/auth.json` from another computer.

If you use GitHub, also set the name for your commits:

```sh
ssh t3os 'git config --global user.name "Your Name"; git config --global user.email you@example.com'
```

## 7. Add the PC to T3 Code

Choose one:

| How you want to reach it | Command |
|---|---|
| Tailscale | `ssh t3os t3 pair --tailscale` |
| [T3 Connect](https://github.com/pingdotgg/t3code/blob/main/docs/user/remote-access.md): from anywhere, with a T3 account | `ssh t3os t3 connect --for you@example.com` |
| Your own network only | `ssh t3os 't3 up --lan --yes; sleep 10; t3 pair'` |

- **T3 Connect** prints a code. In T3 Code, open your account menu, then **T3
  Connect**, and approve the same code. Check your email address in the command.
  Whoever owns that account can control the PC. A free account links 3 machines.
- **The other two** print a QR code, an **App link**, and a **Pairing URL**. Open the
  **App link** (T3 Code asks "Add the backend at ...?"), scan the QR code with your phone,
  or paste the **Pairing URL** under **Settings → Environments → Add environment**. On a
  local network without HTTPS, `app.t3.codes` cannot pair: open the **Pairing URL** in a
  browser, or use the desktop or phone app. The link works once and for 5 minutes. Treat
  it as a password and do not share it.
- **Tailscale** needs MagicDNS and HTTPS certificates. Turn both on at
  <https://login.tailscale.com/admin/dns>. HTTPS certificates put the PC's full Tailscale
  name (such as `t3os.your-tailnet.ts.net`) in a public certificate list; people can read
  the name there, but cannot reach the PC. Then open the PC in the
  [admin console](https://login.tailscale.com/admin/machines) and choose **Disable key
  expiry**. If you do not, the PC leaves your tailnet after 180 days.

## 8. Check

```sh
bin/t3os-doctor t3os
```

Run the check for each agent you signed in to in step 6.

- For Claude Code, run `ssh t3os 'claude -p "Reply with only: ok" </dev/null'`.
- For Codex, run `ssh t3os 'codex exec --skip-git-repo-check "Reply with only: ok" </dev/null'`.

[Known catches](../README.md#the-doctor-prints-warnings-on-a-healthy-pc) explains the
warnings that are normal.
Now write over the USB drive, or keep it in a safe place. It holds the keys of
your PC. The same secrets are on your computer, in `~/.config/t3os/secrets` and
`~/t3os/stick/.cache`. Delete these two folders if you do not plan another PC.

## Try it in a virtual machine

You can look at t3os before you erase a PC. Do steps 1 to 3, but do not write the USB
drive. The installer is the file `stick/.cache/t3os-*.iso`.

Make a virtual machine on a computer with an Intel or AMD processor:

- 8 GB of memory, 4 CPU cores and an empty disk of 64 GB or more
- the ISO as its CD drive
- BIOS or UEFI firmware. Both work.
- a bridged network, if you can. Then it gets its own address on your network, and
  `stick/find.sh` finds it.

Start it. The install begins by itself, because the disk is empty. After a few minutes
the machine restarts. Remove the ISO from its CD drive then. If it starts from the ISO
again, the screen says that the disk is not empty: remove the ISO and restart. Then go on
with [step 5](#5-connect). When you delete the machine, delete the ISO too. It holds your
keys and passwords.

We tested this with QEMU and KVM on Linux, also with the disk and CD drive that Proxmox
uses by default. It also works in Hyper-V: Generation 2, static memory, an External virtual
switch, and Secure Boot with the template `Microsoft UEFI Certificate Authority`. It also
works in VMware ESXi 8: UEFI with Secure Boot off, PVSCSI disk, VMXNET3 network, and a SATA
CD drive. We did not test VirtualBox. A Mac with Apple silicon does not work, because it has
another kind of processor.
