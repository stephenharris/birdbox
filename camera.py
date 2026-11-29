import io
import logging
import os
import re
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone


logger = logging.getLogger(__name__)
PREVIEW_TIMEOUT_SECONDS = 60
PHOTO_COOLDOWN_SECONDS = 60
MOTION_SCAN_INTERVAL_SECONDS = 0.25
MOTION_PIXEL_DELTA = 25
MOTION_CHANGED_FRACTION = 0.005
PHOTO_FILENAME_PATTERN = re.compile(r"^\d{8}T\d{12}Z-[0-9a-f]{32}\.jpg$")


class CameraUnavailableError(RuntimeError):
    pass


class CameraService:
    def __init__(self, photo_directory):
        self._camera = None
        self._lock = threading.RLock()
        self._error = None
        self._running = False
        self._preview_enabled = False
        self._timeout_timer = None
        self._timeout_generation = 0
        self._photo_directory = photo_directory
        self._photo_capture_enabled = False
        self._motion_thread = None
        self._motion_stop_event = None
        self._last_photo_at = 0

    @property
    def is_running(self):
        with self._lock:
            return self._running

    @property
    def preview_enabled(self):
        with self._lock:
            return self._preview_enabled

    def status(self, error=None):
        with self._lock:
            if error is not None:
                self._error = error
            return {
                "running": self._running,
                "preview_enabled": self._preview_enabled,
                "photo_capture_enabled": self._photo_capture_enabled,
                "available": self._camera is not None,
                "error": self._error,
            }

    def _ensure_camera_started_locked(self):
        if self._running:
            return

        try:
            from picamera2 import Picamera2
        except ImportError as exc:
            self._error = "Camera software is not installed"
            raise CameraUnavailableError(self._error) from exc

        camera = None
        try:
            camera = Picamera2()
            configuration = camera.create_video_configuration(
                main={"size": (640, 360), "format": "RGB888"},
                controls={"FrameDurationLimits": (83333, 83333)},
            )
            camera.configure(configuration)
            camera.start()
        except Exception as exc:
            if camera is not None:
                try:
                    camera.close()
                except Exception:
                    logger.exception("Could not close camera after startup failure")
            self._error = f"Camera unavailable: {exc}"
            raise CameraUnavailableError(self._error) from exc

        self._camera = camera
        self._running = True
        self._error = None

    def start(self):
        with self._lock:
            self._ensure_camera_started_locked()
            self._preview_enabled = True
            self._schedule_preview_timeout_locked()

    def _schedule_preview_timeout_locked(self):
        if self._timeout_timer is not None:
            self._timeout_timer.cancel()
        self._timeout_generation += 1
        timer = threading.Timer(
            PREVIEW_TIMEOUT_SECONDS,
            self._stop_preview_after_timeout,
            args=(self._timeout_generation,),
        )
        self._timeout_timer = timer
        timer.daemon = True
        timer.start()

    def _stop_preview_after_timeout(self, generation):
        with self._lock:
            if (
                self._timeout_timer is None
                or self._timeout_generation != generation
            ):
                return
            self._timeout_timer = None
            self._preview_enabled = False
            camera = self._take_camera_if_unused_locked()
        self._close_camera(camera)

    def enable_photo_capture(self):
        os.makedirs(self._photo_directory, exist_ok=True)
        with self._lock:
            self._ensure_camera_started_locked()
            if self._photo_capture_enabled:
                return

            stop_event = threading.Event()
            worker = threading.Thread(
                target=self._watch_for_motion,
                args=(stop_event,),
                name="birdbox-motion-capture",
                daemon=True,
            )
            self._photo_capture_enabled = True
            self._motion_stop_event = stop_event
            self._motion_thread = worker
            self._last_photo_at = 0
            try:
                worker.start()
            except RuntimeError as exc:
                self._photo_capture_enabled = False
                self._motion_stop_event = None
                self._motion_thread = None
                self._error = f"Could not start photo capture: {exc}"
                camera = self._take_camera_if_unused_locked()
                self._close_camera(camera)
                raise CameraUnavailableError(self._error) from exc
            self._error = None

    def disable_photo_capture(self):
        with self._lock:
            self._photo_capture_enabled = False
            stop_event = self._motion_stop_event
            worker = self._motion_thread
            self._motion_stop_event = None
            self._motion_thread = None
            if stop_event is not None:
                stop_event.set()

        if worker is not None and worker is not threading.current_thread():
            worker.join()

        with self._lock:
            camera = self._take_camera_if_unused_locked()
        self._close_camera(camera)

    def stop_preview(self):
        with self._lock:
            self._preview_enabled = False
            timer = self._timeout_timer
            self._timeout_timer = None
            self._timeout_generation += 1
            if timer is not None:
                timer.cancel()
            camera = self._take_camera_if_unused_locked()
        self._close_camera(camera)

    def stop(self):
        with self._lock:
            self._preview_enabled = False
            timer = self._timeout_timer
            self._timeout_timer = None
            self._timeout_generation += 1
            if timer is not None:
                timer.cancel()

            self._photo_capture_enabled = False
            stop_event = self._motion_stop_event
            worker = self._motion_thread
            self._motion_stop_event = None
            self._motion_thread = None
            if stop_event is not None:
                stop_event.set()

        if worker is not None and worker is not threading.current_thread():
            worker.join()

        with self._lock:
            camera = self._take_camera_if_unused_locked()
        self._close_camera(camera)

    def _take_camera_if_unused_locked(self):
        if self._preview_enabled or self._photo_capture_enabled or not self._running:
            return None
        camera = self._camera
        self._camera = None
        self._running = False
        return camera

    def _close_camera(self, camera):
        if camera is None:
            return
        try:
            camera.stop()
            camera.close()
        except Exception as exc:
            with self._lock:
                self._error = f"Could not stop camera cleanly: {exc}"
            logger.exception("Could not stop camera cleanly")

    def _capture_array(self):
        with self._lock:
            if not self._running or self._camera is None:
                raise CameraUnavailableError("Camera is not enabled")
            return self._camera.capture_array("main")

    def capture_jpeg(self):
        if not self.preview_enabled:
            raise CameraUnavailableError("Camera preview is not enabled")

        try:
            from PIL import Image

            image = Image.fromarray(self._capture_array())
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=70, optimize=False)
            return output.getvalue()
        except CameraUnavailableError:
            raise
        except Exception as exc:
            raise CameraUnavailableError(f"Could not capture camera frame: {exc}") from exc

    def _watch_for_motion(self, stop_event):
        previous = None
        try:
            from PIL import Image

            while not stop_event.wait(MOTION_SCAN_INTERVAL_SECONDS):
                with self._lock:
                    if (
                        not self._photo_capture_enabled
                        or self._motion_stop_event is not stop_event
                    ):
                        return

                frame = self._capture_array()
                sampled = (
                    Image.fromarray(frame)
                    .convert("L")
                    .resize((160, 90))
                    .tobytes()
                )
                if previous is not None:
                    changed_pixels = sum(
                        abs(current - prior) > MOTION_PIXEL_DELTA
                        for current, prior in zip(sampled, previous)
                    )
                    has_motion = (
                        changed_pixels / len(sampled) >= MOTION_CHANGED_FRACTION
                    )
                    if (
                        has_motion
                        and time.monotonic() - self._last_photo_at
                        >= PHOTO_COOLDOWN_SECONDS
                    ):
                        self._save_photo(frame)
                previous = sampled
        except Exception as exc:
            if not stop_event.is_set():
                logger.exception("Photo capture stopped unexpectedly")
                self._stop_photo_capture_after_error(exc, stop_event)

    def _save_photo(self, frame):
        from PIL import Image

        timestamp = datetime.now(timezone.utc)
        filename = f"{timestamp.strftime('%Y%m%dT%H%M%S%fZ')}-{uuid.uuid4().hex}.jpg"
        image = Image.fromarray(frame)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=90, optimize=True)

        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=self._photo_directory, suffix=".tmp", delete=False
            ) as photo_file:
                temp_path = photo_file.name
                photo_file.write(output.getvalue())
                photo_file.flush()
                os.fsync(photo_file.fileno())
            os.replace(temp_path, os.path.join(self._photo_directory, filename))
        except Exception:
            if temp_path is not None:
                try:
                    os.unlink(temp_path)
                except FileNotFoundError:
                    pass
            raise

        with self._lock:
            self._last_photo_at = time.monotonic()
        logger.info("Saved motion-triggered photo %s", filename)
        return filename

    def list_photos(self):
        photos = []
        try:
            with os.scandir(self._photo_directory) as entries:
                for entry in entries:
                    if not PHOTO_FILENAME_PATTERN.fullmatch(entry.name):
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    timestamp = datetime.strptime(
                        entry.name[:22], "%Y%m%dT%H%M%S%fZ"
                    ).replace(tzinfo=timezone.utc)
                    photos.append(
                        {
                            "filename": entry.name,
                            "taken_at": timestamp.isoformat(),
                        }
                    )
        except FileNotFoundError:
            return []
        return sorted(photos, key=lambda photo: photo["filename"], reverse=True)

    def photo_path(self, filename):
        if not PHOTO_FILENAME_PATTERN.fullmatch(filename):
            return None
        path = os.path.join(self._photo_directory, filename)
        if not os.path.isfile(path):
            return None
        return path

    def _stop_photo_capture_after_error(self, error, stop_event):
        with self._lock:
            if self._motion_stop_event is not stop_event:
                return
            self._photo_capture_enabled = False
            self._motion_stop_event = None
            self._motion_thread = None
            self._error = f"Photo capture stopped: {error}"
            camera = self._take_camera_if_unused_locked()
        self._close_camera(camera)
