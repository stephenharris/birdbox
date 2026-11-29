#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
WIFI_COUNTRY="${WIFI_COUNTRY:-}"
SSID="${BIRDBOX_SSID:-Birdbox}"
WIFI_PASSWORD="${BIRDBOX_WIFI_PASSWORD:-bluetits}"
WEB_PORT="${BIRDBOX_PORT:-5000}"
PI_GEN_REF="${PI_GEN_REF:-6e3ff62bfd9c690a6a3d1d7de259d5e0af40cb78}"
BUILD_ROOT="${BIRDBOX_BUILD_ROOT:-$ROOT_DIR/.build}"

if [[ ! "$WIFI_COUNTRY" =~ ^[A-Z]{2}$ ]]; then
  echo "Set WIFI_COUNTRY to the two-letter uppercase ISO country code for the device location (for example, GB)." >&2
  exit 1
fi

if [[ ${#SSID} -lt 1 || ${#SSID} -gt 32 || "$SSID" == *$'\n'* ]]; then
  echo "BIRDBOX_SSID must contain 1 to 32 characters on one line." >&2
  exit 1
fi

if [[ ! "$WIFI_PASSWORD" =~ ^[[:print:]]{8,63}$ ]]; then
  echo "BIRDBOX_WIFI_PASSWORD must be 8 to 63 printable characters." >&2
  exit 1
fi

if [[ ! "$WEB_PORT" =~ ^[0-9]+$ ]] || (( WEB_PORT < 1 || WEB_PORT > 65535 )); then
  echo "BIRDBOX_PORT must be a valid TCP port (1-65535)." >&2
  exit 1
fi

for command in docker git; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "Required build tool not found: $command" >&2
    exit 1
  fi
done

if ! docker info >/dev/null 2>&1; then
  echo "Docker is installed but its daemon is unavailable or inaccessible." >&2
  echo "Start Docker and ensure your user can access the Docker daemon, then retry." >&2
  exit 1
fi

mkdir -p "$BUILD_ROOT"
WORK_DIR="$(mktemp -d "$BUILD_ROOT/pi-gen.XXXXXX")"
BUILD_SUCCEEDED=0
cleanup() {
  if [[ "$BUILD_SUCCEEDED" == 1 ]]; then
    rm -rf -- "$WORK_DIR"
  else
    echo "Image build workspace retained at $WORK_DIR for troubleshooting." >&2
  fi
}
trap cleanup EXIT

PI_GEN_DIR="$WORK_DIR/pi-gen"
git clone https://github.com/RPi-Distro/pi-gen.git "$PI_GEN_DIR"
git -C "$PI_GEN_DIR" checkout --detach "$PI_GEN_REF"

STAGE_DIR="$PI_GEN_DIR/stage2/99-birdbox"
mkdir -p "$STAGE_DIR/files/templates"
install -m 0644 "$ROOT_DIR/app.py" "$ROOT_DIR/camera.py" "$STAGE_DIR/files/"
install -m 0644 "$ROOT_DIR/templates/index.html" "$ROOT_DIR/templates/gallery.html" \
  "$ROOT_DIR/templates/video_gallery.html" "$STAGE_DIR/files/templates/"
install -m 0644 "$ROOT_DIR/image/birdbox.service" \
  "$ROOT_DIR/image/birdbox-wifi.service" "$STAGE_DIR/files/"
install -m 0755 "$ROOT_DIR/image/birdbox-wifi" "$STAGE_DIR/files/"
install -m 0755 "$ROOT_DIR/image/00-run.sh" "$STAGE_DIR/"
install -m 0644 "$ROOT_DIR/image/00-packages" "$STAGE_DIR/"

printf 'SSID=%q\nWIFI_PASSWORD=%q\n' "$SSID" "$WIFI_PASSWORD" \
  > "$STAGE_DIR/files/birdbox-ap.conf"
printf 'BIRDBOX_PORT=%s\n' "$WEB_PORT" \
  > "$STAGE_DIR/files/birdbox-web.env"

cat > "$PI_GEN_DIR/config" <<EOF
IMG_NAME='birdbox'
STAGE_LIST='stage0 stage1 stage2'
DEPLOY_COMPRESSION='xz'
COMPRESSION_LEVEL=6
ENABLE_SSH=0
ENABLE_CLOUD_INIT=0
FIRST_USER_NAME='birdbox'
WPA_COUNTRY='$WIFI_COUNTRY'
EOF

(
  cd "$PI_GEN_DIR"
  ./build-docker.sh
)

shopt -s nullglob
images=("$PI_GEN_DIR"/deploy/*.img.xz)
if (( ${#images[@]} == 0 )); then
  echo "pi-gen completed but did not produce a compressed .img.xz image." >&2
  exit 1
fi

mkdir -p "$ROOT_DIR/dist"
for image in "${images[@]}"; do
  install -m 0644 "$image" "$ROOT_DIR/dist/"
done
(
  cd "$ROOT_DIR/dist"
  image_names=()
  for image in "${images[@]}"; do
    image_names+=("$(basename "$image")")
  done
  sha256sum "${image_names[@]}" > SHA256SUMS
)

BUILD_SUCCEEDED=1
printf 'Image ready in %s/dist\n' "$ROOT_DIR"
