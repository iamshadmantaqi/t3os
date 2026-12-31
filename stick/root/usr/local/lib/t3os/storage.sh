#!/bin/bash
# Sourced by t3os-firstboot. Only allocate from the volume group that holds /.
# Leave other disks alone, even when the user chose ERASE. Another disk can have an
# ubuntu-vg of its own, from an older Ubuntu or t3os. The installer then calls the
# new group ubuntu-vg-1.
vg_gib() {
  vgs --noheadings --nosuffix --units b -o "$1" "$vg" | awk '{print int($1 / 1073741824)}'
}
root_gib() { df -B1 --output=size / | awk 'END {print int($1 / 1073741824)}'; }

make_swap() {
  local ram disk size
  ram=$(awk '/^MemTotal/ { print int($2 / 1048576 + 0.99) }' /proc/meminfo)
  disk=$(vg_gib vg_size)
  size=$((ram > 32 ? ram : 32))
  # On a small disk, /home needs the space more. The doctor has the same rule.
  ((size <= disk / 8)) || size=$((disk / 8))
  # The installer gives half of a small disk to /, and up to 100 GiB of a larger one. t3os uses
  # less than 20. So swap goes there as a file if that leaves 40 GiB, and /home gets its space.
  if ((size < 32 && $(root_gib) - size >= 40)) && ! lvs "$vg/swap" &>/dev/null; then
    swap=/swap.img in_root=$size
    [[ $(blkid -p -s TYPE -o value $swap) == swap ]] || {
      fallocate -l "${size}g" $swap
      chmod 600 $swap
      mkswap -L swap $swap
    }
    return
  fi
  swap=/dev/$vg/swap
  lvs "$vg/swap" &>/dev/null || lvcreate -y -n swap -L "${size}g" "$vg"
  [[ $(blkid -s TYPE -o value "$swap") == swap ]] || mkswap -L swap "$swap"
}

# On a retry the LV can already exist, even if the next mkfs or mount failed.
make_data_volumes() {
  local size free
  lvs "$vg/home" &>/dev/null && return 0
  free=$(vg_gib vg_free)
  # T3 Code's data gets a quarter of the space, 32 to 128 GiB, so a full /home
  # cannot stop its database. A small disk has one volume.
  # What a swap file saves in the volume group is for /home, so it does not count here.
  if ((free - ${in_root:-0} >= 64)) && ! lvs "$vg/t3" &>/dev/null; then
    size=$((free / 4))
    ((size >= 32)) || size=32
    ((size <= 128)) || size=128
    lvcreate -y -n t3 -L "${size}g" "$vg"
  fi
  lvcreate -y -n home -l 100%FREE "$vg"
}

# nofail keeps SSH available for repairs. Order the mounts before the
# lingering user manager, which starts T3 Code without waiting for a login.
mount_storage() {
  local source=$1 target=$2 type=$3 opts=$4
  # An unmounted directory belongs to root. A missing mount must not
  # silently start a second database.
  [[ -d $target ]] || mkdir -m 700 "$target"
  grep -Fq " $target " /etc/fstab ||
    echo "$source $target $type $opts,nofail,x-systemd.before=user@$uid.service 0 0" >>/etc/fstab
  mountpoint -q "$target" || mount "$target"
}

storage() {
  local vg home=/home/${user:?} d tmp uid swap in_root
  vg=$(lvs --noheadings -o vg_name "$(findmnt -no SOURCE /)" | tr -d ' ')
  uid=$(id -u "$user")
  make_swap
  make_data_volumes
  grep -q "^$swap " /etc/fstab || echo "$swap none swap sw 0 0" >>/etc/fstab

  # /home is one XFS volume with no mounts between repos, worktrees and package
  # caches, because hard links do not work across mounts. The copy that stays
  # on the root volume keeps SSH working if this mount fails.
  [[ $(blkid -s TYPE -o value "/dev/$vg/home") == xfs ]] || mkfs.xfs -m reflink=1 -L home "/dev/$vg/home"
  if ! mountpoint -q /home; then
    tmp=$(mktemp -d)
    mount "/dev/$vg/home" "$tmp"
    cp -a /home/. "$tmp/"
    umount "$tmp"
    rmdir "$tmp"
  fi
  mount_storage "/dev/$vg/home" /home xfs noatime

  # T3 Code makes its update backups with reflinks, so the database and the
  # backups (runtime/db-backup) share this volume.
  if lvs "$vg/t3" &>/dev/null; then
    [[ $(blkid -s TYPE -o value "/dev/$vg/t3") == xfs ]] || mkfs.xfs -m reflink=1 -L t3 "/dev/$vg/t3"
    mount_storage "/dev/$vg/t3" /var/lib/t3 xfs noatime
    install -d -m 700 -o "$user" -g "$user" "$home/.t3"
    for d in userdata runtime; do
      # Never hide data. Only an empty folder can be from an interrupted setup.
      mountpoint -q "$home/.t3/$d" || [[ ! -e $home/.t3/$d ]] || rmdir "$home/.t3/$d"
      install -d -m 700 -o "$user" -g "$user" "/var/lib/t3/$d"
      mount_storage "/var/lib/t3/$d" "$home/.t3/$d" none bind,x-systemd.requires=/var/lib/t3
    done
  fi
  systemctl daemon-reload
  swapon -a
}
