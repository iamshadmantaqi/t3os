# Security

Use t3os on a PC that has nothing else on it. The idea is simple: agents may do
everything on this machine, so keep everything else off it.

## What agents can do

- They run as your user, and `sudo` needs no password. So each agent can read and
  change every file on the PC, also the files and logins of the other agents.
- They can use every account that is signed in on the PC. Give the PC its own
  tokens with few rights when you can.
- A web page or a file can contain instructions that trick an agent. On this PC
  such a trick has the same power as the agent.

Never sign in to your email, your bank or your password manager on this PC.

## Who can reach the PC

| From | What they reach |
|---|---|
| Your home network | SSH, with your key only. The name `t3os.local`. T3 Code, with a pairing code. Each server that listens on all addresses. |
| Your tailnet | The same, and the agent screens |
| The internet | SSH, with your key only, and Tailscale's own port. Most home routers block these too. |

- **Agent screens** use VNC. They listen on the PC itself and on your tailnet.
  One password of 8 characters opens all of them. Limit access in your
  [Tailscale policy](https://tailscale.com/kb/1018/acls) if you share your tailnet.
- **T3 Code** accepts connections from your own network and your tailnet, on port 3773.
  Each device needs a pairing code. On your own network the connection is plain HTTP, so
  somebody on the same network could read it. In an office or a dorm, turn this off with
  `ssh t3os t3 up --no-lan`, and use Tailscale or T3 Connect. Pairing over Tailscale HTTPS
  (`t3 pair --tailscale`) puts the PC's full Tailscale name (such as
  `t3os.your-tailnet.ts.net`) in a public certificate list; people can read the name
  there, but cannot reach the PC.
- Password login over SSH is off. Login at the PC's own keyboard is locked, unless
  you set a password.

### The firewall

Many tools start a web server that listens on all addresses, such as Next.js, Bun or a
container with `docker run -p`. The firewall refuses new connections to them from the
internet, over IPv4 and IPv6. It trusts private addresses. In an office or a dorm, that
includes other people.

The rules are in `/etc/t3os/firewall.nft` on the PC.

- **To open a port to the internet,** add it to `public_tcp`, for example
  `{ 22, 8080 }`. UDP ports go in `public_udp`. Then run
  `sudo systemctl reload t3os-firewall`. At home, your router must let the port in too.
- **To turn the firewall off,** run `sudo systemctl disable --now t3os-firewall`.
- **To turn it on,** run `sudo systemctl enable --now t3os-firewall`. An update of t3os
  never does this. If the PC already serves the internet, first add each port that it
  needs. `sudo ss -tulpn` lists them. If SSH uses another port than 22, add that one too.
- **If devices on your own network cannot open a port,** they may have public addresses.
  Add your network to `private4` or `private6`.
- **Do not use `ufw`.** It does not cover the ports of Docker. If you turn it on, both
  firewalls must allow a port.

## What the USB stick holds

The stick, the ISO file and the folder `stick/.cache` hold:

- a separate private SSH host key created by t3os so your computer recognizes the PC (not
  your own SSH key; your private keys stay on your computer)
- your Wi-Fi password and your Tailscale key, if you gave them
- a hash of the password for the PC's own keyboard, if you set `T3OS_PASSWORD_HASH`. It is
  not the password, but whoever has it can try to guess the password.

Keep them private. Do not upload the ISO. When you no longer need the stick, write
over it. The same secrets are on the computer that made the stick, in
`~/.config/t3os/secrets` and `~/t3os/stick/.cache`. If you set the hash in `build.env`, it
is there too.

**A reusable Tailscale key on a lost stick opens your tailnet.** Whoever finds it can
add a machine, until the key expires or you revoke it. Use a key that works once. If
you need a reusable key for several PCs, revoke it when they are done. The PC deletes
its own copy after it has joined.

All PCs that you set up from one computer have the same SSH host key. This is how
`stick/find.sh` knows them. It also means that a person with one of the PCs, or
with the stick, can pretend to be another one. For separate keys, use another
`T3OS_HOME` folder for each PC. Export it for every `stick/` script, do not set it only in
`build.env` ([Settings](../stick/README.md#settings)).

## What the PC stores

Logins are plain files in your home folder: Claude Code, Codex, GitHub and T3
Code. **The disk is not encrypted.** Without a password at start, the PC can
restart when nobody is there. The price is that a thief can read the disk.

The PC signs in to your existing GitHub account, with a sign-in of its own that you
approve in the browser. It does not copy the login from your computer. It can read and
write all repositories that you can.

The setup agent copies a proxy or API key if you use one here. For a Claude subscription,
you generate a new token on your computer with `claude setup-token` and send it to the PC;
your own Claude login stays here. Codex signs in on the PC itself, so `~/.codex/auth.json`
is never copied. The plan lists what leaves this computer before you say "go", and
`stick/build.sh` prints what goes on the USB drive.

## What t3os sends

- **One ping after the install.** When first boot is done, the PC tells
  `ingest.t3.codes`, the server that T3 Code uses, that an install finished. We want to
  know roughly how many there are. This is the whole message:

  ```json
  {"schemaVersion":2,"tier":"minimal","installId":null,"events":[{"event":"t3os.install_completed",
  "uuid":"<the time and a random number>","timestamp":"<the time>","properties":{}}]}
  ```

  It has nothing about you or the PC. The server sees the IP address of your network, as
  with any request, and does not store it. The PC tries once, and never sends it again.
  To turn it off, set `T3OS_INSTALL_PING=0` or `DO_NOT_TRACK=1` when you make the stick:
  as an environment variable, or as a line in `build.env`.
- **Reports, only with your yes.** When an agent has a problem with t3os, it can write a
  report with `t3os feedback`. The agent must show you the whole text and wait for your yes. The
  rule is an instruction to the agent, not a lock: agents have `sudo` here. A report
  has the agent's description, which can include log lines, the kind of problem, and the
  part of t3os that it is about. It has the t3os version now and at the install, each with
  its commit and whether it had local changes, and the number of updates. It also has the
  model of the PC, the kernel, the names of failed checks, and a time and a random ID for
  the report. It has no name, address or ID of you or the PC, and the command masks what
  looks like one. It goes to `ingest.t3.codes` too. Copies stay in
  `~/.local/state/t3os/feedback`.
- **The newest release.** Once a day, when an agent session starts, the PC asks GitHub
  which release is the newest. GitHub sees the IP address of your network, as with any
  download. The command also asks when someone runs `t3os info`, `guide` or `update`.
- **The doctor's requests.** When someone runs `t3os doctor`, or `bin/t3os-doctor` from
  another computer, the PC asks GitHub for the newest release. To check its clock, it also
  asks `www.google.com` for the time, or `www.cloudflare.com` if that does not work. These
  servers see the IP address of your network too. A new `t3os feedback` draft also runs the
  doctor, so these requests happen before your yes. They contain nothing from the report.
- **Background checks.** The PC sets its clock with the time servers of Ubuntu and
  Cloudflare. Each hour it updates Claude Code and Codex. Every 2 minutes it pings your
  router. If that fails, it pings `1.1.1.1`, and if that fails too, it tries
  `pkgs.tailscale.com`. First boot also asks `pkgs.tailscale.com` if there is internet, or
  `archive.ubuntu.com` if that does not work. It asks `pkgs.tailscale.com` for the time too,
  or `www.cloudflare.com` if that does not work. The servers see the IP address of your
  network too. Package updates and installers are under
  [What t3os changes in Ubuntu](#what-t3os-changes-in-ubuntu).

T3 Code, Claude Code, Codex and Chrome have their own rules.

## If you lose the PC or the stick

1. Remove the PC in the [Tailscale admin console](https://login.tailscale.com/admin/machines)
   and revoke the key that you put on the stick.
2. Delete its SSH keys in your [GitHub settings](https://github.com/settings/keys).
   The title is the name of the PC with a date, or `GitHub CLI`.
3. Revoke "GitHub CLI" in your [GitHub applications](https://github.com/settings/applications).
   This signs out `gh` on your other computers too.
4. Revoke the Claude and Codex logins in your account settings, and any API key
   that was on the PC.
5. Remove the PC in T3 Code under **Settings → Environments** on each device. If you used
   T3 Connect, the PC is still on your account. Open your account menu, then
   **T3 Connect**, and click **Deregister** next to the PC.
6. If agents on the PC could send work to another computer, open **Settings → Sharing &
   access** on that computer and revoke the PC. It is in the list under its name.
7. Change your Wi-Fi password if the stick had it.
8. If you set `T3OS_PASSWORD_HASH`, change that password everywhere you use it. On a PC that
   you still have, run `ssh -t t3os 'sudo passwd $USER'`.

## What t3os changes in Ubuntu

- It allows unprivileged user namespaces, which Ubuntu blocks. Browsers need them
  for their own sandbox.
- It takes the Linux kernel from the next Ubuntu release. Canonical signs it, so
  Secure Boot can stay on.
- It adds the package sources of Tailscale, GitHub CLI and Google Chrome, and
  installs their updates each day.
- The packages of Ubuntu, GitHub CLI and Tailscale come already installed, in one file of
  the release, `t3os-packages.squashfs`. The Release workflow on GitHub builds it from
  their package sources, and `t3os-packages.txt` in the release lists what is inside.
  `stick/build.sh` accepts the file only if it has the hash in `stick/layer.sha256`. To
  check that it is the file of the release:

  ```sh
  gh release verify-asset "v$(sed -n 's/^version=//p' ~/t3os/VERSION)" \
    ~/t3os/stick/.cache/t3os-packages.squashfs --repo pingdotgg/t3os
  ```

  If you do not want it, set `T3OS_LAYER=none` when you make the stick. The PC then
  downloads the packages itself.
- It turns off sleep, runs the processor at full speed, restarts after a kernel
  crash, prefers IPv4, and removes snap. On a laptop it stops charging at 80%.
- First boot runs the installers of Claude Code, Codex, T3 Code and some dev
  tools from their own websites. t3os does not check what is in them.

t3os collects no usage data. It only [counts installs](#what-t3os-sends). Ubuntu and the
tools on it have their own rules, for example [T3 Code](https://github.com/pingdotgg/t3code/blob/main/docs/user/telemetry.md).

## Report a security problem

See [SECURITY.md](../SECURITY.md).
