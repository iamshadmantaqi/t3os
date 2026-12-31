#!/usr/bin/env bash
# Asks for one secret with hidden input and saves it for the setup, so it never
# goes into a chat, a command line or the shell history.
#   stick/secret.sh tailscale      ~/.config/t3os/secrets/tailscale (mode 600)
# Run it in a terminal. macOS opens one with zsh, so this needs its own bash.
set -euo pipefail
name=${1:?usage: secret.sh <wifi|tailscale|claude|...>}
# In the C locale, because a-z has no i in Turkish.
(LC_ALL=C; [[ $name =~ ^[a-z0-9-]+$ ]]) || { echo "secret: use a short name such as wifi" >&2; exit 2; }
dir=${T3OS_HOME:-$HOME/.config/t3os}/secrets
umask 077
mkdir -p "$dir"
rm -f "$dir/$name" # the agent waits for this file, so an old one must not look like the answer
if [[ $name == t3-email ]]; then
  # Whoever owns this address can approve the PC and control it, so catch typing mistakes.
  IFS= read -rs -p "Type the email of your T3 account and press Return. It stays hidden: " value
  echo
  IFS= read -rs -p "Type it again: " again
  echo
  [[ $value == "$again" ]] || { echo "The two are not the same. Nothing saved. Run this again." >&2; exit 1; }
  [[ $value =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]] ||
    { echo "This is not an email address. Nothing saved. Run this again." >&2; exit 1; }
else
  IFS= read -rs -p "Paste the $name secret and press Return. It stays hidden: " value
  echo
fi
[[ -n $value ]] || { echo "Nothing saved." >&2; exit 1; }
printf %s "$value" >"$dir/$name"
echo "Saved. You can close this window."
