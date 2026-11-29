# Birdbox Camera

Birdbox is a Raspberry Pi appliance image for a Pi Zero 2 W and Pi Camera Module 2
NOIR. The image includes the application, camera dependencies, Wi-Fi access point,
and systemd services; no application installation is needed on the Pi.

The camera is off at boot. It starts when a client enables preview or photo capture.
Photo capture is off at boot and must be enabled from the UI.

## Build a distributable image

Build on a Debian/Ubuntu Linux machine with Docker and Git installed. The build
downloads [pi-gen](https://github.com/RPi-Distro/pi-gen), then builds a 32-bit
Raspberry Pi OS Lite image with Birdbox included. The host needs internet access and
several gigabytes of free disk space.

### Build with GitHub Actions

Add a repository or environment Actions secret named `BIRDBOX_WIFI_PASSWORD`, then
open **Actions → Build Birdbox image → Run workflow**. Enter the two-letter Wi-Fi
country code when prompted. On success, download the `birdbox-image-<run number>`
artifact from that workflow run; it contains the compressed image and `SHA256SUMS`.
Artifacts are retained for 30 days. The Wi-Fi password is embedded in the resulting
image, so anyone who can download the artifact can recover it.

### Build locally

Set the Wi-Fi regulatory country code for the location where the Pi will operate,
then run:

```bash
WIFI_COUNTRY=GB ./build-image.sh
```

By default the image contains:

- SSID: `Birdbox`
- Wi-Fi password: `bluetits`
- Web UI: `http://192.168.4.1:5000`

The password is fixed in the image and shared by every unit built with the same
settings. `bluetits` is eight characters, meeting WPA-PSK's minimum. To customize the
image at build time:

```bash
WIFI_COUNTRY=GB \
  BIRDBOX_SSID='MyBirdbox' \
  BIRDBOX_WIFI_PASSWORD='choose-a-password' \
  BIRDBOX_PORT=5000 \
  ./build-image.sh
```

`BIRDBOX_WIFI_PASSWORD` must contain 8-63 printable characters. `BIRDBOX_SSID` can
contain 1-32 characters. `WIFI_COUNTRY` is required and must be a two-letter
uppercase ISO country code.

The build defaults to a pinned pi-gen commit for repeatable builds. To deliberately
move to another pi-gen release, override it and record the selected ref:

```bash
WIFI_COUNTRY=GB PI_GEN_REF=<pi-gen-commit-or-tag> ./build-image.sh
```

The compressed image and its SHA-256 checksum are written to `dist/`. Verify the
image before sharing it:

```bash
cd dist
sha256sum --check SHA256SUMS
```

Flash the `.img.xz` file to a micro-SD card with Raspberry Pi Imager or another
image-writing tool. Insert the card and power on the Pi. Connect a phone or computer
to the `Birdbox` Wi-Fi network and open `http://192.168.4.1:5000`.

On first boot, Raspberry Pi OS displays its account setup screen. Create a local
username and password there. SSH is disabled, so this account is for local
maintenance and does not provide remote shell access.

## Camera and diagnostics

Press **Enable camera preview** to start the camera. The button reports an error if
the camera or camera software is unavailable. The stream uses 640x360 JPEG frames at
about 10 frames per second. Preview automatically disables after 60 seconds, and
disabling it manually also stops the camera.

The local account lets you inspect service status and logs on the Pi. For example:

```bash
sudo systemctl status birdbox birdbox-wifi
sudo journalctl -u birdbox -n 100 --no-pager
```

If preview reports that the camera is unavailable, check the camera ribbon and
test the camera with `rpicam-hello --timeout 1000` from a development image.
