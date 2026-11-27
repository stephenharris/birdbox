import os
import time

from flask import Flask, Response, jsonify, render_template

from camera import CameraUnavailableError, CameraService


WEB_PORT = int(os.environ.get("BIRDBOX_PORT", "5000"))

app = Flask(__name__)
camera = CameraService()


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/camera/status")
def camera_status():
    return jsonify(camera.status())


@app.post("/api/camera/enable")
def enable_camera():
    try:
        camera.start()
        return jsonify(camera.status())
    except CameraUnavailableError as exc:
        return jsonify(camera.status(error=str(exc))), 503
    except Exception as exc:
        return jsonify(camera.status(error=f"Could not start camera: {exc}")), 503


@app.post("/api/camera/disable")
def disable_camera():
    camera.stop()
    return jsonify(camera.status())


@app.get("/stream")
def stream():
    if not camera.is_running:
        return jsonify({"error": "Camera preview is not enabled"}), 409

    def frames():
        while camera.is_running:
            try:
                frame = camera.capture_jpeg()
            except CameraUnavailableError as exc:
                app.logger.warning("Camera stream stopped: %s", exc)
                camera.stop()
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
