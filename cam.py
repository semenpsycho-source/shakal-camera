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
PIXEL_W, PIXEL_H = 120, 68   # Чем меньше цифры, тем крупнее пиксели (попробуйте 80x45 для хардкора)
JPEG_QUALITY = 8             # Качество сжатия JPEG от 1 до 100 (ниже = больше артефактов и квадратов)
COLOR_LEVELS = 6             # Количество оттенков на канал (меньше = эффект 8-битного GIF / постеризации)
CONTRAST = 1.4               # Пережаренный контраст (1.0 = норма)
TARGET_FPS = 12              # Искусственное ограничение кадров в секунду (ниже = больше слайд-шоу)
# =============================


class FreshFrameReader:
    def __init__(self, url):
        self.cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.ret, self.frame = self.cap.read()
        self.lock = threading.Lock()
        self.running = True
        threading.Thread(target=self._update, daemon=True).start()

    def _update(self):
        while self.running:
            ret, frame = self.cap.read()
            if ret:
                with self.lock:
                    self.ret = ret
                    self.frame = frame
            else:
                time.sleep(0.01)

    def read(self):
        with self.lock:
            return self.ret, self.frame.copy() if self.frame is not None else None


def shakalize(frame, out_w, out_h):
    # 1. Сжимаем в крошечное разрешение и растягиваем обратно без сглаживания (пикселизация)
    small = cv2.resize(frame, (PIXEL_W, PIXEL_H), interpolation=cv2.INTER_LINEAR)

    # 2. Жесткое JPEG-пережатие (настоящие квадратные артефакты)
    _, enc = cv2.imencode('.jpg', small, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
    compressed = cv2.imdecode(enc, 1)

    # 3. Урезание цветовой палитры (постеризация) и выкручивание контраста
    div = 256 // COLOR_LEVELS
    posterized = (compressed // div) * div
    fried = cv2.convertScaleAbs(posterized, alpha=CONTRAST, beta=-15)

    # 4. Растягиваем обратно грубыми пикселями
    return cv2.resize(fried, (out_w, out_h), interpolation=cv2.INTER_NEAREST)


def main():
    reader = FreshFrameReader(RTSP_URL)
    width = int(reader.cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 640
    height = int(reader.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 360
    frame_delay = 1.0 / TARGET_FPS

    with pyvirtualcam.Camera(width=width, height=height, fps=30, backend="unitycapture") as cam:
        print(f"ШАКАЛ-КАМЕРА ЗАПУЩЕНА: {cam.device} ({width}x{height})")
        while True:
            start = time.time()
            ret, frame = reader.read()
            if ret and frame is not None:
                bad_frame = shakalize(frame, width, height)
                frame_rgb = cv2.cvtColor(bad_frame, cv2.COLOR_BGR2RGB)
                cam.send(frame_rgb)

            elapsed = time.time() - start
            if elapsed < frame_delay:
                time.sleep(frame_delay - elapsed)


if __name__ == "__main__":
    main()
