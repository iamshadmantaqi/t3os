#!/usr/bin/env bash
# Installs the agent screens and the desktop MCP server on a t3os box, from the
# setup machine: Xvnc :99 with openbox, the per-session space daemon, the VNC
# password, the tailnet VNC port, and the `desktop` MCP server for Claude Code
# and Codex. Run it once after first boot, and again to update the screens.
#   stick/desktop.sh <ssh-host> [color]      e.g. desktop.sh t3os '#ffbf00'
# The color is for the box name on the main screen (default white).
# It restarts the user manager only when the GPU groups are missing.
set -euo pipefail
host=${1:?usage: desktop.sh <ssh-host> [color]}
here=$(cd "$(dirname "$0")" && pwd)
r() { ssh -o BatchMode=yes -o ConnectTimeout=10 "$host" "$@"; }
name=$(r hostname)
# Restarting t3os-spaced deletes every live agent screen, and running desktop
# MCP servers keep the old code until their session ends. Wait for an idle box.
idle() {
  [[ ${FORCE:-} == 1 ]] && return 0
  # Older boxes may not have the service yet. Only an inactive service or
  # a successful, empty listing is safe to restart without explicit consent.
  if ! live=$(r '
    state=$(systemctl --user show t3os-spaced.service -p ActiveState --value) || exit 1
    case "$state" in
      inactive) exit 0 ;;
      active) t3os-space list ;;
      *) echo "t3os-spaced is $state" >&2; exit 1 ;;
    esac'); then
    echo "$name: cannot check live agent screens; FORCE=1 reinstalls and may close live apps" >&2
    exit 1
  fi
  [[ -z $live ]] && return 0
  echo "$name: agent screens are live; run again when idle, or with FORCE=1" >&2
  exit 1
}
idle

# A box from before 0.0.1 has a 1280x800 wallpaper.png that this script drew. Now that
# file is only for your own picture.
r 'w=~/.config/t3os/wallpaper.png
   if [[ ! -e /usr/local/lib/t3os/panel && $(magick identify -format %wx%h "$w" 2>/dev/null) == 1280x800 ]]; then
     mv "$w" "${w%.png}-old.png"; fi'
# Agent screen (Xvnc :99 plus openbox) and the desktop MCP server. The files
# come from root/, so boxes built before the stick had them get them too.
# chmod: tar keeps the modes of this checkout, which can be private (umask 077).
COPYFILE_DISABLE=1 tar -C "$here/root" -cf - \
  etc/systemd/user/t3os-display.service etc/systemd/user/t3os-wm.service \
  etc/systemd/user/t3os-panel.service etc/xdg/t3os/tint2rc etc/xdg/t3os/Xresources \
  usr/local/lib/t3os/panel usr/local/lib/t3os/release usr/local/bin/google-chrome \
  usr/local/share/t3os usr/local/share/fonts/t3os usr/local/share/themes/t3os \
  etc/gtk-3.0/settings.ini etc/gtk-4.0/settings.ini usr/share/glib-2.0/schemas/90_t3os.gschema.override \
  usr/local/share/dbus-1/services/org.freedesktop.portal.Desktop.service \
  usr/local/share/applications etc/xdg/t3os/openbox-menu.xml \
  etc/systemd/user/t3os-space-.slice.d/90-limit.conf usr/local/bin/t3os-space \
  etc/systemd/user/t3os-spaced.service \
  usr/local/sbin/t3os-desktop-setup usr/local/lib/t3os/packages.sh usr/local/bin/t3os etc/codex/hooks.json \
  usr/local/lib/t3os/desktop_mcp.py usr/local/lib/t3os/wait_button.py \
  usr/local/lib/t3os/agent-shell.sh etc/claude-code/managed-settings.json \
  etc/t3os/AGENTS.md etc/tmpfiles.d/t3os-spaces.conf etc/sysctl.d/90-t3os.conf |
  r 'set -o pipefail; sudo tar -C / --no-same-owner -xvf - 2>/dev/null | (cd / && sudo xargs -d "\n" chmod u=rwX,go=rX)'
r 'sudo tee /usr/local/bin/t3os-doctor >/dev/null && sudo chmod 755 /usr/local/bin/t3os-doctor' <"$here/../bin/t3os-doctor"
r 'sudo /usr/local/sbin/t3os-desktop-setup --enable-services >/dev/null'
# Sandboxes need unprivileged user namespaces (see 90-t3os.conf).
r 'sudo sysctl --system >/dev/null'
# Again: an agent may have opened a screen during setup. Both restarts below
# delete live screens.
idle
# Setup adds the user to the GPU groups. The always-on user manager only sees new
# groups after a restart, which also restarts the T3 server and tmux.
r 'ps -o supgrp= -p "$(systemctl show -p MainPID --value user@$(id -u).service)" | grep -qw render ||
   { sudo systemctl restart user@$(id -u).service && sleep 3; }'
# One VNC password for all of this machine's agent screens, kept here. A box
# keeps the password it has, because another setup machine may have set it.
if ! r 'test -s ~/.config/t3os/vncpasswd'; then
  vnc_pw=${T3OS_HOME:-$HOME/.config/t3os}/vnc-password
  mkdir -p "$(dirname "$vnc_pw")"
  if [ ! -s "$vnc_pw" ]; then
    (umask 077 && python3 -c 'import secrets
print("".join(secrets.choice("abcdefghijkmnopqrstuvwxyz23456789") for _ in range(8)), end="")' >"$vnc_pw")
  fi
  r 'mkdir -p ~/.config/t3os && umask 077 && vncpasswd -f >~/.config/t3os/vncpasswd' <"$vnc_pw"
fi
# The panel draws the main screen with the box name in this color.
if [[ -n ${2:-} ]]; then r "cat >~/.config/t3os/color" <<<"$2"; fi
# Older versions set DISPLAY in the running user manager too. New services
# should start headless. Leave the running T3 server and its sessions alone.
# xrandr: a main screen with another size gets this one, and its apps stay open. The mode has
# its own name, because after a viewer changed the size, Xvnc has no mode 1440x900 on VNC-0 but
# refuses a new one with that name. --newmode fails when an earlier run made ours. That is fine.
# The X server is up here, because t3os-wm waits for it.
# The reload of dbus makes it read the portal file. It keeps all connections.
r 'systemctl --user daemon-reload &&
   if systemctl --user -q is-active dbus; then systemctl --user reload dbus; fi &&
   if systemctl --user show-environment | grep -Fxq "DISPLAY=:99"; then
     systemctl --user unset-environment DISPLAY
   fi &&
   systemctl --user enable --now t3os-display t3os-wm t3os-panel t3os-spaced &&
   export DISPLAY=:99 &&
   { xdpyinfo | grep -q " 1440x900 " ||
     { xrandr --newmode t3os-1440x900 0 1440 1440 1440 1440 900 900 900 900 2>/dev/null
       xrandr --addmode VNC-0 t3os-1440x900 && xrandr --output VNC-0 --mode t3os-1440x900; }; } &&
   systemctl --user restart t3os-wm t3os-panel t3os-spaced'
# Tailscale would replace a forward that the user made on this port.
r 'forwards=$(tailscale serve status --json) || exit
   if ! grep -q "\"5999\":" <<<"$forwards"; then
     tailscale serve --bg --tcp 5999 tcp://localhost:5999 >/dev/null
   elif ! grep -A1 "\"5999\":" <<<"$forwards" | grep -q "\"localhost:5999\""; then
     echo "VNC not shared: this box already forwards port 5999 to something else"; fi' ||
  echo "VNC not shared yet: the box is not on the tailnet"
# Re-added every run, so boxes that ran it from the old /opt/t3os/desktop-mcp
# venv move to the system python3. Running sessions keep their old server.
r 'bash -lc "claude mcp remove --scope user desktop >/dev/null 2>&1; claude mcp add --scope user desktop -- /usr/bin/python3 /usr/local/lib/t3os/desktop_mcp.py >/dev/null"'
# Codex asks before each MCP call, and `codex exec` cannot answer, so its
# desktop calls failed. The tools only touch the session's own screen, so
# approve them without asking.
r 'python3 -' <<'PY'
import re, sys, tomllib
from pathlib import Path
p = Path.home() / ".codex/config.toml"
p.parent.mkdir(exist_ok=True)
old = p.read_text() if p.exists() else ""
s = old.rstrip("\n") + "\n"
# TOML also reads [mcp_servers . "desktop"] as this table. Write the plain name, which the doctor looks for too.
s = re.sub(r"""^([ \t]*)\[[ \t]*(["']?)mcp_servers\2[ \t]*\.[ \t]*(["']?)desktop\3[ \t]*\]""", r"\1[mcp_servers.desktop]", s, flags=re.M)
# The header can have spaces before it and a comment after it. A second table makes the file unreadable for Codex.
header = re.compile(r"^[ \t]*\[mcp_servers\.desktop\][ \t]*(#.*)?\n", re.M)
if not header.search(s):
    s += '\n[mcp_servers.desktop]\ncommand = "/usr/bin/python3"\nargs = ["/usr/local/lib/t3os/desktop_mcp.py"]\n'
s = re.sub(r'^([ \t]*)command = "/opt/t3os/desktop-mcp/bin/python"', r'\1command = "/usr/bin/python3"', s, flags=re.M)
if "default_tools_approval_mode" not in tomllib.loads(s)["mcp_servers"]["desktop"]:
    s = header.sub(lambda found: found[0] + 'default_tools_approval_mode = "approve"\n', s, count=1)
def split(text):
    config = tomllib.loads(text)
    servers = config.pop("mcp_servers", {})
    return servers.pop("desktop", {}), servers, config
# A header in a long text can mislead the lines above. So save only if no other setting changed.
if split(s)[1:] != split(old)[1:] or "default_tools_approval_mode" not in split(s)[0]:
    sys.exit(f'{p} is unusual, so it stays as it is. Add default_tools_approval_mode = "approve" to its desktop server')
p.write_text(s)
PY

# Linux keeps new files in memory for up to 30 seconds. Without this, a pulled plug right
# after the setup leaves them empty, also the t3os command.
r sync

echo "== $name: desktop checks"
r 'unshare -Ur true && echo "user namespaces: ok"'
r 'test -S /tmp/t3os-spaces/ctl.sock && echo "space daemon: ok"'
r 'bash -lc "claude mcp get desktop"' | grep -E "Status|desktop"
r 'codex mcp get desktop 2>&1 | grep -E "enabled|approval"; grep -A4 "^[[:space:]]*\[mcp_servers.desktop\]" ~/.codex/config.toml | grep -q "approval_mode = \"approve\"" && echo "codex desktop MCP: ok"'
