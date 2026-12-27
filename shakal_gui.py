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
    try:
        from PIL import Image, ImageTk
        _PIL_OK = True
    except Exception:
        _PIL_OK = False
    from tkinter import ttk, messagebox
except Exception as exc:  # pragma: no cover
    raise SystemExit("Tkinter недоступен: " + str(exc))

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
ENV_PATH = HERE / ".env"

load_dotenv(ENV_PATH)

DEFAULTS = {
    "connection_type": "rtsp" if os.getenv("RTSP_URL", "").strip() else "webcam",
    "rtsp_url": os.getenv("RTSP_URL", ""),
    "webcam_index": 0,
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
                # Миграция со старого формата (source_mode/camera_index).
                if "connection_type" not in loaded:
                    if loaded.get("source_mode", "").startswith("Веб-камера"):
                        data["connection_type"] = "webcam"
                        try:
                            data["webcam_index"] = int(str(loaded.get("source_mode", "")).split()[-1])
                        except ValueError:
                            pass
                    elif loaded.get("source_mode") == "RTSP-поток" or loaded.get("rtsp_url", "").strip():
                        data["connection_type"] = "rtsp"
                    else:
                        data["connection_type"] = "webcam"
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


def enumerate_cameras():
    """Возвращает список (index, name) доступных веб-камер."""
    result = []
    # Пытаемся получить реальные имена через DirectShow (pygrabber), если он есть.
    try:
        from pygrabber.dshow_graph import FilterGraph

        graph = FilterGraph()
        devices = graph.get_input_devices()
        for i, name in enumerate(devices):
            result.append((i, str(name).strip() or f"Камера {i}"))
        if result:
            return result
    except Exception:
        pass

    # Запасной вариант: пробуем индексы 0..9 через OpenCV.
    for i in range(10):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            # Не требуем успешный read(): камера может быть занята другим процессом,
            # но устройство всё равно показываем в списке.
            result.append((i, f"Камера {i}"))
        try:
            cap.release()
        except Exception:
            pass
    return result


class ShakalApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Шакал-камера")
        self.root.geometry("560x720")
        self.root.resizable(False, False)
        import os
        _icon_ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")
        _icon_png = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png")
        try:
            if os.path.exists(_icon_ico):
                self.root.iconbitmap(_icon_ico)
        except Exception:
            pass
        try:
            if os.path.exists(_icon_png) and _PIL_OK:
                from PIL import Image, ImageTk
                _img = Image.open(_icon_png)
                self._icon_photo = ImageTk.PhotoImage(_img)
                self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass

        self.cfg = load_config()
        self.running = False
        self.worker = None
        self.stop_event = threading.Event()
        self.cameras = []  # список (index, name)
        self.webcam_name_to_index = {}

        self.container = ttk.Frame(self.root)
        self._build_ui()
        self._load_into_ui()
        self._setup_background()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- UI ----------

    def _build_ui(self):
        pad = {"padx": 10, "pady": 5}

        # Источник: два блока рядом (колонки)
        src_frame = ttk.Frame(self.container)
        src_frame.pack(fill="x", **pad)

        # Левая колонка: Айпи-камера (RTSP)
        ip_col = ttk.LabelFrame(src_frame, text="Айпи-камера (RTSP)")
        ip_col.pack(side="left", fill="both", expand=True, padx=(0, 5))

        self.conn_type = tk.StringVar(value=self.cfg.get("connection_type", "rtsp"))
        self.rb_ip = ttk.Radiobutton(
            ip_col, text="Айпи-камера (RTSP)", variable=self.conn_type,
            value="rtsp", command=self._on_conn_change,
        )
        self.rb_ip.pack(anchor="w", padx=5, pady=(5, 2))

        ttk.Label(ip_col, text="RTSP-адрес:").pack(anchor="w", padx=5, pady=(2, 2))
        self.rtsp_var = tk.StringVar(value=self.cfg.get("rtsp_url", ""))
        self.rtsp_entry = ttk.Entry(ip_col, textvariable=self.rtsp_var, width=34)
        self.rtsp_entry.pack(fill="x", padx=5, pady=(0, 8))

        # Правая колонка: Веб-камера
        web_col = ttk.LabelFrame(src_frame, text="Веб-камера")
        web_col.pack(side="left", fill="both", expand=True, padx=(5, 0))

        self.rb_web = ttk.Radiobutton(
            web_col, text="Веб-камера", variable=self.conn_type,
            value="webcam", command=self._on_conn_change,
        )
        self.rb_web.pack(anchor="w", padx=5, pady=(5, 2))

        cam_row = ttk.Frame(web_col)
        cam_row.pack(fill="x", padx=5, pady=(2, 2))
        self.webcam_var = tk.StringVar()
        self.webcam_combo = ttk.Combobox(
            cam_row, textvariable=self.webcam_var, state="readonly", width=24,
        )
        self.webcam_combo.pack(side="left", fill="x", expand=True)
        self.refresh_btn = ttk.Button(cam_row, text="Обновить", command=self._refresh_cameras)
        self.refresh_btn.pack(side="left", padx=(5, 0))

        ttk.Label(web_col, text=" ").pack(pady=(0, 4))

        # Настройки виртуальной камеры
        vc = ttk.LabelFrame(self.container, text="Виртуальная камера")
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
        eff = ttk.LabelFrame(self.container, text="Пиксельный эффект")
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
        btns = ttk.Frame(self.container)
        btns.pack(fill="x", **pad)
        self.start_btn = ttk.Button(btns, text="Старт", command=self.start)
        self.start_btn.pack(side="left", padx=5)
        self.stop_btn = ttk.Button(btns, text="Стоп", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=5)

        # Строка статуса
        self.status_var = tk.StringVar(value="Готово")
        status = ttk.Label(self.container, textvariable=self.status_var, relief="sunken", anchor="w")
        status.pack(fill="x", side="bottom", ipady=4, padx=10, pady=10)

    def _setup_background(self):
        # Place container over a background image canvas
        try:
            if not _PIL_OK:
                self.container.pack(fill="both", expand=True)
                return
            import os
            bg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "background.jpg")
            if not os.path.exists(bg_path):
                # installed layout: assets next to script
                bg_path = os.path.join(os.getcwd(), "assets", "background.jpg")
            if not os.path.exists(bg_path):
                self.container.pack(fill="both", expand=True)
                return
            img = Image.open(bg_path).resize((560, 720), Image.LANCZOS)
            self._bg_photo = ImageTk.PhotoImage(img)
            canvas = tk.Canvas(self.root, width=560, height=720, highlightthickness=0)
            canvas.place(x=0, y=0, relwidth=1, relheight=1)
            canvas.create_image(0, 0, image=self._bg_photo, anchor="nw")
            # semi-transparent overlay for readability
            canvas.create_rectangle(0, 0, 560, 720, fill="#000000", stipple="gray50", outline="")
            self.container.place(relx=0.02, rely=0.02, relwidth=0.96, relheight=0.96)
        except Exception:
            try:
                self.container.pack(fill="both", expand=True)
            except Exception:
                pass

    def _load_into_ui(self):
        c = self.cfg
        self.conn_type.set(c.get("connection_type", "webcam" if not c.get("rtsp_url", "").strip() else "rtsp"))
        self.rtsp_var.set(c.get("rtsp_url", ""))
        self.res_var.set(f"{c.get('width', 640)}x{c.get('height', 360)}")
        self.backend_var.set(c.get("backend", "unitycapture"))
        self.pixel_w.set(c.get("pixel_w", 120))
        self.pixel_h.set(c.get("pixel_h", 68))
        self.jpeg_q.set(c.get("jpeg_quality", 8))
        self.color_levels.set(c.get("color_levels", 6))
        self.contrast.set(c.get("contrast", 1.4))
        self.target_fps.set(c.get("target_fps", 12))
        self._on_conn_change()
        # Запускаем поиск камер после отрисовки окна.
        self.root.after(200, self._refresh_cameras)

    def _on_conn_change(self):
        if self.conn_type.get() == "rtsp":
            self.rtsp_entry.configure(state="normal")
            self.webcam_combo.configure(state="disabled")
            self.refresh_btn.configure(state="disabled")
        else:
            self.rtsp_entry.configure(state="disabled")
            self.webcam_combo.configure(state="readonly")
            self.refresh_btn.configure(state="normal")

    def _refresh_cameras(self):
        self._set_status("Поиск веб-камер...")
        self.refresh_btn.configure(state="disabled")

        def worker():
            cams = enumerate_cameras()
            self.root.after(0, lambda: self._apply_cameras(cams))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_cameras(self, cams):
        self.cameras = cams
        self.webcam_name_to_index = {name: idx for idx, name in cams}
        names = [name for _, name in cams]
        self.webcam_combo["values"] = names
        if not names:
            self.webcam_var.set("")
            self._set_status("Веб-камеры не найдены.")
            self.refresh_btn.configure(state="disabled")
            return
        # Выбираем сохранённую камеру, если она есть, иначе первую.
        wanted = self.cfg.get("webcam_index", None)
        chosen_name = None
        for idx, name in cams:
            if wanted is not None and idx == wanted:
                chosen_name = name
                break
        if chosen_name is None:
            chosen_name = names[0]
        self.webcam_var.set(chosen_name)
        self._set_status("Готово")
        self.refresh_btn.configure(state="normal")
        self._on_conn_change()

    def _collect_config(self):
        w, h = self.res_var.get().split("x")
        conn = self.conn_type.get()
        selected_name = self.webcam_var.get()
        camera_index = self.webcam_name_to_index.get(selected_name, 0)
        data = {
            "connection_type": conn,
            "rtsp_url": self.rtsp_var.get().strip(),
            "webcam_index": camera_index,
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

    def _set_status(self, text):
        self.root.after(0, lambda: self.status_var.set(text))

    # ---------- processing ----------

    def start(self):
        if self.running:
            return
        cfg = self._collect_config()
        if cfg["connection_type"] == "rtsp" and not cfg["rtsp_url"]:
            messagebox.showwarning("Шакал-камера", "Укажите RTSP-адрес камеры.")
            return
        if cfg["connection_type"] == "webcam" and not self.cameras:
            messagebox.showwarning("Шакал-камера", "Веб-камера не выбрана. Нажми «Обновить» или подключи камеру.")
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

        width = cfg["width"]
        height = cfg["height"]
        frame_delay = 1.0 / max(1, cfg["target_fps"])

        self._set_status(f"Открытие виртуальной камеры ({cfg['backend']})...")
        with pyvirtualcam.Camera(
            width=width, height=height, fps=30, backend=cfg["backend"]
        ) as cam:
            self._set_status(f"Запущено: {cam.device} ({width}x{height})")

            if cfg["connection_type"] == "rtsp":
                url = cfg["rtsp_url"].strip()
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
                    return new_cap

                def _start_reader(c):
                    latest["running"] = True
                    latest["connected"] = True
                    latest["ret"] = False
                    latest["frame"] = None
                    latest["error_logged"] = False
                    latest["last_ok"] = time.time()

                    def _update():
                        while latest["running"] and not self.stop_event.is_set():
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

                self._set_status("Подключение к камере...")
                cap = _open_cap()
                if cap is None:
                    print("RTSP: не удалось открыть поток, повтор...")
                else:
                    _start_reader(cap)
                    self._set_status("Подключено")

                last_reconnect = time.time()
                while not self.stop_event.is_set():
                    start = time.time()

                    if not latest["connected"]:
                        if time.time() - last_reconnect < 2.5:
                            self._set_status("Переподключение…")
                            for _ in range(25):
                                if self.stop_event.is_set():
                                    break
                                time.sleep(0.1)
                            continue
                        last_reconnect = time.time()
                        self._set_status("Переподключение…")
                        try:
                            if cap is not None:
                                cap.release()
                        except Exception:
                            pass
                        cap = _open_cap()
                        if cap is None:
                            if not latest["error_logged"]:
                                print("RTSP: не удалось подключиться, повтор через 3 сек")
                                latest["error_logged"] = True
                            continue
                        latest["error_logged"] = False
                        _start_reader(cap)
                        print("RTSP: поток восстановлен")
                        self._set_status("Подключено")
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
                        try:
                            bad = self._shakalize(frame, cfg, width, height)
                            rgb = cv2.cvtColor(bad, cv2.COLOR_BGR2RGB)
                            cam.send(rgb)
                        except Exception as exc:
                            print("Ошибка обработки кадра:", exc)

                    elapsed = time.time() - start
                    if elapsed < frame_delay:
                        time.sleep(frame_delay - elapsed)

                latest["running"] = False
                if reader_thread[0] is not None:
                    reader_thread[0].join(timeout=2)
                try:
                    if cap is not None:
                        cap.release()
                except Exception:
                    pass
            else:
                # Веб-камера: открываем как раньше (без таймаутов и переподключения).
                cap = cv2.VideoCapture(cfg["webcam_index"])
                if not cap.isOpened():
                    raise RuntimeError(
                        "Веб-камера не найдена или недоступна. Проверьте подключение и нажмите «Обновить»."
                    )

                while not self.stop_event.is_set():
                    start = time.time()
                    try:
                        ret, frame = cap.read()
                    except Exception:
                        ret, frame = False, None
                    if ret and frame is not None:
                        try:
                            bad = self._shakalize(frame, cfg, width, height)
                            rgb = cv2.cvtColor(bad, cv2.COLOR_BGR2RGB)
                            cam.send(rgb)
                        except Exception as exc:
                            print("Ошибка обработки кадра:", exc)

                    elapsed = time.time() - start
                    if elapsed < frame_delay:
                        time.sleep(frame_delay - elapsed)

                try:
                    cap.release()
                except Exception:
                    pass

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
