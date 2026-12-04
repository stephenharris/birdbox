import logging
import os
import time

from flask import Flask, Response, jsonify, render_template, send_from_directory
from werkzeug.exceptions import HTTPException

from camera import (
    CameraUnavailableError,
    CameraService,
    CaptureModeConflictError,
)


WEB_PORT = int(os.environ.get("BIRDBOX_PORT", "5000"))
LOG_LEVEL = getattr(
    logging,
    os.environ.get("BIRDBOX_LOG_LEVEL", "DEBUG").upper(),
    logging.DEBUG,
)
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
app = Flask(__name__)
app.logger.setLevel(LOG_LEVEL)
logging.getLogger("camera").setLevel(LOG_LEVEL)
PHOTO_DIRECTORY = os.environ.get(
    "BIRDBOX_PHOTO_DIR", os.path.join(app.instance_path, "photos")
)
VIDEO_DIRECTORY = os.environ.get(
    "BIRDBOX_VIDEO_DIR",
    os.path.join(os.path.dirname(PHOTO_DIRECTORY), "videos"),
)
camera = CameraService(PHOTO_DIRECTORY, VIDEO_DIRECTORY)


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    if isinstance(error, HTTPException):
        return error
    app.logger.exception("Unhandled application error")
    return jsonify({"error": "Internal server error"}), 500


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/gallery")
@app.get("/gallery/photos")
def gallery():
    return render_template("gallery.html")


@app.get("/gallery/videos")
def video_gallery():
    return render_template("video_gallery.html")


@app.get("/api/camera/status")
def camera_status():
    return jsonify(camera.status())


@app.post("/api/camera/enable")
def enable_camera():
    try:
        camera.start()
        return jsonify(camera.status())
    except CameraUnavailableError as exc:
        app.logger.warning("Could not start camera: %s", exc)
        return jsonify(camera.status(error=str(exc))), 503
    except Exception as exc:
        app.logger.exception("Could not start camera")
        return jsonify(camera.status(error=f"Could not start camera: {exc}")), 503


@app.post("/api/camera/disable")
def disable_camera():
    camera.stop_preview()
    return jsonify(camera.status())


@app.post("/api/photos/enable")
def enable_photo_capture():
    try:
        camera.enable_photo_capture()
        return jsonify(camera.status())
    except CameraUnavailableError as exc:
        app.logger.warning("Could not enable photo capture: %s", exc)
        return jsonify(camera.status(error=str(exc))), 503
    except CaptureModeConflictError as exc:
        app.logger.warning("Could not enable photo capture: %s", exc)
        return jsonify(camera.status(error=str(exc))), 409
    except OSError as exc:
        app.logger.exception("Could not enable photo capture")
        return jsonify(camera.status(error=f"Could not enable photo capture: {exc}")), 503


@app.post("/api/photos/disable")
def disable_photo_capture():
    camera.disable_photo_capture()
    return jsonify(camera.status())


@app.post("/api/videos/enable")
def enable_video_capture():
    try:
        camera.enable_video_capture()
        return jsonify(camera.status())
    except CameraUnavailableError as exc:
        app.logger.warning("Could not enable video capture: %s", exc)
        return jsonify(camera.status(error=str(exc))), 503
    except CaptureModeConflictError as exc:
        app.logger.warning("Could not enable video capture: %s", exc)
        return jsonify(camera.status(error=str(exc))), 409
    except OSError as exc:
        app.logger.exception("Could not enable video capture")
        return jsonify(camera.status(error=f"Could not enable video capture: {exc}")), 503


@app.post("/api/videos/disable")
def disable_video_capture():
    camera.disable_video_capture()
    return jsonify(camera.status())


@app.get("/api/photos")
def list_photos():
    try:
        return jsonify({"photos": camera.list_photos()})
    except OSError as exc:
        app.logger.exception("Could not list photos")
        return jsonify({"error": f"Could not list photos: {exc}"}), 500


@app.get("/photos/<filename>")
def get_photo(filename):
    if camera.photo_path(filename) is None:
        return jsonify({"error": "Photo not found"}), 404
    return send_from_directory(PHOTO_DIRECTORY, filename, mimetype="image/jpeg")


@app.get("/api/videos")
def list_videos():
    try:
        return jsonify({"videos": camera.list_videos()})
    except OSError as exc:
        app.logger.exception("Could not list videos")
        return jsonify({"error": f"Could not list videos: {exc}"}), 500


@app.get("/videos/<filename>")
def get_video(filename):
    if camera.video_path(filename) is None:
        return jsonify({"error": "Video not found"}), 404
    return send_from_directory(VIDEO_DIRECTORY, filename, mimetype="video/mp4")


@app.get("/stream")
def stream():
    if not camera.preview_enabled:
        return jsonify({"error": "Camera preview is not enabled"}), 409

    def frames():
        while camera.preview_enabled:
            try:
                frame = camera.capture_jpeg()
            except CameraUnavailableError as exc:
                app.logger.warning("Camera stream stopped: %s", exc)
                camera.stop_preview()
                break
            except Exception:
                app.logger.exception("Could not capture camera stream frame")
                camera.stop_preview()
                break

            yield (
                b"--birdbox-frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(len(frame)).encode("ascii") + b"\r\n\r\n"
                + frame
                + b"\r\n"
            )
            time.sleep(0.1)

    return Response(
        frames(),
        mimetype="multipart/x-mixed-replace; boundary=birdbox-frame",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "X-Accel-Buffering": "no",
        },
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=WEB_PORT, threaded=True)
