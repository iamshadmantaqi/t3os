#!/usr/bin/env bash
# Builds the t3os installer ISO from the Ubuntu 26.04 server ISO.
#
#   T3OS_CONFIG=~/.config/t3os/build.env stick/build.sh     build the ISO
#   stick/build.sh fetch                                    only download what it needs: the
#                                                           Ubuntu ISO and the package layer
#
# The settings are environment variables. T3OS_CONFIG names a file of them
# (KEY=value lines, quotes and comments allowed). No shell expansion.
# Environment variables already set win over the file.
#   GITHUB_USER or SSH_KEYS_FILE  who may SSH in: the keys on github.com/<user>,
#                                 or an authorized_keys file. One is required.
#   T3OS_USER                     login name on the box (default: this user)
#   T3OS_NAME                     full name (default: T3OS_USER)
#   T3OS_HOSTNAME                 one fixed name, or
#   T3OS_HOSTNAME_PREFIX          <prefix>-<last 4 of the MAC> (default: t3os)
#   T3OS_TIMEZONE                 default: this machine's
#   T3OS_PASSWORD_HASH            console password, as crypt(3) SHA-512. With
#                                 none, the console login is locked; SSH and
#                                 passwordless sudo still work.
#   T3CODE_CHANNEL                stable (default), nightly, or preview
#   T3OS_INSTALL_PING             0: the box does not count itself after the install
#                                 (docs/security.md). DO_NOT_TRACK=1 does the same.
#   WIFI_SSID, WIFI_PASS_FILE     Wi-Fi. WIFI_PASS also works, but keep
#                                 secrets out of command lines.
#   TS_AUTHKEY_FILE, TS_TAGS      Tailscale: an auth key (tskey-auth-...) or an
#                                 OAuth client secret (tskey-client-..., needs
#                                 TS_TAGS, default tag:box). TS_AUTHKEY works too.
#   T3OS_HOME                     where the box SSH host key lives (default
#                                 ~/.config/t3os). Every box from this machine
#                                 gets that one key, so `find.sh` can tell a
#                                 t3os box from other hosts and a reinstall
#                                 never changes it. Export it: the other scripts
#                                 use it too, and do not read T3OS_CONFIG.
#   T3OS_LAYER                    The package layer (layer.sh): the packages of t3os,
#                                 already installed, so first boot downloads much less. A
#                                 release downloads its own. A file name uses that file instead,
#                                 and `none` builds without one.
#
# Output: stick/.cache/t3os-<version>-<commit>.iso. It holds the Wi-Fi password,
# the Tailscale key, the console password hash, and the SSH host key, so keep the stick
# private. .cache/ stays out of git.
# EXTRA_CMDLINE adds kernel flags, for example console=ttyS0 for a VM test.
# Needs xorriso, curl, ssh-keygen, and python3. Works on macOS and Linux.
set -euo pipefail
# The installer reads UTF-8, so Python does too, whatever the settings of this computer say.
export PYTHONUTF8=1
unset PYTHONIOENCODING
here=$(cd "$(dirname "$0")" && pwd)
cache=$here/.cache
iso_name=ubuntu-26.04-live-server-amd64.iso
iso_sha256=dec49008a71f6098d0bcfc822021f4d042d5f2db279e4d75bdd981304f1ca5d9
base=${BASE_ISO:-$cache/$iso_name}
stage=$cache/stage
fail() { echo "build: $*" >&2; exit 1; }

# Which t3os this is. Git puts the commit into VERSION when it makes a tarball.
# In a clone, ask Git. A box without a commit could never say where it came from,
# so stop when there is none.
root=$(cd "$here/.." && pwd)
field_of() { sed -n "s/^$1=//p" "$root/VERSION" 2>/dev/null || true; }
version=$(field_of version) release_stage=$(field_of stage) commit=$(field_of commit)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $release_stage =~ ^[a-z]*$ ]] || fail "no version in $root/VERSION"
if [[ $commit =~ ^[0-9a-f]{40}$ ]]; then
  # All files of a tarball have the same date, so an edited file is newer.
  changes=$(find "$here" "$root"/{bin,docs,README.md,UPDATING.md} -name .cache -prune -o -type f ! -name .DS_Store -newer "$root/VERSION" -print)
  # A release before 0.0.9 has no build-files.
  while IFS= read -r -d '' file; do
    [[ -e $root/$file || -L $root/$file ]] || changes+=${changes:+$'\n'}"$root/$file (missing)"
  done < <(cat "$root/build-files" 2>/dev/null)
elif prefix=$(git -C "$root" rev-parse --show-prefix 2>/dev/null) && [[ -z $prefix ]]; then
  commit=$(git -C "$root" rev-parse HEAD)
  changes=$(git -C "$root" status --porcelain -- stick bin docs README.md UPDATING.md VERSION)
else
  fail "cannot tell which commit $root is. Use a release (https://github.com/pingdotgg/t3os/releases) or a Git clone"
fi
modified=$([[ -z $changes ]] && echo false || echo true)
name=t3os-$version${release_stage:+-$release_stage}-${commit:0:7}
[[ $modified == false ]] || name+=-modified
out=${OUT_ISO:-$cache/$name.iso}

# check_sha 256|512 reads "<hash>  <file>". The coreutils tools are about 4 times faster than
# shasum, and Fedora has no shasum. The sha256sum of macOS does not know --quiet.
check_sha() {
  if [[ $("sha$1sum" --version 2>/dev/null) == *coreutils* ]]; then "sha$1sum" -c --quiet; else shasum -a "$1" -c --quiet; fi
}

# download <url> <file> <sha256>: goes on where it stopped, also after a dropped or stuck
# connection. curl's own --retry does not do that. A wrong file stops the build. Fails
# after 10 tries, or at once when the file is not there.
download() {
  local url=$1 file=$2 hash=$3 try code status
  local part=$file.${hash:0:8}.part # never continue the file of another version
  for try in 1 2 3 4 5 6 7 8 9 10; do
    [[ $try == 1 ]] || { echo "build: the download stopped, try $try of 10" >&2; sleep 5; }
    status=0
    code=$(curl -fL -C - --connect-timeout 30 --speed-limit 1000 --speed-time 60 -w '%{http_code}' -o "$part" "$url") || status=$?
    # 416: the server has nothing after the end of our file, so it is complete.
    if [[ $status == 0 || $code == 416 ]]; then
      echo "$hash  $part" | check_sha 256 || { rm -f "$part"; fail "$(basename "$file") has the wrong checksum; run again"; }
      mv "$part" "$file" || return 1
      rm -f "$file".*part
      return 0
    fi
    [[ $status != 33 ]] || rm -f "$part" # this server can only send it from the start
    [[ $code != 404 && $status != 23 ]] || return 1 # not there, or the disk is full
  done
  return 1
}

# The Ubuntu ISO, resumable, checked against the hash above, from Ubuntu's signed
# SHA256SUMS. Ubuntu moves each point release to old-releases after the next ones.
fetch_iso() {
  [[ -n ${BASE_ISO:-} ]] && return
  # Name every missing tool now, not after a 3 GB download.
  local tool missing=
  for tool in curl python3 ssh-keygen xorriso; do
    command -v "$tool" >/dev/null || missing+=" $tool"
  done
  [[ -z $missing ]] || fail "install these first:$missing
  macOS: brew install xorriso        Debian, Ubuntu, WSL: sudo apt install curl xorriso
  Fedora: sudo dnf install xorriso   Arch: sudo pacman -S libisoburn"
  mkdir -p "$cache"
  if [[ -s $base ]] && echo "$iso_sha256  $base" | check_sha 256 2>/dev/null; then return; fi
  local url=https://releases.ubuntu.com/26.04
  curl -fsSI -o /dev/null "$url/$iso_name" 2>/dev/null || url=https://old-releases.ubuntu.com/releases/26.04
  echo "build: downloading $iso_name (about 3 GB)"
  download "$url/$iso_name" "$base" "$iso_sha256" || fail "could not download $iso_name; run again to continue"
}

# Sets $layer to the package layer, or to nothing. Only a release has layer.sha256. A layer fits
# one Ubuntu ISO, so it is not for another BASE_ISO. The layer only saves time, so the build
# goes on when the download fails. A wrong file stops it.
layer=
resolve() { python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1"; }
fetch_layer() {
  local hash file=$cache/t3os-packages.squashfs
  if [[ -n ${T3OS_LAYER:-} ]]; then
    [[ $T3OS_LAYER != none ]] || return 0
    [[ -f $T3OS_LAYER && -s $T3OS_LAYER ]] || fail "T3OS_LAYER: there is no file $T3OS_LAYER"
    layer=$(resolve "$T3OS_LAYER")
    return
  fi
  [[ -s $here/layer.sha256 && -z ${BASE_ISO:-} ]] || return 0
  read -r hash _ <"$here/layer.sha256" || true # it fails on a file without a final newline
  [[ $hash =~ ^[0-9a-f]{64}$ ]] || fail "no SHA-256 in $here/layer.sha256"
  if [[ ! -s $file ]] || ! echo "$hash  $file" | check_sha 256 >/dev/null 2>&1; then
    echo "build: downloading the package layer (about 1.2 GB)"
    download "https://github.com/pingdotgg/t3os/releases/download/v$version/t3os-packages.squashfs" "$file" "$hash" || {
      echo "build: WARNING: could not download the package layer. The installer works without it, but the PC then downloads all packages at its first start. Run this again to try again" >&2
      return 0
    }
  fi
  layer=$(resolve "$file")
}
if [[ -n ${T3OS_CONFIG:-} ]]; then
  # Parse quotes without running shell commands or expanding $ in SSIDs and hashes.
  config=$(python3 - "$T3OS_CONFIG" <<'PY'
import os, shlex, sys
allowed = {
    "GITHUB_USER", "SSH_KEYS_FILE", "T3OS_USER", "T3OS_NAME", "T3OS_HOSTNAME",
    "T3OS_HOSTNAME_PREFIX", "T3OS_TIMEZONE", "T3OS_PASSWORD_HASH", "T3CODE_CHANNEL",
    "WIFI_SSID", "WIFI_PASS_FILE", "WIFI_PASS", "TS_AUTHKEY_FILE", "TS_AUTHKEY",
    "TS_TAGS", "T3OS_HOME", "EXTRA_CMDLINE", "T3OS_INSTALL_PING", "DO_NOT_TRACK", "T3OS_LAYER",
}
# Two ways to give the same setting: one in the environment also wins over the other in the file.
pairs = [("SSH_KEYS_FILE", "GITHUB_USER"), ("T3OS_HOSTNAME", "T3OS_HOSTNAME_PREFIX"),
         ("WIFI_PASS_FILE", "WIFI_PASS"), ("TS_AUTHKEY_FILE", "TS_AUTHKEY")]
other = {a: b for pair in pairs for a, b in (pair, pair[::-1])}
with open(sys.argv[1]) as f:
    for line_no, line in enumerate(f, 1):
        try:
            parts = shlex.split(line, comments=True)
        except ValueError:
            sys.exit(f"build: invalid quoting on config line {line_no}")
        if not parts:
            continue
        key, sep, value = parts[0].partition("=")
        if len(parts) != 1 or not sep or key not in allowed or "\0" in value or "\n" in value:
            sys.exit(f"build: expected a supported KEY=value on config line {line_no}")
        if key in os.environ or os.environ.get(other.get(key, "")):
            continue
        if value and (key.endswith("_FILE") or key == "T3OS_HOME" or key == "T3OS_LAYER" and value != "none"):
            if value.startswith(("~/", "$HOME/", "${HOME}/")):
                value = os.environ["HOME"] + "/" + value.split("/", 1)[1]
            if not os.path.isabs(value):
                sys.exit(f"build: use an absolute path for {key} on config line {line_no}")
        print(f"{key}={value}")
PY
  )
  while IFS= read -r setting; do
    [[ -z $setting ]] || declare "$setting"
  done <<<"$config"
fi
# After the settings, because T3OS_LAYER can be one of them.
if [[ ${1:-} == fetch ]]; then
  fetch_iso
  fetch_layer
  echo "build: $base is ready"
  [[ -z $layer ]] || echo "build: $layer is ready"
  exit 0
fi

# Old settings sometimes escaped dollar signs for Bash. Never install a
# broken console login silently.
hash_pattern='^\$6\$(rounds=[0-9]+\$)?[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}$'
# The checks with a-z run in the C locale, because a-z has no i in Turkish.
(LC_ALL=C; [[ -z ${T3OS_PASSWORD_HASH:-} || $T3OS_PASSWORD_HASH =~ $hash_pattern ]]) ||
  fail 'use a SHA-512 crypt hash for T3OS_PASSWORD_HASH with literal $ signs'
user=${T3OS_USER:-$(id -un)}
(LC_ALL=C; [[ $user =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]) || fail "T3OS_USER '$user' is not a valid Linux user name: use a-z, 0-9, _ and -"
# The installer stops on these names (its reserved-usernames file).
case $user in root | admin | backup | games | news | mail | man | list | staff | users | operator | sync | sys | bin | daemon | \
  audio | video | voice | input | proxy | ftp | ssh | sudo | adm | kvm | maas | render | scanner | fuse | bind | nobody)
  fail "Ubuntu reserves the user name '$user'; set T3OS_USER to another name" ;;
esac
# useradd refuses these, and the installer runs useradd after it has erased the disk.
# In the C locale, because useradd accepts U+0080 to U+009F.
if (LC_ALL=C; [[ ${T3OS_NAME:-} == *[:[:cntrl:]]* ]]); then
  fail "T3OS_NAME '$T3OS_NAME' cannot have a colon or a control character, such as a tab or line break"
fi
prefix=${T3OS_HOSTNAME_PREFIX:-t3os}
for n in "$prefix" "${T3OS_HOSTNAME:-ok}"; do
  (LC_ALL=C; [[ $n =~ ^[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?$ ]]) || fail "'$n' is not a valid host name: use a-z, 0-9 and -"
done
channel=${T3CODE_CHANNEL:-stable}
[[ $channel =~ ^(stable|nightly|preview)$ ]] || fail "T3CODE_CHANNEL must be stable, nightly, or preview"
# Either variable turns the ping off. An unclear value does too.
ping=1
[[ ${T3OS_INSTALL_PING:-1} == 1 ]] || ping=0
[[ ${DO_NOT_TRACK:-0} =~ ^(0|false)$ ]] || ping=0
zone=${T3OS_TIMEZONE:-$(readlink /etc/localtime 2>/dev/null | sed -n 's|.*zoneinfo/||p' || true)}
zone=${zone:-UTC}
(LC_ALL=C; [[ $zone =~ ^[A-Za-z0-9_+/-]+$ ]]) || fail "T3OS_TIMEZONE '$zone' is not a time zone name"
# Ubuntu's installer stops at a zone that it does not know. That includes old names, and a Mac
# still uses some, such as Asia/Calcutta. So use today's name for the zone.
tz=/usr/share/zoneinfo
if [[ -r $tz/zone.tab && -r $tz/tzdata.zi ]]; then
  known=$(awk -v z="$zone" 'FILENAME ~ /zone.tab$/ { if ($3 == z) { print z; exit } next }
    $1 == "Z" && $2 == z { print z; exit }
    $1 == "L" && $3 == z { print $2; exit }' $tz/zone.tab $tz/tzdata.zi)
  [[ -n $known ]] || fail "there is no time zone '$zone'. Set T3OS_TIMEZONE to a name such as America/New_York"
  zone=$known
fi
[[ -z ${WIFI_PASS_FILE:-} ]] || WIFI_PASS=$(cat "$WIFI_PASS_FILE")
# The rule of netplan. With any other password, it refuses all network settings on the PC,
# also those for Ethernet.
if [[ -n ${WIFI_SSID:-} && -n ${WIFI_PASS:-} && ! $WIFI_PASS =~ ^[0-9A-Fa-f]{64}$ ]]; then
  bytes=$(printf %s "$WIFI_PASS" | wc -c)
  ((bytes >= 8 && bytes <= 63)) || fail "the Wi-Fi password must have 8 to 63 characters"
fi
[[ -z ${TS_AUTHKEY_FILE:-} ]] || TS_AUTHKEY=$(tr -d '[:space:]' <"$TS_AUTHKEY_FILE")

fetch_iso
fetch_layer
# The staging area contains the same credentials as the finished stick.
mkdir -p "$cache"
chmod 700 "$cache"
rm -rf "$stage"
mkdir -p "$stage/t3os/root/usr/local/share/t3os"
cp -R "$here/root/." "$stage/t3os/root/"
find "$stage/t3os/root" -name .DS_Store -exec rm -f {} +
cp "$here/early.sh" "$here/late.sh" "$here/screen.sh" "$stage/t3os/"
# First boot runs this for the dev tools.
cp "$here/install-linux-user.sh" "$stage/t3os/root/usr/local/share/t3os/"
# For the `t3os` command: the doctor, and the guide for a PC that is offline.
guide=$stage/t3os/root/usr/local/share/t3os/guide
cp "$root/bin/t3os-doctor" "$stage/t3os/root/usr/local/bin/"
while read -r _ file _; do
  file=${file%%#*}
  mkdir -p "$guide/$(dirname "$file")"
  cp "$root/$file" "$guide/$file"
done < <(echo "- docs/guide.txt" && grep -v '^#' "$root/docs/guide.txt")
# With VERSION, `t3os guide` knows that this copy is the release and needs no download.
[[ $modified == true ]] || printf 'version=%s\nstage=%s\ncommit=%s\n' "$version" "$release_stage" "$commit" >"$guide/VERSION"
# These are public system files. cp obeys the umask, and a private mode here
# hides user units and tools from the login user on the installed box.
chmod -R u=rwX,go=rX "$stage/t3os/root"

# The setup machine checks this ID over SSH before it sends credentials.
build_id=$(date -u +%Y%m%d-%H%M%S)
echo "$build_id" >"$stage/t3os/build-id"
# The first line of the box's history, see README.md. First boot corrects the time.
printf '{"time":"%s","kind":"install","version":"%s","stage":"%s","commit":"%s","modified":%s,"build":"%s","by":"installer"}\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$version" "$release_stage" "$commit" "$modified" "$build_id" >"$stage/t3os/history.jsonl"
release=$(python3 "$here/root/usr/local/lib/t3os/release" "$stage/t3os/history.jsonl")
echo "build: t3os $release"
[[ -z $changes ]] || sed 's/^/build: changed: /' <<<"$changes"

# Who may log in over SSH.
if [[ -n ${SSH_KEYS_FILE:-} ]]; then
  grep -E '^(ssh-|ecdsa-|sk-)' "$SSH_KEYS_FILE" >"$stage/t3os/authorized_keys" || true
  skipped=$(grep -cvE '^(ssh-|ecdsa-|sk-|[[:space:]]*(#|$))' "$SSH_KEYS_FILE" || true)
  [[ ${skipped:-0} == 0 ]] || echo "build: WARNING: skipped $skipped lines of $SSH_KEYS_FILE. Each line must start with the type of the key, without options such as from=" >&2
elif [[ -n ${GITHUB_USER:-} ]]; then
  curl -fsS "https://github.com/$GITHUB_USER.keys" | awk 'NF { print $1, $2 }' >"$stage/t3os/authorized_keys" || true
else
  fail "set GITHUB_USER or SSH_KEYS_FILE, or no one can log in"
fi
grep -q . "$stage/t3os/authorized_keys" ||
  fail "no SSH public keys in ${SSH_KEYS_FILE:-github.com/$GITHUB_USER.keys}. To make a key: ssh-keygen -t ed25519"

# The SSH host key every box from this machine uses (see T3OS_HOME above).
keys=${T3OS_HOME:-$HOME/.config/t3os}
if [[ ! -s $keys/ssh_host_ed25519_key ]]; then
  mkdir -p "$keys" && chmod 700 "$keys"
  ssh-keygen -q -t ed25519 -N "" -C "t3os box" -f "$keys/ssh_host_ed25519_key"
fi
cp "$keys/ssh_host_ed25519_key" "$keys/ssh_host_ed25519_key.pub" "$stage/t3os/"

# Settings the installed box reads from /etc/t3os/settings.
{
  echo "T3OS_USER=$user"
  echo "T3OS_HOSTNAME=${T3OS_HOSTNAME:-}"
  echo "T3OS_HOSTNAME_PREFIX=$prefix"
  echo "T3CODE_CHANNEL=$channel"
  echo "T3OS_INSTALL_PING=$ping"
  echo "T3OS_LOCK_PASSWORD=$([[ -n ${T3OS_PASSWORD_HASH:-} ]] && echo 0 || echo 1)"
} >"$stage/t3os/settings"
# Any valid hash when there is none: late.sh locks the password then.
hash=${T3OS_PASSWORD_HASH:-'$6$t3oslocked$U93gyTsCzTbERqNO60rU5PnMWUpYILx2cUWJBeZ0wnRII1qW6Hu/beGK8UmDz0ox0xBFgf8hijKHsNDRkk5y9/'}
python3 - "$here/autoinstall.yaml" "$user" "${T3OS_NAME:-$user}" "$zone" "$hash" \
  >"$stage/autoinstall.yaml" <<'PY'
import json, sys
path, user, name, zone, hash = sys.argv[1:]
text = open(path).read()
# The installer's YAML parser breaks an emoji that is written as two JSON escapes, so
# escape only what YAML rejects or reads as a space, as for the Wi-Fi names below.
escapes = {n: f"\\u{n:04x}" for n in (*range(0x7f, 0xa0), 0xfffe, 0xffff)}
realname = json.dumps(name, ensure_ascii=False).translate(escapes)
for k, v in {"@USER@": json.dumps(user), "@NAME@": realname, "@TIMEZONE@": zone, "@PASSWORD_HASH@": json.dumps(hash)}.items():
    text = text.replace(k, v)
print(text, end="")
PY

if [[ -n ${WIFI_SSID:-} ]]; then
  # Apple devices type ’ for ', and routers keep it, so list both spellings.
  python3 - "$WIFI_SSID" 3<<<"${WIFI_PASS:?WIFI_PASS_FILE is required with WIFI_SSID}" \
    >"$stage/t3os/wifi.yaml" <<'PY'
import json, sys
ssid, password = sys.argv[1], open(3).read().rstrip("\n")
names = dict.fromkeys([ssid, ssid.replace("'", "’"), ssid.replace("’", "'")])
# A name has at most 32 bytes, and ’ takes three. One name that is too long would
# make the PC refuse all of its Wi-Fi settings.
names = [name for name in names if len(name.encode()) <= 32] or sys.exit("build: WIFI_SSID is longer than 32 bytes")

# Netplan rejects JSON surrogate pairs. Keep UTF-8 except where YAML rejects a
# character or reads it as a space. t3os feedback also reads these strings as JSON.
escapes = {n: f"\\u{n:04x}" for n in (*range(0x7f, 0xa0), 0xfffe, 0xffff)}

def quote(value):
    return json.dumps(value, ensure_ascii=False).translate(escapes)

print("      access-points:")
for name in names:
    print(f"        {quote(name)}:")
    print(f"          password: {quote(password)}")
PY
fi
# An OAuth secret needs tags and the flags that make its node permanent and
# preapproved. A plain auth key joins as the key's owner, with tags only if set.
if [[ -n ${TS_AUTHKEY:-} ]]; then
  key=$TS_AUTHKEY
  tags=${TS_TAGS:-}
  if [[ $key == tskey-client-* ]]; then
    key="$key?ephemeral=false&preauthorized=true"
    tags=${tags:-tag:box}
  fi
  printf '%s\n' "$key" >"$stage/t3os/tailscale-authkey"
  printf '%s\n' "$tags" >"$stage/t3os/tailscale-tags"
fi

# The newest kernel from Ubuntu 26.10 (Linux 7.3), for new drivers such as the
# MT7902 Wi-Fi. Canonical signs it, so Secure Boot works. late.sh installs it,
# so a box whose only network is such a card still gets online at first boot.
# The package layer has this kernel too, so then the stick needs no copy.
# Keep this until 26.04's HWE-edge kernel reaches 7.3.
archive=https://archive.ubuntu.com/ubuntu
# Package index for one suite and component, cached as $cache/<suite>-<component>-Packages.
packages() {
  index=$cache/$1-$2-Packages
  curl -fsS "$archive/dists/$1/$2/binary-amd64/Packages.gz" | gzip -dc >"$index"
}
field() { awk -v RS= -v p="$1" '$0 ~ "(^|\n)Package: " p "\n"' "$index" | sed -n "s/^$2: //p" | head -n 1; }
# Downloads a package from the current index into the stick's debs/, checked against the index.
fetch() {
  local path file
  path=$(field "$1" Filename)
  file=$cache/debs/$(basename "$path")
  [[ -s $file ]] || { curl -fsS -o "$file.part" "$archive/$path" && mv "$file.part" "$file"; }
  echo "$(field "$1" SHA512)  $file" | check_sha 512
  cp "$file" "$stage/t3os/debs/"
}
if [[ -z $layer ]]; then
  mkdir -p "$cache/debs" "$stage/t3os/debs"
  # From -updates: the release-day 7.3.0-9 panics when an MT7925 Wi-Fi card resets.
  packages stonking-updates main
  # The image, its modules, and every linux-main-modules-* package (zfs,
  # v4l2loopback, ...), which the modules package depends on.
  kernel=$(field linux-image-generic Depends | tr ',' '\n' |
    LC_ALL=C grep -oE 'linux-(image|modules|main-modules-[a-z0-9]+)-[0-9][^ ]*')
  for pkg in $kernel; do fetch "$pkg"; done
  [[ $kernel == *linux-image-* && $kernel == *linux-modules-* ]] ||
    fail "no kernel image or modules in linux-image-generic"
fi

# The menu starts the install by itself only when the internal disks are empty.
title=${release/ (/, }
python3 - "$here/grub.cfg" "${EXTRA_CMDLINE:-}" "${title%)}" >"$stage/grub.cfg" <<'PY'
import sys
print(open(sys.argv[1]).read().replace("@EXTRA_CMDLINE@", sys.argv[2]).replace("@RELEASE@", sys.argv[3]), end="")
PY

maps=(-map "$stage/autoinstall.yaml" /autoinstall.yaml
  -map "$stage/t3os" /t3os
  -map "$stage/grub.cfg" /boot/grub/grub.cfg)
# Ubuntu's installer copies the layers in the name of this file, one on top of the other:
# ubuntu-server-minimal, ubuntu-server, and then ours.
if [[ -n $layer ]]; then
  echo "build: package layer: $layer"
  xorriso -osirrox on -indev "$base" -extract /casper/install-sources.yaml "$stage/ubuntu-sources.yaml"
  python3 - "$stage/ubuntu-sources.yaml" >"$stage/install-sources.yaml" <<'PY'
import sys
text = open(sys.argv[1]).read()
old, new = "path: ubuntu-server-minimal.ubuntu-server.squashfs\n", "path: ubuntu-server-minimal.ubuntu-server.t3os.squashfs\n"
if text.count(old) != 1:
    sys.exit("build: this Ubuntu ISO does not have the layers that the package layer needs")
print(text.replace(old, new), end="")
PY
  maps+=(-map "$layer" /casper/ubuntu-server-minimal.ubuntu-server.t3os.squashfs
    -map "$stage/install-sources.yaml" /casper/install-sources.yaml)
else
  echo "build: no package layer: the PC downloads all packages at its first start"
fi

# Keep one ISO, so flash.sh cannot write an old one. Each is 3 to 4 GB and has secrets.
[[ -n ${OUT_ISO:-} ]] || rm -f "$cache"/t3os*.iso "$cache"/t3os*.iso.part
rm -f "$out" "$out.part"
umask 077
# It gets its name when it is complete, so flash.sh never writes half an ISO.
xorriso -indev "$base" -outdev "$out.part" \
  "${maps[@]}" \
  -boot_image any replay || { rm -f "$out.part"; fail "could not write the ISO. See the error above"; }
mv "$out.part" "$out"

# What leaves this computer. The rest, such as the Codex login, is in the plan of
# setup/PLAYBOOK.md.
row() { case $2 in "$HOME"/*) set -- "$1" "~${2#"$HOME"}" ;; esac; printf '  %-16s %s\n' "$1" "$2"; }
echo
echo "Copied from this computer to the USB drive, and from there to the PC:"
row WHAT FROM
row "Login name" "$user"
row "SSH public keys" "${SSH_KEYS_FILE:-https://github.com/${GITHUB_USER:-}.keys}"
echo "  SSH keys that can log in: $(grep -c . "$stage/t3os/authorized_keys")"
row "SSH host key" "$keys/ssh_host_ed25519_key"
if [[ -n ${WIFI_SSID:-} ]]; then row "Wi-Fi password" "${WIFI_PASS_FILE:-WIFI_PASS}"; fi
if [[ -n ${TS_AUTHKEY:-} ]]; then row "Tailscale key" "${TS_AUTHKEY_FILE:-TS_AUTHKEY}"; fi
if [[ -n ${T3OS_PASSWORD_HASH:-} ]]; then row "Password hash" T3OS_PASSWORD_HASH; fi
echo
if ((ping)); then
  echo "After the install, the PC sends one anonymous \"install completed\" ping. T3OS_INSTALL_PING=0 turns it off."
else
  echo "The PC does not send the \"install completed\" ping."
fi
echo "built $out: t3os $release (build $build_id)"
