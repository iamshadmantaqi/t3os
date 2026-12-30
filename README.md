<img src="docs/header.svg" alt="t3os" width="100%">

> [!WARNING]
> This is an early alpha release. Use with caution. I'm sorry in advance for all the issues 🙃

## t3os is not for you.

It's not for me either. t3os was built for your agents.

If you only have one computer, you should not use t3os. If you plan to actually open and
look at the computer that you install this operating system on, you should not use t3os. If
you want something well maintained externally and reliable, you should not use t3os.

If you want an actual OS, t3os is not for you. It's literally just a bunch of hacks on top of
Ubuntu 26.04.

If you find yourself frustrated that your agents don't have what they need, that they waste
tokens calling syntaxes that your Mac doesn't support, that they hit permissions errors on
everything you want to do, that they're unable to take a screenshot to show you what work
they're doing, that multiple threads often step on each other and cause problems when you
work in parallel, that your resources aren't being utilized properly because of random
permission systems that are wasting half of your CPU, that you know your machine could do
more for your agents and it isn't. If any of that is true, you should give t3os a shot.

To put it simply, t3os is a headless operating system for you. Every image is created based
on your needs and expectations, and once flashed on a machine, that box is effectively now
subordinated into your fleet. If you have an old computer sitting around that could be
running agents, t3os is designed to be the best possible solution for those agents to run,
assuming you never plan on using the computer for other things.

I personally already run this operating system on half a dozen machines, and it has reduced
the machine-caused errors that my agents see in my day-to-day work by about 70% compared to
my Macs. Generally speaking, if the agent wants it, it's already there, and if it isn't, it
will be able to install it as it needs.

No more SSHing in just to type a sudo password. No more clicking 100 permission error flows
so that your agent can open a browser. It all kind of just works as long as your agent is
the one doing it.

\- [theo](https://x.com/theo)

# "The Slop Line"

Everything below this was written by my LLMs, not me.

## Start

**This erases the spare PC.** Open a coding agent on your own computer: T3 Code, Claude Code or
Codex. Paste this:

```text
Set up t3os for me. Run this command, then follow ~/t3os/setup/PLAYBOOK.md:
sh -c 'd=$(mktemp -d ~/.t3os.XXXXXX) && curl -fsSL https://github.com/pingdotgg/t3os/releases/latest/download/t3os.tar.gz | tar xzf - -C "$d" && mv "$d/t3os" ~ && rmdir "$d"'
If ~/t3os already exists, use that folder.
```

The agent looks at how your computer is set up and shows you one short plan. Say "go", and
it makes the stick, tells you what to press on the PC, and connects everything. Plan 30 to
60 minutes. Most of that is waiting.

The agent needs permission to run commands on your computer. The plan names
each drive that it erases, and has a table of what gets copied to the PC. You can read
[the playbook](setup/PLAYBOOK.md) first.

No agent? [Set it up by hand](docs/setup-by-hand.md).

After that, [daily use](docs/daily-use.md) says how to give it work, watch an agent, update
the PC and [remove t3os](docs/daily-use.md#remove-t3os). [Why agents need this](docs/why.md)
has the longer story.

## What it does to the PC

- **It erases the disk.** t3os cannot bring back your old system or files. Never use the
  USB stick to update. It erases the PC again.
- **It gives agents full control.** They can install programs and change every
  setting. `sudo` needs no password.
- **It stays awake,** and it restarts by itself after a crash.
- **It lets you in over SSH, with your key only.** A firewall refuses other new
  connections from the internet. Your own network can open what an agent starts. The
  disk is not encrypted. Read [Security](docs/security.md).
- **It counts itself once.** After the install, the PC sends us one anonymous "install
  completed" ping. [See all of it, or turn it off](docs/security.md#what-t3os-sends).

It installs normal Ubuntu 26.04 Server with Claude Code, Codex, [T3 Code](https://t3.codes)
and the settings that agents need. It is not a new Linux distribution.

## What you need

- A spare PC with a 64-bit Intel or AMD processor, 8 GB of RAM and 128 GB of disk.
  256 GB or more is better.
- A USB drive of 8 GB or more. It gets erased too.
- A Mac or Linux computer with about 10 GB free, to make the stick. Windows may work
  through WSL2, but nobody has tried it on a real PC.
- An Ethernet cable for the first start, if you can. Wi-Fi also works.
- A Claude or ChatGPT account, or an API key
- Optional: [Tailscale](https://tailscale.com), to reach the PC from anywhere

No spare PC yet? [Try it in a virtual machine](docs/setup-by-hand.md#try-it-in-a-virtual-machine).

## Status and limits

**This is Alpha Release 0.0.8.** It is early, and things will break.

Checked on 2026-12-26.

**Tested:** the full install test passes in virtual machines (smallest: 8 GB of RAM and
a 64 GB disk). 0.0.2 was installed on one real PC by
an early tester, and several more installs have finished since then. 0.0.1 was installed over Wi-Fi on a Minisforum mini PC (AMD Ryzen 7 255); its first
start took 10 minutes with no failed steps. Three more mini PCs (AMD Ryzen, Intel Core
Ultra) and two servers run versions from before 0.0.1.

**Not tested:** laptops, older PCs, Intel Macs.

**Does not work:** ARM processors.

- **t3os updates only with your yes.** An agent tells you about a new release and
  [updates the PC](docs/daily-use.md#updates) if you agree. The disk layout stays.
- **No rollback.** An update saves the files that it changes. If an agent breaks the
  system, you repair it or install again.
- **No backup.** Push your work to Git. Everything else is on one disk.
- **No VPS.** The installer needs a network that gives out addresses (DHCP). Many rented
  servers do not have one, and then the first start waits forever.
- **The firewall trusts your own network.** People in the same office or house can open a
  server that an agent starts. [Open a port or turn it off](docs/security.md#the-firewall)
- **No disk encryption.** Whoever takes the PC can read the logins on it.
- **One disk.** The installer picks the largest internal SSD of 60 GB or more, or else
  the largest internal disk. It never picks a USB drive. Disconnect all other disks.
  ERASE does not start while there is more than one. Before
  you connect an old one again, read
  [this catch](#the-pc-does-not-start-with-a-disk-from-an-older-ubuntu).
- **Wi-Fi needs a normal password.** Networks with a login page do not work.
- **First boot downloads the newest version of each tool.** If one download fails,
  the PC says so on its screen.

Some Wi-Fi and graphics cards have problems. Read [Known catches](#known-catches)
before you choose a PC.

## Help

Open an [issue](https://github.com/pingdotgg/t3os/issues). Say which PC you have and
what its screen shows. In `~/t3os` on your own computer, run
`bin/t3os-doctor --share t3os` and add what it prints. It hides names and addresses.
Report security problems [in private](SECURITY.md).

An agent on the PC can also write the report: ask it to "report this to t3os". It
shows you the text, and sends it to us [in private](docs/security.md#what-t3os-sends)
when you say yes. We cannot answer those.

## Known catches

Problems that we know about, with checks and commands. **You can point your agent
here.** The commands run on the PC, for example after `ssh t3os`. We tested them in a
virtual machine on 2026-12-20. Where no real hardware was tested, the text says so.

### MediaTek MT7925 (RZ717) Wi-Fi crashes the PC

- **You see:** the PC restarts by itself. Its screen and SSH then show
  `ERROR: kernel ... has a problem on this machine`.
- **Check the card:** `lspci -nn | grep -iE '14c3:(7925|0717)'` prints a line.
- **Check the crash:** `sudo grep -rl mt7925_mac_sta_poll /var/lib/systemd/pstore` prints
  a file name.
- **Do:** connect Ethernet and turn Wi-Fi off. Ethernet alone is not enough, because the
  crash also comes while Wi-Fi is only a backup.

  ```sh
  sudo mv /etc/t3os/wifi.yaml /etc/t3os/wifi.yaml.off
  sudo rm /etc/netplan/61-t3os-wifi.yaml
  sudo netplan apply
  ```

  Turn it on again with
  `sudo mv /etc/t3os/wifi.yaml.off /etc/t3os/wifi.yaml && sudo /usr/local/sbin/t3os-wifi`.

  If these files do not exist, t3os did not set up Wi-Fi. Something else on the PC did, so
  turn it off there.
- **If you need Wi-Fi:** [use Linux 7.0](#use-linux-70-instead-of-73). The bug came with
  Linux 7.1. Nobody has tested 7.0 on this card yet.
- **Open:** the
  [fix](https://git.kernel.org/pub/scm/linux/kernel/git/next/linux-next.git/commit/?id=c7d0d7e84aacfff260a0a92c9b2c0b792316ab6d)
  is not in any release. An update does not help yet.

### The PC restarts again and again, a few seconds after Linux starts

- **You see:** this on 0.0.6 or older, also in rescue mode. We know it from a Lenovo IdeaPad
  S145 (AMD Ryzen 5 3500U). Its hardware watchdog, which restarts a PC that hangs, is broken.
- **Check:** connect a screen and a keyboard. After a failed start, the GRUB menu stays for 30
  seconds. Press `e`, add a space and `module_blacklist=sp5100_tco,iTCO_wdt` to the end of the
  line that starts with `linux`, and press Ctrl+X. If the PC now stays on, it is this problem.
- **Do:** that was only for one start. Before the next restart, connect with SSH from your
  computer, because the PC's own screen has no password login. Run
  `sudo systemctl disable hw-watchdog-load.service`. Setup also restarts the PC at its end.
- **Open:** newer releases stop by themselves after one bad start. We do not know yet why this
  watchdog fails.

### NVIDIA graphics cards have no driver

- **You see:** programs cannot use the card. After you install only the driver,
  `modinfo nvidia` still says `Module nvidia not found`.
- **Check:** `lspci -nn | grep -i nvidia` prints a line, and `uname -r` starts with 7.3.
- **Do:** install the driver together with Ubuntu's ready-made modules for Linux 7.0 and 7.3:

  ```sh
  sudo apt-get update
  sudo apt-get install -y linux-modules-nvidia-620-open-generic linux-modules-nvidia-620-open-generic-hwe-26.04-edge nvidia-driver-620-open && sudo reboot
  ```

  This driver is for GTX 16, RTX 20 and newer cards. For GTX 750, GTX 9 and GTX 10 cards,
  write `580` in place of `620-open` in all three package names.

  An automatic update can bring a kernel before its modules. Run this again, and if
  `modinfo nvidia` still fails, try later. Until then,
  [use Linux 7.0](#use-linux-70-instead-of-73).
- **Open:** `580` works on a GTX 1060 with Linux 7.3 and Secure Boot on. Nobody has tested
  `620-open` with a real card, or either driver with Linux 7.0.

### Some Broadcom Wi-Fi cards have no driver

- **You see:** no Wi-Fi, for example on an old Intel MacBook. The PC's screen can show
  `No working driver for ... Broadcom`.
- **Check:** `lspci -nnk | grep -iA3 'network controller.*broadcom'` shows the card and no
  line with `Kernel driver in use`.
- **Do:** use Ethernet. Or run `sudo apt-get install -y broadcom-sta-dkms`, and then
  [use Linux 7.0](#use-linux-70-instead-of-73).
- **Open:** the driver may not build for Linux 7.3. Nobody has tested this with a real card.

### A browser does not start inside `bwrap`

- **You see:** `No usable sandbox!` from Playwright's Chromium, or
  `The SUID sandbox helper binary was found, but is not configured correctly` from Chrome.
  This happens inside a sandbox that an agent made with `bwrap`.
- **Check:** `bwrap --dev-bind / / --unshare-user unshare -Ur true` says
  `Operation not permitted`.
- **Do:** start the browser outside of `bwrap`, for example with the `desktop` tools or in
  Full access mode. Or turn off the rule of Ubuntu that blocks it:

  ```sh
  sudo ln -s /etc/apparmor.d/bwrap-userns-restrict /etc/apparmor.d/disable/
  sudo apparmor_parser -R /etc/apparmor.d/bwrap-userns-restrict
  ```

  To turn it on again, delete that link in `disable/` and run
  `sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict`.
- **Open:** t3os does not turn it off by itself.

### The PC stays off after a power cut

- **You see:** the power is back, and the PC is not.
- **Check:** Linux cannot read this setting. Look in the firmware setup.
- **Do:** connect a screen and a keyboard, and run
  `sudo systemctl reboot --firmware-setup`. The PC restarts into its firmware setup. Turn
  on "restore on AC power loss" or a similar name.

### The PC does not start with a disk from an older Ubuntu

- **You see:** you connected a disk with an older Ubuntu Server or t3os on it, and now the
  PC does not start.
- **Check:** its screen says `VG name ubuntu-vg is used by VGs`, and the last line counts
  up and says `no limit`.
- **Do:** turn the PC off and disconnect that disk. The PC starts again, and nothing is
  lost. To use the old disk, change the name on it first. Start the PC, and connect the
  disk with a USB adapter while the PC runs. Find its part with `LVM2_member`, here
  `sda3`. Do not take the one with `/` below it. That is the disk of the PC.

  ```sh
  lsblk -o NAME,SIZE,MODEL,FSTYPE,MOUNTPOINTS
  sudo vgrename $(sudo pvs --noheadings -o vg_uuid /dev/sda3) old-disk
  sudo vgchange -ay old-disk
  sudo lvs old-disk
  sudo mount /dev/old-disk/home /mnt
  ```

  `lvs` lists what you can mount. Many disks have only `ubuntu-lv`. After this, the disk
  can stay connected, also inside the PC.
- **Open:** both systems use the name `ubuntu-vg`. A later release can give t3os its own.

### `t3os.local` stops working

- **You see:** the PC does not answer as `t3os.local` after a restart. Its address and
  Tailscale still work.
- **Check:** `systemctl status avahi-daemon | grep running` shows the name with a number,
  such as `[t3os-2.local]`.
- **Do:** `sudo systemctl restart avahi-daemon`, or use `t3os-2.local` until the next
  restart.
- **Open:** Avahi takes its own packet for another PC with the same name. It is rare. A
  later release can prevent it.

### T3 Code says that the tunnel address did not resolve

- **You see:** the PC looks offline in T3 Code, but SSH works.
- **Check:** `t3 connect status` says `missing from public DNS`.
- **Do:** wait. T3 Code 0.1.18 and newer repairs this by itself: it asks for the address
  again after 5 minutes, and it can take 30 more to appear everywhere. If it stays away, turn
  T3 Connect off and on in Settings. If you have only SSH, run `t3 connect link` and then
  `t3 service restart`. If `t3 service status` shows an older version or `restart-pending`,
  run `t3 update --yes`. A restart and an update both stop running agent turns.
- **Open:** nobody knows yet why the address disappears.

### The PC leaves your tailnet after 180 days

- **You see:** the PC is gone from Tailscale. SSH on your own network still works.
- **Check:** `tailscale status --json | jq -r .Self.KeyExpiry` prints a date. `null` means
  that it never expires.
- **Do, before that date:** open the PC in the
  [admin console](https://login.tailscale.com/admin/machines) and choose **Disable key
  expiry**.
- **Do, after it:** run
  `ssh -t -o HostName=t3os.local t3os 'sudo tailscale up --operator=$USER'` on your
  computer, in the same network, and open the link. Then disable the expiry.

### `apt-get update` fails and names `stonking`

- **You see:** some time after July 15, 2027, `sudo apt-get update` fails. Then agents
  cannot install packages.
- **Check:** the error names `stonking`. That is Ubuntu 26.10, where Linux 7.3 comes from.
  Ubuntu removes its archive after its end.
- **Do:** delete that source. By then Ubuntu 26.04 has its own newer kernel, and apt picks
  the newest version by itself.

  ```sh
  sudo rm /etc/apt/sources.list.d/t3os-kernel.sources /etc/apt/preferences.d/t3os-kernel
  sudo apt-get update
  ```

### The doctor prints warnings on a healthy PC

A `WARN` for `sandbox.harness` is normal. Claude Code and Codex ask for permission when you
start them over SSH. In T3 Code you choose this for each thread. Look at all other lines.

### Use Linux 7.0 instead of 7.3

t3os starts Linux 7.3, because new PCs need it. Ubuntu's own Linux 7.0 is installed too.

**Try it.** This counts for one start. `uname -r` then begins with 7.0. The next restart
goes back to 7.3.

```sh
v=$(ls /boot/vmlinuz-7.0.* | sort -V | tail -n 1 | sed 's|.*/vmlinuz-||')
sudo grub-reboot "Advanced options for Ubuntu>Ubuntu, with Linux $v" && sudo reboot
```

**Stay on it.** Run this while Linux 7.0 is running. Ubuntu keeps updating 7.0.

```sh
sudo apt-get purge -y linux-image-generic-hwe-26.04-edge 'linux-image-7.3*' 'linux-modules-7.3*' 'linux-main-modules-*-7.3*'
sudo reboot
```

**Go back to the newest kernel.** With an NVIDIA driver, use the next command instead.

```sh
sudo apt-get update && sudo apt-get install -y linux-image-generic-hwe-26.04-edge && sudo reboot
```

**Go back with the [NVIDIA driver](#nvidia-graphics-cards-have-no-driver).** Ubuntu's newest
7.3 can be ahead of its NVIDIA modules. This asks for the modules of exactly that kernel. If
Ubuntu does not have them yet, it says `Unable to locate package` and installs nothing. Stay on
7.0 then, and try again in some weeks. If you used `580`, write it in place of `620-open`.

```sh
sudo apt-get update
v=$(apt-cache depends linux-image-generic-hwe-26.04-edge | sed -n 's/.*Depends: linux-image-//p')
sudo apt-get install -y linux-image-generic-hwe-26.04-edge "linux-modules-nvidia-620-open-$v" linux-modules-nvidia-620-open-generic-hwe-26.04-edge && sudo reboot
```

We tested this only with Ubuntu's package lists, not on a PC with an NVIDIA card.

## License

[MIT](LICENSE). t3os is a set of scripts. Your computer builds the installer from
Ubuntu and a file of packages from Ubuntu, GitHub and Tailscale, which comes with each
release. Your PC downloads Claude Code, Codex, Chrome and the other tools from
their makers. Their terms apply to you. Ubuntu is a trademark of Canonical. t3os is
not made or endorsed by Canonical, Anthropic, OpenAI, Google or Tailscale.
