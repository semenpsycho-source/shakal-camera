import os
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

# .env лежит рядом со скриптом; RTSP_URL — адрес камеры с логином и паролем.
load_dotenv(Path(__file__).with_name(".env"))

RTSP_URL = os.getenv("RTSP_URL", "").strip()
if not RTSP_URL:
    raise SystemExit(
        "Не задана переменная RTSP_URL. Скопируйте .env.example в .env "
        "и укажите адрес вашей RTSP-камеры."
    )

os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay"
import cv2
import numpy as np
import pyvirtualcam

# === НАСТРОЙКИ ШАКАЛИЗАЦИИ ===
PIXEL_W, PIXEL_H = 120, 68
JPEG_QUALITY = 8
COLOR_LEVELS = 6
CONTRAST = 1.4
TARGET_FPS = 12
# =============================


def shakalize(frame, out_w, out_h):
    small = cv2.resize(frame, (PIXEL_W, PIXEL_H), interpolation=cv2.INTER_LINEAR)
    _, enc = cv2.imencode('.jpg', small, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
    compressed = cv2.imdecode(enc, 1)
    div = 256 // COLOR_LEVELS
    posterized = (compressed // div) * div
    fried = cv2.convertScaleAbs(posterized, alpha=CONTRAST, beta=-15)
    return cv2.resize(fried, (out_w, out_h), interpolation=cv2.INTER_NEAREST)


def main():
    url = RTSP_URL
    width = 640
    height = 360
    frame_delay = 1.0 / TARGET_FPS

    cap = None
    latest = {
        "frame": None,
        "ret": False,
        "lock": threading.Lock(),
        "running": True,
        "connected": False,
        "error_logged": False,
        "last_ok": 0.0,
    }
    reader_thread = [None]

    def _open_cap():
        nonlocal cap
        try:
            if cap is not None:
                cap.release()
        except Exception:
            pass
        new_cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
        try:
            new_cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            new_cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000)
            new_cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000)
        except Exception:
            pass
        if not new_cap.isOpened():
            return None
        w = int(new_cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or width
        h = int(new_cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or height
        return new_cap, w, h

    def _start_reader(c):
        latest["running"] = True
        latest["connected"] = True
        latest["ret"] = False
        latest["frame"] = None
        latest["error_logged"] = False
        latest["last_ok"] = time.time()

        def _update():
            while latest["running"]:
                try:
                    r, f = c.read()
                except Exception:
                    r, f = False, None
                if r and f is not None:
                    with latest["lock"]:
                        latest["ret"] = True
                        latest["frame"] = f
                        latest["last_ok"] = time.time()
                else:
                    if not latest["error_logged"]:
                        print("RTSP: обрыв потока, переподключение...")
                        latest["error_logged"] = True
                    latest["connected"] = False
                    latest["running"] = False
                    break
                time.sleep(0.001)

        t = threading.Thread(target=_update, daemon=True)
        t.start()
        reader_thread[0] = t

    opened = _open_cap()
    if opened is None:
        print("RTSP: не удалось открыть поток, повтор...")
    else:
        cap, width, height = opened
        _start_reader(cap)
        print(f"Подключено: {width}x{height}")

    with pyvirtualcam.Camera(width=width, height=height, fps=30, backend="unitycapture") as cam:
        print(f"ШАКАЛ-КАМЕРА ЗАПУЩЕНА: {cam.device} ({width}x{height})")
        last_reconnect = time.time()
        while True:
            start = time.time()

            if not latest["connected"]:
                if time.time() - last_reconnect < 2.5:
                    print("Переподключение…", end="\r")
                    time.sleep(0.1)
                    continue
                last_reconnect = time.time()
                print("Переподключение…")
                try:
                    if cap is not None:
                        cap.release()
                except Exception:
                    pass
                opened = _open_cap()
                if opened is None:
                    if not latest["error_logged"]:
                        print("RTSP: не удалось подключиться, повтор через 3 сек")
                        latest["error_logged"] = True
                    continue
                cap, width, height = opened
                latest["error_logged"] = False
                _start_reader(cap)
                print("RTSP: поток восстановлен")
                continue

            if time.time() - latest["last_ok"] > 5.0:
                if not latest["error_logged"]:
                    print("RTSP: таймаут кадров, переподключение...")
                    latest["error_logged"] = True
                latest["connected"] = False
                latest["running"] = False
                if reader_thread[0] is not None:
                    reader_thread[0].join(timeout=2)
                continue

            with latest["lock"]:
                ret = latest["ret"]
                frame = latest["frame"].copy() if latest["frame"] is not None else None

            if ret and frame is not None:
                bad_frame = shakalize(frame, width, height)
                frame_rgb = cv2.cvtColor(bad_frame, cv2.COLOR_BGR2RGB)
                cam.send(frame_rgb)

            elapsed = time.time() - start
            if elapsed < frame_delay:
                time.sleep(frame_delay - elapsed)


if __name__ == "__main__":
    main()
