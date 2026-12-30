#!/bin/sh
# Draws the installer's screen, so nobody has to read its log. It has its own virtual
# terminal. The log stays on the first one (Alt+F1).
#
#   screen.sh step N                        1 disks, 2 Ubuntu, 3 t3os, 4 restart
#   screen.sh stop CODE TITLE TEXT [DO]...  yellow: nothing broke, the user has to act
#   screen.sh failed                        red: the error-commands of autoinstall.yaml
#   screen.sh detail                        prints what step 2 does right now
#
# A code never changes its meaning. People send a photo of it to their agent.
# TERMINAL, STATE, LOG, MOUNTS and CASPER are for tests.
set -u
here=$(dirname "$0")
tty=${TERMINAL:-/dev/tty8}
run=${STATE:-/run/t3os}
mkdir -p "$run"
esc=$(printf '\033')
off="${esc}[0m" bold="${esc}[1m" gray="${esc}[90m" green="${esc}[92m" pink="${esc}[95m"
yellow_bar="${esc}[30;43m" red_bar="${esc}[97;41m" pink_bar="${esc}[97;45m"

release=$("$here/root/usr/local/lib/t3os/release" "$here/history.jsonl" 2>/dev/null)
# Only ASCII, so that a byte is a column when `step` cuts a long name.
disk=$(cat "$run/disk" 2>/dev/null | LC_ALL=C tr -cd ' -~')
at=$(cat "$run/step" 2>/dev/null || echo 1)

bar() { printf '%s\n' "$1$(printf '%-76s' "")$off" "$1$(printf '  %-74s' "$2")$off" "$1$(printf '%-76s' "")$off" ''; }
text() { printf '%s\n' "$1" | fold -s -w 72 | sed 's/^/  /'; }
show() { # clears the screen and draws stdin on it
  { printf '%s\n' "${esc}[H${esc}[2J${esc}[?25l" "  ${pink}${bold}t3os$off  ${gray}$release$off" ''; cat; } >"$tty" 2>/dev/null
  # Without a screen there is nothing to switch, for example with a serial console only.
  [ "$tty" != /dev/tty8 ] || chvt 8 2>/dev/null || true
}
callout() { # <bar color> <code> <title> <text> [<what to do>]...
  color=$1 code=$2 title=$3 what=$4
  shift 4
  : >"$run/stopped" # ends the clock, and `failed` keeps this screen
  {
    bar "$color" "$title"
    text "$what"
    if [ "$at" -lt 2 ]; then
      printf '\n  %s\n' "${green}Nothing was erased. The disks are as they were.$off"
    else
      echo
      text "The install had started to erase ${disk:-the disk}. Treat its old data as gone. Other disks were not touched."
    fi
    if [ $# -gt 0 ]; then
      printf '\n  %s\n' "${bold}What to do$off"
      n=0
      for line; do
        # Steps get a number. "If" lines are a choice.
        case $line in "If "*) mark="-  " ;; *) n=$((n + 1)) mark="$n. " ;; esac
        printf '%s\n' "$line" | fold -s -w 68 | sed "1s/^/  $mark/; 2,\$s/^/     /"
      done
    fi
    [ "$color" = "$red_bar" ] || printf '\n  %s\n' "Not clear? Take a photo of this screen and give it to your agent."
    printf '\n  %s\n' \
      "${gray}Code $code. The log is on Alt+F1, and Alt+F8 comes back here.$off"
  } | show
}
# Ubuntu's installer says nothing during its long copy, so look at what it does. It unpacks
# these files with one rsync. Their full size is not written anywhere. It is about twice as
# much, measured with 0.0.2.
detail() {
  if grep -q ' /target ' "${MOUNTS:-/proc/mounts}" && pgrep -x rsync >/dev/null; then
    : >"$run/copied"
    layers=${CASPER:-/cdrom/casper}/ubuntu-server-minimal
    ls -ln "$layers.squashfs" "$layers.ubuntu-server.squashfs" "$layers.ubuntu-server.t3os.squashfs" 2>/dev/null |
      awk -v kib="$(df -Pk /target | awk 'NR == 2 { print $3 }')" '{ all += $5 * 2 }
        END { now = kib * 1024; if (all < now) all = now
          printf "Copying files: %.1f of about %.1f GB\n", now / 1e9, all / 1e9 }'
  elif [ -e "$run/copied" ]; then
    echo "Setting up the kernel and boot loader"
  else
    echo "Preparing the disk"
  fi
}

case ${1:-} in
detail) detail ;;
step)
  echo "$2" >"$run/step"
  i=0
  {
    [ "$2" = 4 ] && bar "$pink_bar" "INSTALLED. IT RESTARTS NOW" || bar "$pink_bar" "INSTALLING"
    for name in "Check the disks" "Install Ubuntu${disk:+ on $disk}" "Add t3os" "Restart"; do
      i=$((i + 1))
      # A line of more than 80 columns moves the line for `detail`.
      [ ${#name} -le 70 ] || name="$(printf '%.67s' "$name")..."
      if [ $i -lt "$2" ]; then
        printf '  %s\n' "${gray}[done]  $name$off"
      elif [ $i = "$2" ]; then
        printf '  %s\n' "${bold}[ >> ]  $name$off"
        [ $i != 2 ] || echo # for `detail`, on line 10
      else
        printf '  %s\n' "[    ]  $name"
      fi
    done
    echo
    if [ "$2" = 4 ]; then
      text "Remove the USB drive when this screen goes black, not before. Then the PC downloads your tools. This usually takes 5 to 15 minutes, longer on a slow network. The screen shows each step."
    else
      text "This takes about 5 minutes. Leave the USB drive in, and do not turn the PC off."
    fi
    printf '\n  %s\n' "${gray}The log is on Alt+F1, and Alt+F8 comes back here.$off"
  } | show
  # A clock that moves says that the installer is not stuck. It ends with the restart or a stop.
  [ "$2" = 1 ] && [ "$tty" = /dev/tty8 ] || exit 0
  start=$(cut -d. -f1 /proc/uptime)
  (
    while [ ! -e "$run/stopped" ] && [ "$(cat "$run/step")" != 4 ]; do
      now=$(($(cut -d. -f1 /proc/uptime) - start))
      printf '%s' "${esc}[5;60H$pink_bar$(printf '%3d min %2d s' $((now / 60)) $((now % 60)))$off" >"$tty"
      if [ "$(cat "$run/step")" = 2 ] && [ $((now % 2)) = 0 ]; then
        text=$(detail)
        [ "$(cat "$run/step")" != 2 ] || [ -e "$run/stopped" ] ||
          printf '%s' "${esc}[10;11H$gray$(printf '%-60s' "$text")$off" >"$tty"
      fi
      sleep 1
    done
  ) >/dev/null 2>&1 &
  ;;
stop)
  shift
  callout "$yellow_bar" "$@"
  ;;
failed)
  [ ! -e "$run/stopped" ] || exit 0
  # The last line that says what is wrong, from our scripts and from the installer.
  # An error in the installer itself is only in its events: "subiquity/Install/install: <error>".
  # Indented events are the steps inside, and most of them only say what they do.
  # shellcheck disable=SC2046 # one -t for each part of the installer
  reason=$({ [ -n "${LOG:-}" ] && cat "$LOG" || journalctl -b -o cat $(journalctl -b -F SYSLOG_IDENTIFIER |
    sed -nE 's/^((subiquity_echo|subiquity_event|subiquity_log|curtin_log)\..*)/-t \1/p'); } 2>/dev/null |
    sed -E '/^ +subiquity\//d; s|^subiquity/[^ ]*||' |
    grep -vE "^ *(\+|start:|finish:|running |raise |Command: |Exit code|Reason: |Stdout: |mdadm: |An error occurred)" |
    grep -vE "returned non-zero|Command execution failure|Unexpected error while running|Stderr: *('')?$|^ *Traceback|before retry|dmesg\(1\)" |
    grep -iE 'error|fail|cannot|can.t|unable|not |no such|no space|denied|missing|invalid' | tail -n 1 |
    sed -E 's/^ *(Stderr: *)?//' | tr -d '\033' | cut -c1-300)
  case $at in
  1) code=CHECK-FAILED part="while it checked the disks" ;;
  2) code=UBUNTU-FAILED part="while it installed Ubuntu" ;;
  *) code=T3OS-FAILED part="while it added t3os" ;;
  esac
  callout "$red_bar" "$code" "THE INSTALL FAILED" "The installer broke $part. The last error was:

${reason:-No error text. The log has the details.}" \
    "Press Ctrl+Alt+Del to restart, and try once more." \
    "Does it stop here again? Give a photo of this screen to your agent, or open an issue: github.com/pingdotgg/t3os/issues"
  ;;
*)
  echo "usage: screen.sh step N | stop CODE TITLE TEXT [DO]... | failed" >&2
  exit 2
  ;;
esac
exit 0
