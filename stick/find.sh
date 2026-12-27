#!/usr/bin/env bash
# Finds t3os boxes built on this machine: hosts whose SSH host key is the one
# build.sh put on the stick. Asks the Tailscale peers and every address in this
# machine's LAN (at most 1022) for their SSH host key. Prints one line per box: address, then
# how it was found (tailscale <name>, or lan). Exits 1 when it finds none.
#   stick/find.sh            tailnet, then LAN
#   stick/find.sh --lan      LAN only
# Then: ssh -o UserKnownHostsFile=~/.config/t3os/known_hosts <user>@<address>
# (find.sh writes that file: it trusts the build's host key for any address).
set -euo pipefail
keys=${T3OS_HOME:-$HOME/.config/t3os}
pub=$keys/ssh_host_ed25519_key.pub
[[ -s $pub ]] || { echo "find: no $pub; build a stick first" >&2; exit 2; }
want=$(awk '{ print $2 }' "$pub")
echo "* ssh-ed25519 $want" >"$keys/known_hosts"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Address and label of every candidate, one per line.
# The macOS app has the CLI inside it, and does not put it in PATH.
ts=$(command -v tailscale || echo /Applications/Tailscale.app/Contents/MacOS/Tailscale)
if [[ ${1:-} != --lan && -x $ts ]]; then
  "$ts" status --json 2>/dev/null | python3 -c '
import json, sys
for p in (json.load(sys.stdin).get("Peer") or {}).values():
    if p.get("Online") and p.get("TailscaleIPs"):
        print(p["TailscaleIPs"][0], "tailscale", p.get("HostName", "?"))' >>"$tmp/candidates" || true
fi
# Without a route there is no LAN to ask, but the Tailscale peers are still candidates.
if [[ $(uname -s) == Darwin ]]; then
  ifc=$(route -n get default 2>/dev/null | awk '/interface:/ { print $2 }') || true
  me=$(ipconfig getifaddr "${ifc:-en0}" 2>/dev/null || true)
  mask=$(ifconfig "${ifc:-en0}" 2>/dev/null | awk -v me="$me" '$2 == me && $3 == "netmask" { print $4 }') || true
else
  me=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1) }') || true
  mask=$(ip -4 -o addr show 2>/dev/null | awk -v me="$me" '{ split($4, a, "/") } a[1] == me { print a[2] }') || true
fi
if [[ -n ${me:-} ]]; then
  # Some mesh routers, such as eero, give out addresses from a /22, so the PC can be outside
  # this machine's /24. A larger network takes too long: then ask only the /22 around this machine.
  python3 - "$me" "${mask%%$'\n'*}" >>"$tmp/candidates" <<'EOF'
import ipaddress, sys
me, mask = sys.argv[1:]
bits = bin(int(mask, 16)).count("1") if mask.startswith("0x") else int(mask or 24)  # macOS: 0xfffffc00
for host in ipaddress.ip_network(f"{me}/{min(max(bits, 22), 24)}", strict=False).hosts():
    if str(host) != me:
        print(host, "lan")
EOF
fi
[[ -s $tmp/candidates ]] || { echo "find: this machine has no network" >&2; exit 1; }

# Ask every candidate for its ed25519 host key and keep the matches. The addresses go
# through a pipe, because Ubuntu 26.04 does not let ssh-keyscan open files (AppArmor).
awk '{ print $1 }' "$tmp/candidates" | sort -u |
  ssh-keyscan -T 3 -t ed25519 -f - 2>/dev/null | awk -v k="$want" '$3 == k { print $1 }' |
  sort -u >"$tmp/found" || true # it fails when no host answers
[[ -s $tmp/found ]] || { echo "find: no t3os box yet. The box's screen shows its address; try ssh <user>@<address>" >&2; exit 1; }
grep -F -w -f "$tmp/found" "$tmp/candidates" | sort -u -k1,1
