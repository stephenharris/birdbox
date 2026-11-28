import io
import logging
import threading


logger = logging.getLogger(__name__)
PREVIEW_TIMEOUT_SECONDS = 60


class CameraUnavailableError(RuntimeError):
    pass


class CameraService:
    def __init__(self):
        self._camera = None
        self._lock = threading.RLock()
        self._error = None
        self._running = False
        self._timeout_timer = None
        self._timeout_generation = 0

    @property
    def is_running(self):
        with self._lock:
            return self._running

    def status(self, error=None):
        with self._lock:
            if error is not None:
                self._error = error
            return {
                "running": self._running,
                "available": self._camera is not None,
                "error": self._error,
            }

    def start(self):
        with self._lock:
            if self._running:
                self._error = None
                return

            try:
                from picamera2 import Picamera2
            except ImportError as exc:
                self._error = "Camera software is not installed"
                raise CameraUnavailableError(self._error) from exc

            try:
                camera = Picamera2()
                configuration = camera.create_video_configuration(
                    main={"size": (640, 360), "format": "RGB888"},
                    controls={"FrameDurationLimits": (83333, 83333)},
                )
                camera.configure(configuration)
                camera.start()
            except Exception as exc:
                self._error = f"Camera unavailable: {exc}"
                raise CameraUnavailableError(self._error) from exc

            self._camera = camera
            self._running = True
            self._error = None
            self._timeout_generation += 1
            timer = threading.Timer(
                PREVIEW_TIMEOUT_SECONDS,
                self._stop_after_timeout,
                args=(self._timeout_generation,),
            )
            self._timeout_timer = timer
            timer.daemon = True
            timer.start()

    def _stop_after_timeout(self, generation):
        with self._lock:
            if (
                self._timeout_timer is not None
                and self._timeout_generation == generation
            ):
                self.stop()

    def capture_jpeg(self):
        with self._lock:
            if not self._running or self._camera is None:
                raise CameraUnavailableError("Camera preview is not enabled")
            camera = self._camera

        try:
            from PIL import Image

            array = camera.capture_array("main")
            image = Image.fromarray(array)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=70, optimize=False)
            return output.getvalue()
        except Exception as exc:
            raise CameraUnavailableError(f"Could not capture camera frame: {exc}") from exc

    def stop(self):
        with self._lock:
            timer = self._timeout_timer
            self._timeout_timer = None
            self._timeout_generation += 1
            if timer is not None:
                timer.cancel()

            if not self._running:
                self._camera = None
                return

            camera = self._camera
            self._running = False
            self._camera = None
            self._error = None

        try:
            camera.stop()
            camera.close()
        except Exception as exc:
            with self._lock:
                self._error = f"Could not stop camera cleanly: {exc}"
            logger.exception("Could not stop camera cleanly")
