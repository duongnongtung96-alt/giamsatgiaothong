"""Low-latency capture/processing loop with bounded latest-frame buffering."""

from __future__ import annotations

import logging
import re
import subprocess
import sys
import threading
import time
from typing import Any, Callable

import cv2
import numpy as np

LOGGER = logging.getLogger(__name__)

_DEVICE_PROBE_LOCK = threading.Lock()
_VIRTUAL_CAMERA_KEYWORDS = (
    "byom",
    "virtual",
    "obs ",
    "obs-",
    "lsvcam",
    "bytecast",
    "snap camera",
    "manycam",
    "droidcam",
    "iriun",
    "epoccam",
    "splitcam",
    "ndi ",
)


def _list_windows_dshow_video_names(ffmpeg_bin: str | None) -> list[str]:
    """Return Windows DirectShow video device friendly names in exact index order."""
    if not sys.platform.startswith("win") or not ffmpeg_bin:
        return []
    try:
        completed = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    names: list[str] = []
    # FFmpeg dshow output format: `[dshow @ ...] "Device Name" (video)`
    pattern = re.compile(r'"([^"]+)"\s*\(video\)', re.IGNORECASE)
    for line in (completed.stderr or "").splitlines():
        match = pattern.search(line)
        if match:
            names.append(match.group(1).strip())
    return names


def _is_virtual_camera_name(name: str) -> bool:
    lowered = (name or "").strip().lower()
    return any(token in lowered for token in _VIRTUAL_CAMERA_KEYWORDS)


def _open_webcam_capture(index: int) -> tuple[Any | None, str | None, np.ndarray | None]:
    """Open a local webcam index cleanly with OS-appropriate OpenCV backend fallback."""
    if sys.platform.startswith("win"):
        backend_order = (
            ("DSHOW", cv2.CAP_DSHOW),
            ("MSMF", cv2.CAP_MSMF),
            ("ANY", cv2.CAP_ANY),
        )
    else:
        backend_order = (("ANY", cv2.CAP_ANY),)

    for backend_name, backend_flag in backend_order:
        cap = None
        try:
            cap = cv2.VideoCapture(int(index), backend_flag)
            if not cap or not cap.isOpened():
                if cap is not None:
                    cap.release()
                continue
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:  # noqa: BLE001
                pass
            # Read up to 4 quick frames to confirm live signal and warm up auto-exposure.
            first_frame = None
            for _ in range(4):
                ok, frame = cap.read()
                if ok and frame is not None and getattr(frame, "size", 0) > 0:
                    first_frame = frame
                    if float(frame.std()) >= 1.0:
                        break
                time.sleep(0.03)
            if first_frame is None:
                cap.release()
                continue
            actual_backend = backend_name
            try:
                actual_backend = cap.getBackendName() or backend_name
            except Exception:  # noqa: BLE001
                pass
            return cap, actual_backend, first_frame
        except Exception:  # noqa: BLE001
            if cap is not None:
                try:
                    cap.release()
                except Exception:  # noqa: BLE001
                    pass
    return None, None, None


def enumerate_webcam_devices(
    *,
    max_index: int = 5,
    ffmpeg_bin: str | None = None,
    active_index: int | None = None,
    active_label: str | None = None,
    active_resolution: tuple[int, int] | None = None,
) -> list[dict[str, Any]]:
    """Probe local built-in and USB webcams without reopening an active camera handle."""
    with _DEVICE_PROBE_LOCK:
        dshow_names = _list_windows_dshow_video_names(ffmpeg_bin)
        upper = max(int(max_index), len(dshow_names), (int(active_index) + 1) if active_index is not None else 0)
        upper = min(upper, 8)
        devices: list[dict[str, Any]] = []
        consecutive_missing = 0

        for idx in range(upper):
            friendly = dshow_names[idx] if idx < len(dshow_names) else ""
            if active_index is not None and idx == int(active_index):
                consecutive_missing = 0
                label = active_label or (f"Webcam #{idx} — {friendly}" if friendly else f"Webcam #{idx}")
                devices.append({
                    "index": idx,
                    "name": friendly or f"Webcam #{idx}",
                    "label": label,
                    "available": True,
                    "in_use_by_app": True,
                    "is_virtual": _is_virtual_camera_name(friendly),
                    "is_blank": False,
                    "width": int(active_resolution[0]) if active_resolution else None,
                    "height": int(active_resolution[1]) if active_resolution else None,
                    "backend": "ACTIVE",
                })
                continue

            cap, backend_name, frame = _open_webcam_capture(idx)
            if cap is None or frame is None:
                consecutive_missing += 1
                if idx >= len(dshow_names) and consecutive_missing >= 2:
                    break
                continue

            consecutive_missing = 0
            try:
                height, width = int(frame.shape[0]), int(frame.shape[1])
                is_blank = bool(float(frame.std()) < 1.0 and float(frame.mean()) < 2.0)
            finally:
                cap.release()

            is_virtual = _is_virtual_camera_name(friendly)
            suffix_parts: list[str] = []
            if is_virtual:
                suffix_parts.append("ảo")
            if is_blank:
                suffix_parts.append("khung đen")
            base_name = friendly or f"Camera #{idx}"
            label = f"Webcam #{idx} — {base_name}"
            if suffix_parts:
                label = f"{label} ({', '.join(suffix_parts)})"

            devices.append({
                "index": idx,
                "name": base_name,
                "label": label,
                "available": True,
                "in_use_by_app": False,
                "is_virtual": is_virtual,
                "is_blank": is_blank,
                "width": width,
                "height": height,
                "backend": backend_name,
            })

        # Recommend the first physical non-blank camera (e.g. Integrated Webcam over virtual BYOM-Media).
        recommended_idx: int | None = None
        for dev in devices:
            if not dev["is_virtual"] and not dev["is_blank"]:
                recommended_idx = int(dev["index"])
                break
        if recommended_idx is None and devices:
            for dev in devices:
                if not dev["is_blank"]:
                    recommended_idx = int(dev["index"])
                    break
        if recommended_idx is None and devices:
            recommended_idx = int(devices[0]["index"])

        for dev in devices:
            dev["recommended"] = recommended_idx is not None and int(dev["index"]) == recommended_idx
        return devices


def _encode_side_by_side_jpeg(left: np.ndarray, right: np.ndarray, quality: int = 82) -> bytes | None:
    if left.shape != right.shape:
        right = cv2.resize(right, (left.shape[1], left.shape[0]))
    combined = np.concatenate((left, right), axis=1)
    ok, encoded = cv2.imencode(".jpg", combined, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    return encoded.tobytes() if ok else None


class LiveCameraStream:
    def __init__(
        self,
        source: int | str,
        camera_id: str,
        processor: Callable[[np.ndarray, str], np.ndarray],
        *,
        device_label: str | None = None,
    ):
        self.source = source
        self.camera_id = camera_id
        self.processor = processor
        self.device_label = device_label or (
            f"Webcam #{source}" if isinstance(source, int) else "IP Camera RTSP"
        )
        self._stop = threading.Event()
        self._first_frame_event = threading.Event()
        self._failed_event = threading.Event()
        self._lock = threading.Lock()
        self._cap_lock = threading.Lock()
        self._cap: Any = None
        self._latest: tuple[int, float, np.ndarray] | None = None
        self._jpeg: bytes | None = None
        self._jpeg_seq = 0
        self._source_frames = 0
        self._processed_frames = 0
        self._reconnects = 0
        self._source_start = time.perf_counter()
        self._processing_start = self._source_start
        self._latency_ms: float | None = None
        self._status = "starting"
        self._error_code: str | None = None
        self._error_message: str | None = None
        self._backend_name: str | None = None
        self._resolution: tuple[int, int] | None = None
        self._sequence = 0
        self._started = False
        self._capture_thread = threading.Thread(
            target=self._capture_loop, name=f"camera-capture-{camera_id}", daemon=True
        )
        self._worker_thread = threading.Thread(
            target=self._process_loop, name=f"camera-inference-{camera_id}", daemon=True
        )

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._capture_thread.start()
        self._worker_thread.start()

    def wait_until_ready(self, timeout: float = 4.5) -> bool:
        """Wait until at least one frame is captured or the stream fails/stops."""
        deadline = time.monotonic() + max(0.2, float(timeout))
        while time.monotonic() < deadline:
            if self._first_frame_event.is_set():
                return True
            if self._failed_event.is_set() or self._stop.is_set():
                return False
            time.sleep(0.04)
        return self._first_frame_event.is_set()

    def _release_active_capture(self) -> None:
        with self._cap_lock:
            cap = self._cap
            self._cap = None
        if cap is not None:
            try:
                cap.release()
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        self._stop.set()
        self._failed_event.set()
        if self._started:
            self._capture_thread.join(timeout=4.0)
            self._worker_thread.join(timeout=4.0)
        self._release_active_capture()
        with self._lock:
            self._latest = None
            self._jpeg = None
            self._status = "stopped"

    def _open(self) -> tuple[Any | None, str | None, np.ndarray | None]:
        if isinstance(self.source, int):
            return _open_webcam_capture(self.source)
        cap = cv2.VideoCapture(self.source)
        if not cap or not cap.isOpened():
            if cap is not None:
                cap.release()
            return None, None, None
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:  # noqa: BLE001
            pass
        ok, frame = cap.read()
        if not ok or frame is None or getattr(frame, "size", 0) == 0:
            cap.release()
            return None, None, None
        backend = "RTSP"
        try:
            backend = cap.getBackendName() or "RTSP"
        except Exception:  # noqa: BLE001
            pass
        return cap, backend, frame

    def _set_error(self, code: str, message: str) -> None:
        with self._lock:
            self._status = "error"
            self._error_code = code
            self._error_message = message
        self._failed_event.set()

    def _publish_captured_frame(self, frame: np.ndarray, captured: float) -> None:
        h, w = int(frame.shape[0]), int(frame.shape[1])
        initial_jpeg: bytes | None = None
        with self._lock:
            needs_initial_preview = self._jpeg is None
        if needs_initial_preview:
            # Show immediate live feed while YOLO warms up on the first frame.
            initial_jpeg = _encode_side_by_side_jpeg(frame, frame, quality=80)
        with self._lock:
            self._sequence += 1
            self._latest = (self._sequence, captured, frame)
            self._source_frames += 1
            self._resolution = (w, h)
            self._error_code = None
            self._error_message = None
            self._status = "connected"
            if self._jpeg is None and initial_jpeg is not None:
                self._jpeg = initial_jpeg
                self._jpeg_seq += 1
        self._first_frame_event.set()

    def _capture_loop(self) -> None:
        cap, backend_name, first_frame = self._open()
        if cap is None or first_frame is None:
            if isinstance(self.source, int):
                self._set_error(
                    "webcam_open_failed",
                    (
                        f"Không thể mở thiết bị {self.device_label} (index {self.source}). "
                        "Camera không tồn tại, chưa kết nối, chưa cấp quyền truy cập hoặc đang được ứng dụng khác sử dụng."
                    ),
                )
            else:
                self._set_error(
                    "rtsp_open_failed",
                    "Không thể kết nối luồng RTSP. Vui lòng kiểm tra đường dẫn camera, mạng và quyền truy cập.",
                )
            return

        with self._cap_lock:
            self._cap = cap
        with self._lock:
            self._backend_name = backend_name

        self._publish_captured_frame(first_frame, time.perf_counter())

        consecutive_read_failures = 0
        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None or getattr(frame, "size", 0) == 0:
                    consecutive_read_failures += 1
                    if isinstance(self.source, int) and consecutive_read_failures >= 5:
                        self._set_error(
                            "webcam_read_failed",
                            (
                                f"Mất tín hiệu từ {self.device_label} (index {self.source}). "
                                "Thiết bị có thể đã bị ngắt kết nối hoặc bị ứng dụng khác chiếm quyền."
                            ),
                        )
                        break
                    with self._lock:
                        self._status = "reconnecting"
                        self._reconnects += 1
                    self._release_active_capture()
                    if self._stop.wait(0.6):
                        break
                    cap, backend_name, recovered = self._open()
                    if cap is None or recovered is None:
                        if isinstance(self.source, int):
                            self._set_error(
                                "webcam_reconnect_failed",
                                (
                                    f"Không thể kết nối lại với {self.device_label} (index {self.source}). "
                                    "Kiểm tra thiết bị hoặc đóng các ứng dụng đang dùng camera."
                                ),
                            )
                            break
                        continue
                    consecutive_read_failures = 0
                    with self._cap_lock:
                        self._cap = cap
                    with self._lock:
                        self._backend_name = backend_name
                    self._publish_captured_frame(recovered, time.perf_counter())
                    continue

                consecutive_read_failures = 0
                self._publish_captured_frame(frame, time.perf_counter())
                # Small yield prevents 100% CPU busy-spin on fast virtual cameras.
                self._stop.wait(0.015)
        finally:
            self._release_active_capture()

    def _process_loop(self) -> None:
        seen_sequence = 0
        while not self._stop.is_set():
            with self._lock:
                latest = self._latest
            if latest is None or latest[0] == seen_sequence:
                self._stop.wait(0.01)
                continue
            sequence, captured, frame = latest
            seen_sequence = sequence
            try:
                annotated = self.processor(frame, self.camera_id)
                encoded_bytes = _encode_side_by_side_jpeg(frame, annotated, quality=82)
                if encoded_bytes is not None:
                    with self._lock:
                        if not self._stop.is_set():
                            self._jpeg = encoded_bytes
                            self._jpeg_seq += 1
                            self._processed_frames += 1
                            self._latency_ms = max(0.0, (time.perf_counter() - captured) * 1000.0)
                            if self._status != "error":
                                self._status = "connected"
            except Exception as exc:  # noqa: BLE001
                LOGGER.exception("Live inference failed for camera %s", self.camera_id)
                with self._lock:
                    self._status = "inference_error"
                    self._error_code = "inference_error"
                    self._error_message = f"Lỗi xử lý AI trên khung hình camera: {exc}"

    def latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self._jpeg

    def latest_jpeg_with_seq(self) -> tuple[int, bytes | None]:
        with self._lock:
            return self._jpeg_seq, self._jpeg

    def is_stopped_or_failed(self) -> bool:
        return self._stop.is_set() or self._failed_event.is_set()

    def status(self) -> dict[str, Any]:
        with self._lock:
            elapsed = max(0.001, time.perf_counter() - self._source_start)
            inference_elapsed = max(0.001, time.perf_counter() - self._processing_start)
            if self._status == "connected" and self._source_frames > 0:
                ui_state = "active"
            elif self._status in {"starting", "reconnecting"}:
                ui_state = "connecting"
            elif self._status in {"error", "inference_error"}:
                ui_state = "error"
            else:
                ui_state = "disconnected"
            return {
                "camera_id": self.camera_id,
                "status": self._status,
                "ui_state": ui_state,
                "device_index": self.source if isinstance(self.source, int) else None,
                "device_label": self.device_label,
                "source_type": "webcam" if isinstance(self.source, int) else "rtsp",
                "backend": self._backend_name,
                "resolution": list(self._resolution) if self._resolution else None,
                "error_code": self._error_code,
                "error_message": self._error_message,
                "source_fps": round(self._source_frames / elapsed, 2),
                "processing_fps": round(self._processed_frames / inference_elapsed, 2),
                "display_latency_ms": round(self._latency_ms, 1) if self._latency_ms is not None else None,
                "reconnects": self._reconnects,
                "frames_captured": self._source_frames,
                "frames_processed": self._processed_frames,
                "bounded_latest_frame_buffer": True,
            }
