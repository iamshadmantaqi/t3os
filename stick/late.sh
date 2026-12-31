#!/bin/sh
# Runs in the installer after the install, with the new system at /target.
# Copies the t3os files in, adds Wi-Fi support from the ISO's package pool,
# and writes the network config with this machine's real interface names.
set -eux
umask 022 # cp must keep the modes that build.sh set
src=/cdrom/t3os
sh "$src/screen.sh" step 3 || true
t=/target

. "$src/settings"
user=$T3OS_USER
cp -R "$src/root/." "$t/"
install -D -m 644 "$src/settings" "$t/etc/t3os/settings"
# Agents are root on their own box.
install -d -m 750 "$t/etc/sudoers.d"
echo "$user ALL=(ALL) NOPASSWD:ALL" >"$t/etc/sudoers.d/90-t3os"
chmod 440 "$t/etc/sudoers.d/90-t3os"
chmod 755 "$t/usr/local/sbin/t3os-firstboot" "$t/usr/local/sbin/net-watchdog" "$t/usr/local/sbin/t3os-wifi" \
  "$t/usr/local/sbin/t3os-tailscale-join" "$t/usr/local/sbin/t3os-kernel-check" "$t/usr/local/sbin/t3os-desktop-setup" "$t/usr/local/bin/t3os-space" \
  "$t/etc/networkd-dispatcher/routable.d/50-t3os-wifi-powersave" "$t/etc/update-motd.d/01-t3os" "$t/usr/local/lib/t3os/release" \
  "$t/usr/local/lib/t3os/console" "$t/usr/local/lib/t3os/panel" "$t/usr/local/bin/google-chrome"
install -D -m 644 "$src/build-id" "$t/etc/t3os/build-id"
# What the box was installed from. Each update adds a line.
install -D -m 644 "$src/history.jsonl" "$t/var/lib/t3os/history.jsonl"
if [ -s "$src/tailscale-authkey" ]; then
  install -D -m 600 "$src/tailscale-authkey" "$t/etc/t3os/tailscale-authkey"
  install -D -m 644 "$src/tailscale-tags" "$t/etc/t3os/tailscale-tags"
fi

install -d -m 700 "$t/home/$user/.ssh"
install -m 600 "$src/authorized_keys" "$t/home/$user/.ssh/authorized_keys"
curtin in-target -- chown -R "$user:$user" "/home/$user/.ssh"

# The build's SSH host key, the only one sshd offers (00-t3os.conf), so the
# setup machine knows the box before it boots.
rm -f "$t"/etc/ssh/ssh_host_*
install -m 600 "$src/ssh_host_ed25519_key" "$t/etc/ssh/ssh_host_ed25519_key"
install -m 644 "$src/ssh_host_ed25519_key.pub" "$t/etc/ssh/ssh_host_ed25519_key.pub"

# With the package layer, wpasupplicant and the newer kernel are there already. Without it,
# wpasupplicant and its one missing dependency come from the ISO pool, and the kernel from
# build.sh. The box boots the newer kernel by default because it is the newest.
if [ -d "$src/debs" ]; then
  mkdir -p "$t/var/cache/t3os"
  cp /cdrom/pool/main/p/pcsc-lite/libpcsclite1_*_amd64.deb \
    /cdrom/pool/main/w/wpa/wpasupplicant_*_amd64.deb "$src"/debs/*.deb "$t/var/cache/t3os/"
  curtin in-target -- sh -c 'dpkg -i /var/cache/t3os/*.deb'
  # The kernel's own GRUB hook does not run in the installer, so the first boot
  # would still use the old kernel.
  curtin in-target -- update-grub
fi

# Remove `console=tty9` from the installed system: Ubuntu copies boot flags over,
# and a failed boot on the installed PC must show its messages on the main screen.
sed -i 's/ *console=tty9//g' "$t/etc/default/grub" "$t"/etc/default/grub.d/*.cfg "$t/boot/grub/grub.cfg" || true

# Ethernet here. Wi-Fi comes from t3os-wifi.service at every boot, for
# whatever Wi-Fi card the box has then (netplan's networkd backend needs it by name).
# dhcp-identifier: Ubuntu's initramfs asks for an address with the MAC address as its ID. With
# another ID here, the router sees two computers, and the PC gets a new address at a restart.
# Hyper-V synthetic NICs (hv_netvsc) keep eth* names instead of en*.
rm -f "$t"/etc/netplan/*.yaml
printf 'network:\n  version: 2\n  ethernets:\n    lan:\n      match: {name: "en*"}\n      dhcp4: true\n      dhcp-identifier: mac\n      optional: true\n    lan-eth:\n      match: {name: "eth*"}\n      dhcp4: true\n      dhcp-identifier: mac\n      optional: true\n' \
  >"$t/etc/netplan/60-t3os.yaml"
if [ -s "$src/wifi.yaml" ]; then
  install -D -m 600 "$src/wifi.yaml" "$t/etc/t3os/wifi.yaml"
fi
chmod 600 "$t/etc/netplan/60-t3os.yaml"

curtin in-target -- systemctl enable t3os-firstboot.service t3os-wifi.service hw-watchdog-load.service \
  net-watchdog.timer chrony-wait.service cpu-performance.service t3os-kernel-check.service t3os-firewall.service \
  t3os-vm-power-key.service
curtin in-target -- systemctl mask sleep.target suspend.target hibernate.target \
  hybrid-sleep.target suspend-then-hibernate.target
# /tmp on disk. The 26.04 default is a RAM tmpfs that agents fill.
curtin in-target -- systemctl mask tmp.mount
curtin in-target -- /usr/local/lib/t3os/console "first boot pending"
sh "$src/screen.sh" step 4 || true
