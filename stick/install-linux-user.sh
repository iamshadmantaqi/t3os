#!/usr/bin/env bash
# The dev tools that Ubuntu lacks or ships too old. First boot runs this from
# the ISO, after the apt packages. It installs what is missing into ~/.local/bin,
# from static release binaries and each project's own installer. No sudo.
# x86_64 only. Safe to run again. Claude Code and Codex have their own steps in
# first boot.
# No -e: one blocked website must not stop the other tools. The check at the end
# lists what is missing.
set -uo pipefail

BIN="$HOME/.local/bin"
mkdir -p "$BIN"
export PATH="$BIN:$HOME/.bun/bin:$HOME/.local/share/pnpm/bin:$HOME/.local/share/vite-plus/bin:$HOME/.opencode/bin:$HOME/.vite-plus/bin:$PATH"

log() { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
have() { command -v "$1" >/dev/null 2>&1; }

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
  printf 'This installer is for x86_64 Linux only.\n' >&2
  exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Resolve the latest release tag from the releases/latest redirect,
# avoiding the unauthenticated api.github.com rate limit. Without a tag it fails,
# so that the caller does not ask for a file with an empty version.
latest_tag() {
  local url
  if url="$(curl -fsSI -o /dev/null -w '%{redirect_url}' "https://github.com/$1/releases/latest")" &&
    [[ "$url" =~ ^https://github\.com/[^/]+/[^/]+/releases/tag/([^/?#]+)$ ]]; then
    printf '%s\n' "${BASH_REMATCH[1]}"
  else
    warn "no release tag for $1. Check https://github.com/$1/releases"
    return 1
  fi
}

# install_tarball <name> <url> <path-inside-archive>
install_tarball() {
  local name="$1" url="$2" inner="$3"
  local dir="$TMP/$name"
  mkdir -p "$dir"
  curl -fsSL -o "$dir/pkg" "$url" && tar -xf "$dir/pkg" -C "$dir" && install -m 0755 "$dir/$inner" "$BIN/$name"
}

# install_file <name> <url>
install_file() {
  curl -fsSL -o "$TMP/$1.file" "$2" && install -m 0755 "$TMP/$1.file" "$BIN/$1"
}

# run_installer <url> <command...>: runs the command on the script from the URL. Not through a pipe,
# because then the first half of a script runs before curl knows that the download failed.
run_installer() {
  local script
  script="$(curl -fsSL "$1")" && "${@:2}" <<<"$script"
}

if ! have jq; then
  log "Installing jq (needed to resolve GitHub releases)"
  install_file jq "https://github.com/jqlang/jq/releases/latest/download/jq-linux-amd64"
fi

if ! have delta; then
  log "Installing git-delta"
  v="$(latest_tag dandavison/delta)" &&
    install_tarball delta \
      "https://github.com/dandavison/delta/releases/download/${v}/delta-${v}-x86_64-unknown-linux-musl.tar.gz" \
      "delta-${v}-x86_64-unknown-linux-musl/delta"
fi

if ! have lazygit; then
  log "Installing lazygit"
  v="$(latest_tag jesseduffield/lazygit)" &&
    install_tarball lazygit \
      "https://github.com/jesseduffield/lazygit/releases/download/${v}/lazygit_${v#v}_Linux_x86_64.tar.gz" \
      "lazygit"
fi

if ! have fd; then
  log "Installing fd"
  v="$(latest_tag sharkdp/fd)" &&
    install_tarball fd \
      "https://github.com/sharkdp/fd/releases/download/${v}/fd-${v}-x86_64-unknown-linux-musl.tar.gz" \
      "fd-${v}-x86_64-unknown-linux-musl/fd"
fi

if ! have rg; then
  log "Installing ripgrep"
  v="$(latest_tag BurntSushi/ripgrep)" &&
    install_tarball rg \
      "https://github.com/BurntSushi/ripgrep/releases/download/${v}/ripgrep-${v}-x86_64-unknown-linux-musl.tar.gz" \
      "ripgrep-${v}-x86_64-unknown-linux-musl/rg"
fi

if ! have just; then
  log "Installing just"
  v="$(latest_tag casey/just)" &&
    install_tarball just \
      "https://github.com/casey/just/releases/download/${v}/just-${v}-x86_64-unknown-linux-musl.tar.gz" \
      "just"
fi

# Pinned: newer tokei releases (v13+) ship no prebuilt Linux binaries.
if ! have tokei; then
  log "Installing tokei"
  install_tarball tokei \
    "https://github.com/XAMPPRocky/tokei/releases/download/v12.1.2/tokei-x86_64-unknown-linux-gnu.tar.gz" \
    "tokei"
fi

if ! have yt-dlp; then
  log "Installing yt-dlp"
  install_file yt-dlp "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux"
fi

if ! have cloc; then
  log "Installing cloc"
  v="$(latest_tag AlDanial/cloc)" &&
    install_file cloc "https://github.com/AlDanial/cloc/releases/download/${v}/cloc-${v#v}.pl"
fi

if ! have ffmpeg; then
  log "Installing ffmpeg (BtbN static build)"
  dir="$TMP/ffmpeg"
  mkdir -p "$dir"
  curl -fsSL -o "$dir/pkg.tar.xz" \
    "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-linux64-gpl.tar.xz" &&
    tar -xJf "$dir/pkg.tar.xz" -C "$dir" &&
    install -m 0755 "$dir"/ffmpeg-master-latest-linux64-gpl/bin/{ffmpeg,ffprobe} "$BIN/"
fi

if ! have hyperfine; then
  log "Installing hyperfine"
  v="$(latest_tag sharkdp/hyperfine)" &&
    install_tarball hyperfine \
      "https://github.com/sharkdp/hyperfine/releases/download/${v}/hyperfine-${v}-x86_64-unknown-linux-musl.tar.gz" \
      "hyperfine-${v}-x86_64-unknown-linux-musl/hyperfine"
fi

# Go lives in ~/.local/go, with go and gofmt linked into ~/.local/bin.
if ! have go; then
  log "Installing Go"
  v="$(curl -fsSL 'https://go.dev/VERSION?m=text' | head -1)"
  curl -fsSL "https://go.dev/dl/${v}.linux-amd64.tar.gz" | tar -xz -C "$TMP" &&
    rm -rf "$HOME/.local/go" && mv "$TMP/go" "$HOME/.local/go" &&
    ln -sf "$HOME/.local/go/bin/go" "$HOME/.local/go/bin/gofmt" "$BIN/"
fi

# tig has no static release builds. On dpkg systems, extract the distro
# package into ~/.local without root; elsewhere, warn and continue.
if ! have tig; then
  if have apt-get && have dpkg; then
    log "Installing tig (apt-get download + dpkg -x)"
    (cd "$TMP" && apt-get download tig >/dev/null 2>&1) || warn "apt-get download tig failed"
    deb="$(ls "$TMP"/tig_*.deb 2>/dev/null | head -1 || true)"
    if [[ -n "$deb" ]]; then
      dpkg -x "$deb" "$TMP/tig-root"
      install -m 0755 "$TMP/tig-root/usr/bin/tig" "$BIN/tig"
    else
      warn "tig .deb not found; skipping tig"
    fi
  else
    warn "no static tig build available and no dpkg; skipping tig"
  fi
fi

if ! have fnm; then
  log "Installing fnm"
  run_installer https://fnm.vercel.app/install bash -s -- --install-dir "$BIN" --skip-shell
fi

if ! have bun; then
  log "Installing bun"
  run_installer https://bun.sh/install bash
fi

if ! have vp; then
  log "Installing Vite+ (provides vp, node, npm, npx)"
  run_installer https://vite.plus bash
fi

if ! have pnpm; then
  log "Installing pnpm"
  run_installer https://get.pnpm.io/install.sh env SHELL="${SHELL:-/bin/bash}" ENV="$HOME/.bashrc" sh -
fi

if ! have opencode; then
  log "Installing OpenCode"
  run_installer https://opencode.ai/install bash
fi

log "Installing Playwright Chromium (first boot installs its system libraries)"
# Playwright gets Chromium from storage.googleapis.com and dials IPv6 first.
# Some home networks route IPv6 but do not reach the internet, and Playwright
# 1.63 aborts before its IPv4 fallback connects (microsoft/playwright#42769).
# For some servers, Google answers IPv6 with 403 "not available in your
# location". The preload hides IPv6 addresses from Playwright's lookups, so the
# download uses IPv4.
# --no-remove keeps browser revisions that other Playwright installs use.
cat > "$TMP/pw-ipv4.cjs" <<'JS'
const dns = require('node:dns').promises;
const lookup = dns.lookup;
dns.lookup = (host, opts) => (opts?.family === 6 && opts.all ? Promise.resolve([]) : lookup(host, opts));
JS
playwright_chromium_ok=1
if ! NODE_OPTIONS="${NODE_OPTIONS:-} --require $TMP/pw-ipv4.cjs" npx -y playwright@latest install --no-remove chromium; then
  warn "Playwright Chromium download failed. Fallback: a distro chromium (/usr/bin/chromium) via executablePath."
  playwright_chromium_ok=0
fi

if ! have ccusage; then
  log "Installing ccusage"
  bun install -g ccusage
fi

log "Verifying"
failures=0
for tool in git gh delta lazygit tig rg fd jq btop tmux fnm ffmpeg yt-dlp cloc tokei just curl hyperfine go bun vp pnpm opencode ccusage; do
  if have "$tool"; then
    printf '  ok   %s\n' "$tool"
  else
    printf '  MISS %s\n' "$tool"
    failures=$((failures + 1))
  fi
done
if (( playwright_chromium_ok )); then
  printf '  ok   playwright-chromium\n'
else
  printf '  MISS playwright-chromium\n'
  failures=$((failures + 1))
fi

if (( failures > 0 )); then
  printf '\n%d tool(s) missing (git/gh/btop/tmux/curl need the distro package manager if absent).\n' "$failures"
  exit 1
fi

printf '\nAll common tools present.\n'
