# -*- coding: utf-8 -*-
"""Shakal Camera — графический интерфейс.

Запуск: python shakal_gui.py (или pythonw shakal_gui.py без консоли).
"""

import json
import os
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pyvirtualcam
from dotenv import load_dotenv

try:
    import tkinter as tk
    from tkinter import ttk, messagebox
except Exception as exc:  # pragma: no cover
    raise SystemExit("Tkinter недоступен: " + str(exc))

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
ENV_PATH = HERE / ".env"

load_dotenv(ENV_PATH)

DEFAULTS = {
    "source_mode": "RTSP-поток",
    "rtsp_url": os.getenv("RTSP_URL", ""),
    "camera_index": 0,
    "width": 640,
    "height": 360,
    "pixel_w": 120,
    "pixel_h": 68,
    "jpeg_quality": 8,
    "color_levels": 6,
    "contrast": 1.4,
    "target_fps": 12,
    "backend": "unitycapture",
}


def load_config():
    data = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    return data


def save_config(data):
    try:
        CONFIG_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


class ShakalApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Шакал-камера")
        self.root.geometry("560x720")
        self.root.resizable(False, False)

        self.cfg = load_config()
        self.running = False
        self.worker = None
        self.stop_event = threading.Event()

        self._build_ui()
        self._load_into_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- UI ----------

    def _build_ui(self):
        pad = {"padx": 10, "pady": 5}

        # Источник
        src = ttk.LabelFrame(self.root, text="Источник видео")
        src.pack(fill="x", **pad)

        ttk.Label(src, text="Режим:").grid(row=0, column=0, sticky="w", padx=5, pady=5)
        self.source_mode = tk.StringVar()
        self.source_combo = ttk.Combobox(
            src,
            textvariable=self.source_mode,
            values=["RTSP-поток"] + [f"Веб-камера {i}" for i in range(6)],
            state="readonly",
            width=24,
        )
        self.source_combo.grid(row=0, column=1, sticky="w", padx=5, pady=5)
        self.source_combo.bind("<<ComboboxSelected>>", self._on_source_change)

        ttk.Label(src, text="RTSP URL:").grid(row=1, column=0, sticky="w", padx=5, pady=5)
        self.rtsp_var = tk.StringVar()
        self.rtsp_entry = ttk.Entry(src, textvariable=self.rtsp_var, width=46)
        self.rtsp_entry.grid(row=1, column=1, columnspan=2, sticky="w", padx=5, pady=5)

        # Настройки виртуальной камеры
        vc = ttk.LabelFrame(self.root, text="Виртуальная камера")
        vc.pack(fill="x", **pad)

        ttk.Label(vc, text="Разрешение:").grid(row=0, column=0, sticky="w", padx=5, pady=5)
        self.res_var = tk.StringVar()
        self.res_combo = ttk.Combobox(
            vc,
            textvariable=self.res_var,
            values=["640x360", "640x480", "800x600", "1280x720", "1920x1080"],
            state="readonly",
            width=14,
        )
        self.res_combo.grid(row=0, column=1, sticky="w", padx=5, pady=5)

        ttk.Label(vc, text="Бэкенд:").grid(row=0, column=2, sticky="w", padx=5, pady=5)
        self.backend_var = tk.StringVar()
        self.backend_combo = ttk.Combobox(
            vc,
            textvariable=self.backend_var,
            values=["unitycapture", "obs"],
            state="readonly",
            width=14,
        )
        self.backend_combo.grid(row=0, column=3, sticky="w", padx=5, pady=5)

        # Пиксельный эффект
        eff = ttk.LabelFrame(self.root, text="Пиксельный эффект")
        eff.pack(fill="x", **pad)

        self.pixel_w = tk.IntVar()
        self.pixel_h = tk.IntVar()
        self.jpeg_q = tk.IntVar()
        self.color_levels = tk.IntVar()
        self.contrast = tk.DoubleVar()
        self.target_fps = tk.IntVar()

        rows = [
            ("Ширина пикселя (px)", self.pixel_w, 40, 320),
            ("Высота пикселя (px)", self.pixel_h, 24, 180),
            ("Качество JPEG", self.jpeg_q, 1, 30),
            ("Уровни цвета", self.color_levels, 2, 16),
            ("Контраст x10", self.contrast, 10, 30),
            ("FPS", self.target_fps, 1, 30),
        ]
        for i, (label, var, lo, hi) in enumerate(rows):
            ttk.Label(eff, text=label).grid(row=i, column=0, sticky="w", padx=5, pady=3)
            if isinstance(var, tk.DoubleVar):
                scale = ttk.Scale(eff, from_=lo / 10.0, to=hi / 10.0, variable=var, orient="horizontal", length=260)
            else:
                scale = ttk.Scale(eff, from_=lo, to=hi, variable=var, orient="horizontal", length=260)
            scale.grid(row=i, column=1, sticky="w", padx=5, pady=3)
            val = ttk.Label(eff, textvariable=var, width=6)
            val.grid(row=i, column=2, sticky="w", padx=5, pady=3)

        # Кнопки
        btns = ttk.Frame(self.root)
        btns.pack(fill="x", **pad)
        self.start_btn = ttk.Button(btns, text="Старт", command=self.start)
        self.start_btn.pack(side="left", padx=5)
        self.stop_btn = ttk.Button(btns, text="Стоп", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=5)

        # Строка статуса
        self.status_var = tk.StringVar(value="Готово")
        status = ttk.Label(self.root, textvariable=self.status_var, relief="sunken", anchor="w")
        status.pack(fill="x", side="bottom", ipady=4, padx=10, pady=10)

    def _load_into_ui(self):
        c = self.cfg
        self.source_mode.set(c.get("source_mode", "RTSP-поток"))
        self.rtsp_var.set(c.get("rtsp_url", ""))
        self.res_var.set(f"{c.get('width', 640)}x{c.get('height', 360)}")
        self.backend_var.set(c.get("backend", "unitycapture"))
        self.pixel_w.set(c.get("pixel_w", 120))
        self.pixel_h.set(c.get("pixel_h", 68))
        self.jpeg_q.set(c.get("jpeg_quality", 8))
        self.color_levels.set(c.get("color_levels", 6))
        self.contrast.set(c.get("contrast", 1.4))
        self.target_fps.set(c.get("target_fps", 12))
        self._on_source_change()

    def _on_source_change(self, event=None):
        mode = self.source_mode.get()
        if mode == "RTSP-поток":
            self.rtsp_entry.configure(state="normal")
        else:
            self.rtsp_entry.configure(state="disabled")

    def _collect_config(self):
        w, h = self.res_var.get().split("x")
        mode = self.source_mode.get()
        camera_index = 0
        if mode != "RTSP-поток":
            try:
                camera_index = int(mode.split()[-1])
            except ValueError:
                camera_index = 0
        data = {
            "source_mode": mode,
            "rtsp_url": self.rtsp_var.get().strip(),
            "camera_index": camera_index,
            "width": int(w),
            "height": int(h),
            "pixel_w": int(self.pixel_w.get()),
            "pixel_h": int(self.pixel_h.get()),
            "jpeg_quality": int(self.jpeg_q.get()),
            "color_levels": int(self.color_levels.get()),
            "contrast": float(self.contrast.get()),
            "target_fps": int(self.target_fps.get()),
            "backend": self.backend_var.get(),
        }
        return data

    def _set_status(self, msg):
        self.root.after(0, lambda: self.status_var.set(msg))

    # ---------- processing ----------

    def start(self):
        if self.running:
            return
        cfg = self._collect_config()
        if cfg["source_mode"] == "RTSP-поток" and not cfg["rtsp_url"]:
            messagebox.showwarning("Шакал-камера", "Укажите RTSP URL камеры.")
            return
        save_config(cfg)
        self.cfg = cfg
        self.stop_event.clear()
        self.running = True
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._set_status("Запуск...")
        self.worker = threading.Thread(target=self._run, args=(cfg,), daemon=True)
        self.worker.start()

    def stop(self):
        if not self.running:
            return
        self.stop_event.set()
        self._set_status("Остановка...")

    def _run(self, cfg):
        try:
            self._pipeline(cfg)
        except Exception as exc:
            self._set_status(f"Ошибка: {exc}")
        finally:
            self.running = False
            self.root.after(0, lambda: self.start_btn.configure(state="normal"))
            self.root.after(0, lambda: self.stop_btn.configure(state="disabled"))

    def _pipeline(self, cfg):
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
            "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay"
        )

        # Открытие источника
        if cfg["source_mode"] == "RTSP-поток":
            cap = cv2.VideoCapture(cfg["rtsp_url"], cv2.CAP_FFMPEG)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        else:
            cap = cv2.VideoCapture(cfg["camera_index"])

        if not cap.isOpened():
            raise RuntimeError("Не удалось открыть источник видео")

        width = cfg["width"]
        height = cfg["height"]
        frame_delay = 1.0 / max(1, cfg["target_fps"])

        self._set_status(f"Открытие виртуальной камеры ({cfg['backend']})...")
        with pyvirtualcam.Camera(
            width=width, height=height, fps=30, backend=cfg["backend"]
        ) as cam:
            self._set_status(f"Запущено: {cam.device} ({width}x{height})")
            reader_thread = None
            latest = {"frame": None, "ret": False, "lock": threading.Lock(), "running": True}

            if cfg["source_mode"] == "RTSP-поток":
                def _update():
                    while latest["running"] and not self.stop_event.is_set():
                        ret, frame = cap.read()
                        if ret:
                            with latest["lock"]:
                                latest["ret"] = ret
                                latest["frame"] = frame
                        else:
                            time.sleep(0.01)

                reader_thread = threading.Thread(target=_update, daemon=True)
                reader_thread.start()

            while not self.stop_event.is_set():
                start = time.time()

                if cfg["source_mode"] == "RTSP-поток":
                    with latest["lock"]:
                        ret = latest["ret"]
                        frame = latest["frame"].copy() if latest["frame"] is not None else None
                else:
                    ret, frame = cap.read()

                if ret and frame is not None:
                    bad = self._shakalize(frame, cfg, width, height)
                    rgb = cv2.cvtColor(bad, cv2.COLOR_BGR2RGB)
                    cam.send(rgb)

                elapsed = time.time() - start
                if elapsed < frame_delay:
                    time.sleep(frame_delay - elapsed)

            latest["running"] = False
            if reader_thread is not None:
                reader_thread.join(timeout=2)

        cap.release()
        self._set_status("Остановлено")

    def _shakalize(self, frame, cfg, out_w, out_h):
        small = cv2.resize(
            frame, (cfg["pixel_w"], cfg["pixel_h"]), interpolation=cv2.INTER_LINEAR
        )
        _, enc = cv2.imencode(
            ".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), cfg["jpeg_quality"]]
        )
        compressed = cv2.imdecode(enc, 1)
        div = max(1, 256 // cfg["color_levels"])
        posterized = (compressed // div) * div
        fried = cv2.convertScaleAbs(posterized, alpha=cfg["contrast"], beta=-15)
        return cv2.resize(fried, (out_w, out_h), interpolation=cv2.INTER_NEAREST)

    def _on_close(self):
        if self.running:
            self.stop_event.set()
            if self.worker is not None:
                self.worker.join(timeout=3)
        self.root.destroy()


def main():
    root = tk.Tk()
    app = ShakalApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
