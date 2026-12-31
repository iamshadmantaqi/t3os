#!/bin/sh
# Picks the disk for t3os and writes it into /autoinstall.yaml, which the installer
# reads again after this script. Until then that file names a disk that does not
# exist, so a failure here cannot erase anything.
# Only the explicit ERASE menu entry may overwrite a disk with data.
# Do not mount existing filesystems or activate their volume groups.
set -eu

draw() { sh /cdrom/t3os/screen.sh "$@" || true; }
stop() { # <code> <title> <what is wrong> [<what to do>]...
  echo "t3os: $1: $3 Nothing was erased." >&2
  draw stop "$@"
  shift 3
  [ $# -eq 0 ] || printf '%s\n' "$@" | sed 's/^/t3os: /' >&2
  exit 1
}
describe() { echo "/dev/$1 ($(lsblk -dno SIZE,MODEL "/dev/$1" | awk '{ $1 = $1; print }'))"; }

draw step 1
udevadm settle -t 30 || true
# The drive that the installer runs from. /cdrom can be a partition of it, or a device on
# top of it: with Ventoy it is /dev/mapper/ventoy, which lsblk does not find. So ask sysfs.
media=$(readlink -f "/sys/dev/block/$(findmnt -no MAJ:MIN /cdrom | tr -d ' ' | sort -u)") || media=unknown
while set -- "$media"/slaves/* && [ -e "$1" ]; do media=$(readlink -f "$1"); done
[ ! -e "$media/partition" ] || media=$(dirname "$media")
media=$(basename "$media")
# Without this drive, the list below could offer the drive that the installer runs from.
[ -e "/sys/block/$media" ] || stop BOOT-DRIVE-UNKNOWN "THE INSTALLER CANNOT FIND ITS OWN USB DRIVE" \
  "It cannot tell which drive it runs from, so it cannot be sure that it leaves that drive alone." \
  "Write the installer to a whole USB drive with stick/flash.sh, and start the PC from that one."

# Internal disks: not the installer, no USB drives and no SD cards. Under 100 MB,
# it is a floppy drive, an empty card reader or a boot area of eMMC. The best one
# comes first: the largest SSD of 60 GB or more, because a smaller one can be a
# cache, and then the largest disk.
disks=$(lsblk -dbnro NAME,TYPE,SIZE,ROTA,TRAN | while read -r disk type size rota tran; do
  [ "$type" = disk ] && [ "$disk" != "$media" ] && [ "$tran" != usb ] && [ "$size" -ge 100000000 ] || continue
  [ "$(cat "/sys/block/$disk/device/type" 2>/dev/null)" != SD ] || continue
  [ "$rota" = 0 ] && [ "$size" -ge 60000000000 ] && rank=1 || rank=2
  echo "$rank $size $disk"
done | sort -k1,1n -k2,2nr)
[ -n "$disks" ] || stop NO-DISK "NO INTERNAL DISK FOUND" \
  "The installer sees no disk in this PC that it can use. USB drives and SD cards do not count." \
  "Open the firmware setup of the PC, and set the storage mode to AHCI, not RAID or RST." \
  "Restart and try again."
size=$(echo "$disks" | head -n 1 | cut -d' ' -f2)
target=$(echo "$disks" | head -n 1 | cut -d' ' -f3)
[ "$size" -ge 30000000000 ] || stop DISK-TOO-SMALL "THE DISK IS TOO SMALL" \
  "$(describe "$target") is too small. t3os needs a disk of 30 GB or more." "Use a PC with a larger disk."
# ERASE cannot ask which disk to take, so it works only when there is one.
names=$(echo "$disks" | cut -d' ' -f3)
several() { # <code> <title>
  stop "$1" "$2" "ERASE works only when the PC has one internal disk. This one has:
$(for disk in $names; do describe "$disk"; done)" \
    "Turn the PC off, and disconnect each disk that you want to keep. Or turn it off in the firmware setup." \
    "Start the installer again. Press the down arrow within 5 seconds, and pick ERASE."
}

if ! grep -Eq '(^| )t3os\.erase( |$)' /proc/cmdline; then
  # A whole-disk filesystem can have no partitions. Check both the device
  # tree and the signatures. A failed probe must stop the unattended install.
  for disk in $names; do
    children=$(lsblk -nro NAME "/dev/$disk")
    signatures=$(wipefs --no-act --noheadings --output TYPE "/dev/$disk") || signatures=unreadable
    [ "$children" != "$disk" ] || [ -n "$signatures" ] || continue
    [ "$names" = "$target" ] || several DISKS-NOT-EMPTY "THIS PC HAS SEVERAL DISKS, AND ONE HAS DATA ON IT"
    stop DISK-NOT-EMPTY "THIS PC ALREADY HAS DATA ON ITS DISK" "$(describe "$disk") is not empty." \
      "If t3os just finished installing: remove the USB drive, and press Ctrl+Alt+Del." \
      "If you want to delete everything on this disk and install t3os: press Ctrl+Alt+Del. At the menu, press the down arrow within 5 seconds, and pick ERASE."
  done
elif [ "$names" != "$target" ]; then
  several SEVERAL-DISKS "THIS PC HAS MORE THAN ONE INTERNAL DISK"
fi

# Without room in the firmware for a boot entry, GRUB stops the install, and by then the disk is
# erased. An entry needs less than 1 KB. With less than 4 KB, make the variables read-only: GRUB
# then only warns, and the PC starts from its copy in EFI/BOOT, which adds the entry later. Then
# the installer must not change other entries either. Firmware that does not say how much is free
# has a total of 0. Do not try it with a write: some firmware frees that space only at a restart.
nvram=true vars=/sys/firmware/efi/efivars
room=$(stat -f -c '%b %a' "$vars" 2>/dev/null) || room="0 0"
if mountpoint -q "$vars" && [ "${room% *}" -gt 0 ] && [ "${room#* }" -lt 4096 ]; then
  nvram=false
  echo "t3os: the firmware has only ${room#* } bytes for a boot entry. GRUB goes only into EFI/BOOT."
  mount -o remount,ro "$vars" || stop NO-BOOT-ENTRY "THE PC CANNOT STORE A BOOT ENTRY" \
    "Its firmware has no room for one." "Open the firmware setup of the PC, load the default settings, and try again."
fi

echo "t3os: installing on $(describe "$target"). Other disks stay as they are."
config=$(sed "s|@DISK@|/dev/$target|; s|update_nvram: true|update_nvram: $nvram|" /autoinstall.yaml)
printf '%s\n' "$config" >/autoinstall.yaml
describe "$target" >/run/t3os/disk || true
draw step 2
