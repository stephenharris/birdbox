#!/bin/bash -e

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${ROOTFS_DIR}/opt/birdbox"

install -d -m 0755 "$APP_DIR/templates"
install -m 0644 "$SCRIPT_DIR/files/app.py" "$SCRIPT_DIR/files/camera.py" "$APP_DIR/"
install -m 0644 "$SCRIPT_DIR/files/templates/index.html" \
  "$SCRIPT_DIR/files/templates/gallery.html" \
  "$SCRIPT_DIR/files/templates/video_gallery.html" "$APP_DIR/templates/"
install -m 0644 "$SCRIPT_DIR/files/birdbox.service" \
  "$ROOTFS_DIR/etc/systemd/system/birdbox.service"
install -m 0644 "$SCRIPT_DIR/files/birdbox-wifi.service" \
  "$ROOTFS_DIR/etc/systemd/system/birdbox-wifi.service"
install -m 0755 "$SCRIPT_DIR/files/birdbox-wifi" \
  "$ROOTFS_DIR/usr/local/sbin/birdbox-wifi"
install -d -m 0700 "$ROOTFS_DIR/etc/birdbox"
install -m 0600 "$SCRIPT_DIR/files/birdbox-ap.conf" \
  "$ROOTFS_DIR/etc/birdbox/ap.conf"
install -m 0644 "$SCRIPT_DIR/files/birdbox-web.env" \
  "$ROOTFS_DIR/etc/birdbox/web.env"

on_chroot <<'EOF'
useradd --system --no-create-home --home-dir /nonexistent \
  --shell /usr/sbin/nologin --groups video birdboxd
systemctl enable NetworkManager.service
systemctl enable birdbox-wifi.service birdbox.service
EOF
