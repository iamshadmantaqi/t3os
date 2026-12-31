#!/usr/bin/env bash
# The full online install test. Run it before you flash a stick.
#
#   tests/vm-install.sh
#
# Builds an ISO from this checkout with umask 077 and throwaway keys, then
# installs it in a VM from a virtual USB drive. The VM starts with a wrong
# hardware clock, and NTP and NTS are blocked, so chrony cannot fix it first.
# The test waits for first boot to finish and reboot, then checks file modes,
# clocks, services and bin/t3os-doctor, and turns the VM off with its power button.
#
# The ISO needs a commit, so run this in a clone or in an unpacked tarball. For a
# test machine without the clone: `git archive --prefix=t3os/ HEAD`. For the files
# of a release: unpack its t3os.tar.gz and copy tests/ into it.
#
# The ISO never gets Wi-Fi, Tailscale or account credentials: build.sh runs
# with a clean environment.
#   RTC_OFFSET       hardware clock error (default "+400 days", so TLS
#                    certificates look expired. Try "+7 hours" too)
#   VM_MEMORY        default 10G. 6G is enough, for a host with less RAM
#   T3CODE_CHANNEL   default stable, what people get
#   T3OS_LAYER       the package layer to test (stick/layer.sh), or none. By default a
#                    release tests its own, and a clone has none
# Needs KVM, passwordless sudo, qemu-system-x86, qemu-utils, ovmf, xorriso,
# 12 GB of free RAM and about 30 GB of disk. Use a disposable host: the time
# block is a firewall rule for this user, removed at exit.
# Logs stay in stick/.cache/vm/.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
work=$root/stick/.cache/vm
port=2222
t3_port=2223
fail() { echo "vm-install: FAIL: $*" >&2; exit 1; }
[[ -w /dev/kvm ]] || fail "no access to /dev/kvm"

rm -rf "$work"
mkdir -p "$work"
ssh-keygen -q -t ed25519 -N "" -f "$work/id"
env -i HOME="$work" PATH="$PATH" T3OS_HOME="$work/keys" SSH_KEYS_FILE="$work/id.pub" \
  T3OS_USER=tester T3OS_HOSTNAME=t3os-vm T3CODE_CHANNEL="${T3CODE_CHANNEL:-stable}" \
  T3OS_INSTALL_PING=0 T3OS_TIMEZONE=America/Los_Angeles OUT_ISO="$work/t3os.iso" \
  T3OS_LAYER="${T3OS_LAYER:-}" EXTRA_CMDLINE="console=tty0 console=ttyS0" "$root/stick/build.sh"

echo "t3os-vm $(cut -d' ' -f1,2 "$work/keys/ssh_host_ed25519_key.pub")" >"$work/known_hosts"
cat >"$work/ssh_config" <<EOF
Host t3os-vm
  HostName 127.0.0.1
  Port $port
  User tester
  HostKeyAlias t3os-vm
  IdentityFile "$work/id"
  UserKnownHostsFile "$work/known_hosts"
  BatchMode yes
  ConnectTimeout 10
  ServerAliveInterval 10
  LogLevel ERROR
EOF
# The doctor calls plain ssh, so give it one that knows the VM.
mkdir "$work/bin"
printf '#!/bin/sh\nexec %s -F "%s" "$@"\n' "$(command -v ssh)" "$work/ssh_config" >"$work/bin/ssh"
chmod +x "$work/bin/ssh"
export PATH="$work/bin:$PATH"
box() { ssh t3os-vm "$@"; }

block_time() { # -I to block, -D to unblock
  local fw
  for fw in iptables ip6tables; do
    sudo -n "$fw" -w "$1" OUTPUT -m owner --uid-owner "$(id -u)" -p udp --dport 123 -j REJECT
    sudo -n "$fw" -w "$1" OUTPUT -m owner --uid-owner "$(id -u)" -p tcp --dport 4460 -j REJECT
  done
}
vm=
trap '[[ -z $vm ]] || kill $vm 2>/dev/null || true; block_time -D 2>/dev/null || true' EXIT
block_time -I

qemu-img create -q -f qcow2 "$work/disk.qcow2" 256G
cp /usr/share/OVMF/OVMF_VARS_4M.fd "$work/vars.fd"
qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 6 -m "${VM_MEMORY:-10G}" -display none \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file="$work/vars.fd" \
  -drive if=none,id=disk,format=qcow2,discard=unmap,file="$work/disk.qcow2" \
  -device nvme,drive=disk,serial=t3ostest,bootindex=1 \
  -drive if=none,id=usb,format=raw,readonly=on,file="$work/t3os.iso" \
  -device qemu-xhci -device usb-storage,drive=usb,removable=on,bootindex=2 \
  -netdev user,id=lan,hostfwd=tcp:127.0.0.1:$port-:22,hostfwd=tcp:127.0.0.1:$t3_port-:3773 -device virtio-net-pci,netdev=lan \
  -rtc base="$(date -u -d "${RTC_OFFSET:-+400 days}" +%Y-%m-%dT%H:%M:%S)" \
  -serial file:"$work/serial.log" -monitor unix:"$work/monitor",server=on,wait=off &
vm=$!

# First boot reboots at the end. Its unit is then skipped (ConditionResult=no).
deadline=$((SECONDS + 5400))
last=
until [[ $(box 'systemctl show -p ConditionResult --value t3os-firstboot; test -e /var/lib/t3os/done && echo done' 2>/dev/null) == $'no\ndone' ]]; do
  kill -0 $vm 2>/dev/null || fail "the VM stopped"
  now=$(box "sed -n 's/^  t3os: //p' /etc/issue.d/t3os.issue" 2>/dev/null || true)
  [[ -z $now || $now == "$last" ]] || echo "$((SECONDS / 60)) min: $now"
  last=${now:-$last}
  ((SECONDS < deadline)) || fail "not ready after 90 minutes. Last status: $last"
  sleep 15
done
echo "== clocks"
# Time servers are still blocked, so only first boot can have set these clocks.
for source in 'date +%s' 'cat /sys/class/rtc/rtc0/since_epoch'; do
  error=$(($(box "$source") - $(date +%s)))
  echo "$source: $error s"
  ((error >= -5 && error <= 5)) || fail "the clock is $error s wrong"
done
# Now chrony may work. If not, this boot waits 3 minutes for it.
block_time -D
box 'sudo systemctl restart chrony'
# SSH can answer before the user services are up, so wait for them too.
box 'timeout 300 systemctl is-system-running --wait || systemctl --failed --no-legend
  timeout 300 systemctl --user is-system-running --wait || systemctl --user --failed --no-legend' || true
box 'journalctl -b all -o short-iso --no-pager; journalctl --user -b all --no-pager' >"$work/journal.log" || true

echo "== status"
box cat /etc/issue.d/t3os.issue | tee "$work/issue"
grep -q 't3os: ready: ' "$work/issue" || fail "first boot did not end with ready"

echo "== version"
box cat /var/lib/t3os/history.jsonl | tee "$work/history.jsonl"
commit=$(sed -n 's/^commit=//p' "$root/VERSION")
[[ $commit =~ ^[0-9a-f]{40}$ ]] || commit=$(git -C "$root" rev-parse HEAD)
# One line, with this commit and build. The VM started with a wrong clock, so the
# time is right only if first boot corrected it.
python3 - "$work/history.jsonl" "$commit" "$(box cat /etc/t3os/build-id)" <<'PY' || fail "the first line of the history is wrong"
import json, sys
from datetime import datetime, timezone
(text,), commit, build = open(sys.argv[1]).read().splitlines(), *sys.argv[2:]
line = json.loads(text)
age = (datetime.now(timezone.utc) - datetime.fromisoformat(line["time"].replace("Z", "+00:00"))).total_seconds()
print(f"written {age / 60:.0f} minutes ago")
assert (line["kind"], line["commit"], line["build"]) == ("install", commit, build)
assert 0 < age < 5400
PY
box 'stat -c "%a %U %n" /var/lib/t3os/history.jsonl; ! sudo sh -c ": >/var/lib/t3os/history.jsonl" 2>/dev/null' || fail "the history can be overwritten"
release=$("$root/stick/root/usr/local/lib/t3os/release" "$work/history.jsonl")
grep -qxF "t3os $release" "$work/issue" || fail "the console does not show $release"
echo exit | ssh -tt t3os-vm >"$work/login" 2>&1 || true
grep -F "t3os $release" "$work/login" || fail "the SSH login does not show $release"
grep -F "($(sed 's/ (/, /; s/)$//' <<<"$release"))" "$root/stick/.cache/stage/grub.cfg" || fail "the boot menu does not show $release"

echo "== file modes"
# Every file from root/ must be readable by the login user.
(cd "$root/stick/root" && find . -mindepth 1 | sed 's|^\.||') >"$work/files"
printf '%s\n' /usr/local/share/t3os/install-linux-user.sh /usr/local/share/t3os/guide/README.md /usr/local/bin/t3os-doctor >>"$work/files"
bad=$(box 'while read -r f; do [ -r "$f" ] && { [ ! -d "$f" ] || [ -x "$f" ]; } || echo "$f"; done' <"$work/files")
[[ -z $bad ]] || fail "not readable by the login user: $bad"
box 'stat -c "%a %n" /etc/systemd/user/t3os-update-agents.timer /usr/local/bin/t3os-update-agents'

echo "== kernel"
# The box runs the kernel that apt tracks, so kernel updates reach it.
box 'uname -r; dpkg-query -W -f "\${Depends}" linux-image-generic-hwe-26.04-edge | grep -q "linux-image-$(uname -r)"' ||
  fail "the running kernel is not the one apt updates"
# README.md tells people to use Linux 7.0 when 7.3 does not work on their PC.
box 'v=$(ls /boot/vmlinuz-7.0.* | sort -V | tail -n 1 | sed "s|.*/vmlinuz-||") && echo "$v" && test -s "/boot/initrd.img-$v" &&
  sudo grep -q "menuentry .Ubuntu, with Linux $v. " /boot/grub/grub.cfg' || fail "there is no Linux 7.0 to go back to"

echo "== packages"
# With a package layer, first boot has little to download here.
box 'grep -hE "^(Need to get|[0-9]+ upgraded)" /var/lib/t3os/{tailscale_join,packages,tools,desktop}.log'
box 'test -z "$(dpkg --audit)" && sudo apt-get check -qq && test ! -e /usr/sbin/policy-rc.d &&
  ! dpkg-query -W -f "\${Package} \${db:Status-Status}\n" snapd kdump-tools 2>/dev/null | grep " installed"' || fail "the packages are not right"

echo "== time service"
box "journalctl -b all -u t3os-firstboot -o cat | grep 't3os: clock was'" || fail "first boot did not correct the clock"
# With no time server, first boot must not wait for chrony. The boots after it do.
box '! journalctl -b -1 -u chrony-wait -o cat | grep Starting && journalctl -b -u chrony-wait -o cat | grep Starting' ||
  fail "chrony-wait ran in first boot, or not after it"
box 'chronyc waitsync 30 >/dev/null; chronyc -N sources
  chronyc -c -N sources | awk -F, "\$3 == \"time.cloudflare.com\" && \$6 > 0 { ok = 1 } END { exit !ok }"' ||
  fail "chrony got no time from Cloudflare"

echo "== services"
box 'systemctl --user is-active t3os-update-agents.timer t3code.service' || fail "a user service is not active"
# From outside the box, through its firewall, as another device on the network.
curl -fsS -m 10 --retry 5 --retry-all-errors "http://127.0.0.1:$t3_port/api/auth/session" | grep -o '"authenticated":false' ||
  fail "T3 Code does not accept other devices, or lets them in without a pairing code"

echo "== storage"
box 'findmnt -R -o TARGET,SOURCE,FSTYPE /home; df -h / /home ~/.t3/userdata'
# Repos, caches and worktrees share files. T3 Code's database has its own
# volume, and its update backups are reflinks on that volume.
box 'set -e
  mkdir -p ~/Code ~/.cache ~/.t3/worktrees
  echo x >~/.cache/probe
  for d in ~/Code ~/.t3/worktrees; do ln ~/.cache/probe $d/probe; done
  cp --reflink=always ~/.cache/probe ~/Code/probe2
  test "$(stat -c %d ~/.t3/userdata)" != "$(stat -c %d ~)"
  cp --reflink=always ~/.t3/userdata/settings.json ~/.t3/runtime/probe
  rm ~/.cache/probe ~/Code/probe ~/Code/probe2 ~/.t3/worktrees/probe ~/.t3/runtime/probe' || fail "wrong storage layout"

echo "== groups"
# Agents get the groups of the user manager that runs T3 Code.
box 'gid=$(getent group kvm | cut -d: -f3)
  grep "^Groups:" /proc/$(systemctl --user show -p MainPID --value t3code.service)/status | grep -w "$gid"' ||
  fail "T3 Code is not in the kvm group"

echo "== stray import"
# A Python script that lost its quotes over SSH runs ImageMagick's import. With
# a display it takes the whole screen and waits for a click.
box 'test -z "${DISPLAY:-}"; timeout 10 import sqlite3, os 2>/dev/null; test $? -ne 124
  DISPLAY=:99 timeout 5 xdpyinfo >/dev/null' || fail "a stray import can block the shared screen"

echo "== doctor"
# These fail on a healthy box in this test: ext4 has no rollback, there is no
# Tailscale key, and stick/desktop.sh has not run. Any other FAIL is a real one.
"$root/bin/t3os-doctor" --json t3os-vm >"$work/doctor.json" || true
python3 - "$work/doctor.json" <<'PY' || fail "the doctor found a problem"
import json, sys
expected = {"sandbox.snapshots", "boot.tailscale", "screen.desktop-mcp"}
required = {"boot.kernel", "sandbox.firewall", "screen.display", "screen.browser", "limits.disk", "limits.reflink"}
[host] = json.load(open(sys.argv[1]))
print(host.get("error", f"{len(host['checks'])} checks"))
bad = "error" in host
for name, check in host["checks"].items():
    if check["status"] in ("WARN", "FAIL"):
        known = name in expected
        bad |= name in required or check["status"] == "FAIL" and not known
        print(check["status"], name, check["detail"], "(expected)" if known else "")
sys.exit(bad)
PY
# Agents run the doctor on the PC itself, so it must find the same there.
box 't3os doctor --json' >"$work/doctor-local.json" || true
python3 - "$work/doctor.json" "$work/doctor-local.json" <<'PY' || fail "the doctor says something else on the PC itself"
import json, sys
ssh, local = ({name: check["status"] for name, check in json.load(open(path))[0]["checks"].items()} for path in sys.argv[1:])
different = [f"{name}: {ssh.get(name)} over SSH, {local.get(name)} on the PC" for name in ssh if ssh[name] != local.get(name)]
print("\n".join(different) or f"the same {len(local)} checks on the PC itself")
sys.exit(bool(different))
PY

echo "== t3os command"
box 't3os info && t3os update --notice && test -s ~/.cache/t3os/notice.json' || fail "t3os info or the notice does not work"
# Port 9 has no server, so this is a PC without GitHub.
box 'T3OS_RELEASES_URL=http://127.0.0.1:9 t3os guide catches' | grep MT7925 >/dev/null || fail "no guide without a network"
box 't3os feedback bug --area other --expected "a draft" --actual "on $(hostname) in $HOME/x" | tee /dev/stderr | grep -q "Nothing was sent" &&
  ! grep -rqE "t3os-vm|/home/tester" ~/.local/state/t3os/feedback' || fail "t3os feedback does not make a masked draft"

echo "== power button"
# The last check, because it turns the VM off. This is how Proxmox and Incus stop a VM.
python3 - "$work/monitor" <<'PY' || fail "cannot press the power button"
import socket, sys
monitor = socket.socket(socket.AF_UNIX)
monitor.settimeout(30)
monitor.connect(sys.argv[1])
# Wait for the prompt after the command too. QEMU 8.2 can lose a command when the client leaves early.
for command in (b"", b"system_powerdown\n"):
    monitor.sendall(command)
    text = b""
    while not text.endswith(b"(qemu) "):
        data = monitor.recv(4096)
        assert data, "QEMU closed the monitor"
        text += data
PY
deadline=$((SECONDS + 180)) # as long as Proxmox waits
while kill -0 $vm 2>/dev/null; do
  ((SECONDS < deadline)) || fail "the power button does not turn the VM off"
  sleep 1
done
wait $vm || fail "the VM did not turn off cleanly"
vm=
echo "vm-install: PASS"
