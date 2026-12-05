from __future__ import annotations

import errno
import json
import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Sequence
import click
import cv2
import numpy as np
import torch
try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = ImageDraw = ImageFont = None
from flask import Flask, Response, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from ultralytics import YOLO
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.exceptions import RequestEntityTooLarge

from source.detection_types import Detection, normalize_result_boxes
from source.model_config import (
    THREE_MODELS_MODE,
    TRAFFIC_LIGHT_V2_CLASSES,
    TRAFFIC_LIGHT_V2_CLASS_ALIASES,
    TRAFFIC_LIGHT_CONFIDENCE_THRESHOLD,
    VEHICLE_CLASS_ALIASES,
    SIGNAL_CLASS_STATES,
    ModelPaths,
    build_functional_model_config,
    validate_class_mapping,
    validate_cbam_compatibility,
    validate_segmentation_compatibility,
    validate_three_model_config,
)
from source.track_ledger import VehicleTrackLedger
from source.media_analysis import (
    MediaAnalysisContext,
    confirm_media_context,
    estimate_image_geometry,
    estimate_upload_context,
    evaluate_geometry_decision,
    validate_confirmed_geometry,
    write_geometry_artifacts,
)
from source.spatial_intelligence import (
    UnifiedSpatialModel,
    VehicleSpatialAssessment,
    assess_vehicle_spatial_context,
    build_spatial_model_from_camera_zone,
    build_spatial_model_from_upload_context,
)
from source.live_camera import LiveCameraStream, enumerate_webcam_devices
from source.camera_config_service import (
    CameraConfigService,
    LiveCameraRuntimeManager,
    validate_camera_id,
)
from source.violation_record_service import (
    ViolationRecordService,
    write_evidence_image_atomic,
)
from source.vehicle_zones import DetectionFilter, PreTrackByteTracker, VehicleZoneFilter, point_in_roi
from source.violation_engine import SignalIntervalTracker, SignalStateSmoother, StopLineConfig, ViolationEngine, crossed_stop_line as detect_crossing
from source.violation_engine import evaluate_violation_event as evaluate_violation_event_core
from source.crossing_gate import CrossingGateRegistry
from source.event_classifier import decide_event_vehicle, verify_vehicle_class_on_crops
from source.plate_validator import (
    is_safe_ocr_plate_format,
    normalize_ocr_text_safe,
    normalize_plate_for_lookup,
    validate_vietnamese_plate,
)
from source.signal_aspects import (
    analyze_signal_head_aspects as _shared_analyze_signal_head_aspects,
    classify_green_arrow_direction as _shared_classify_green_arrow_direction,
    is_luminous_traffic_light,
    suppress_overlapping_signal_detections,
)

BASE_DIR = Path(__file__).resolve().parent


def _resolve_ascii_runtime_tmp_dir() -> Path:
    """Select an ASCII-only temp directory on the workspace drive so Werkzeug and Tesseract never hit C: ENOSPC or Unicode path errors."""
    env_override = os.environ.get("TRAFFIC_AI_TMP_DIR", "").strip()
    candidates = []
    if env_override:
        candidates.append(Path(env_override))
    if BASE_DIR.anchor:
        candidates.append(Path(BASE_DIR.anchor) / "traffic_ai_tmp")
    candidates.append(BASE_DIR / "runtime_tmp")
    for cand in candidates:
        try:
            resolved = cand.resolve()
            resolved.mkdir(parents=True, exist_ok=True)
            probe = resolved / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return resolved
        except OSError:
            continue
    return Path(tempfile.gettempdir())


RUNTIME_TMP_DIR = _resolve_ascii_runtime_tmp_dir()
os.environ["TMP"] = str(RUNTIME_TMP_DIR)
os.environ["TEMP"] = str(RUNTIME_TMP_DIR)
os.environ["TMPDIR"] = str(RUNTIME_TMP_DIR)
tempfile.tempdir = str(RUNTIME_TMP_DIR)

UPLOAD_DIR = Path(os.environ.get("TRAFFIC_AI_UPLOAD_DIR", BASE_DIR / "uploads")).resolve()
OUTPUT_DIR = Path(os.environ.get("TRAFFIC_AI_OUTPUT_DIR", BASE_DIR / "results" / "web_outputs")).resolve()
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

MODEL_PATHS = ModelPaths(BASE_DIR)
MODEL_MODE = os.environ.get("TRAFFIC_AI_MODEL_MODE", THREE_MODELS_MODE)
MODEL_CONFIG = build_functional_model_config(BASE_DIR, mode=MODEL_MODE)
validate_three_model_config(MODEL_CONFIG)
MODEL_A_PATH = MODEL_CONFIG.vehicle_detector.checkpoint
MODEL_B_PATH = MODEL_CONFIG.traffic_light_detector.checkpoint
MODEL_C_PATH = MODEL_CONFIG.plate_detector.checkpoint
MODEL_D_PATH = MODEL_CONFIG.stop_line_detector.checkpoint
MODEL_D_ARCHITECTURE_PATH = MODEL_CONFIG.stop_line_detector.architecture
DB_PATH = Path(os.environ.get("TRAFFIC_AI_DB_PATH", DATA_DIR / "traffic_evidence.db")).resolve()
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
LOGGER = logging.getLogger(__name__)

app = Flask(__name__, template_folder=str(BASE_DIR / "templates"), static_folder=str(BASE_DIR / "static"))
MAX_UPLOAD_MB = max(1, int(os.environ.get("TRAFFIC_AI_MAX_UPLOAD_MB", "100")))
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
app.secret_key = os.environ.get("TRAFFIC_AI_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
_cookie_samesite = os.environ.get("TRAFFIC_AI_COOKIE_SAMESITE", "Lax").strip()
if _cookie_samesite not in {"Lax", "Strict", "None"}:
    _cookie_samesite = "Lax"
app.config["SESSION_COOKIE_SAMESITE"] = _cookie_samesite
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("TRAFFIC_AI_COOKIE_SECURE", "0") == "1"
    or _cookie_samesite == "None"
)

PUBLIC_UPLOAD_RATE_LOCK = threading.Lock()
PUBLIC_UPLOAD_RATE_BUCKETS: dict[str, list[float]] = {}


def _allowed_cors_origins() -> set[str]:
    raw = os.environ.get("TRAFFIC_AI_CORS_ORIGINS", "").strip()
    if not raw:
        return set()
    return {item.strip().rstrip("/") for item in raw.split(",") if item.strip()}


@app.before_request
def _handle_cors_preflight():
    if request.method != "OPTIONS":
        return None
    origin = (request.headers.get("Origin") or "").strip().rstrip("/")
    if not origin or origin not in _allowed_cors_origins():
        return None
    resp = Response(status=204)
    resp.headers["Access-Control-Allow-Origin"] = origin
    resp.headers["Access-Control-Allow-Credentials"] = "true"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Accept, Authorization"
    resp.headers["Access-Control-Max-Age"] = "600"
    resp.headers["Vary"] = "Origin"
    return resp


@app.after_request
def _attach_cors_headers(response: Response) -> Response:
    origin = (request.headers.get("Origin") or "").strip().rstrip("/")
    if origin and origin in _allowed_cors_origins():
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Vary"] = "Origin"
    return response

JOB_STATUS: dict[str, dict[str, Any]] = {}
JOB_STATUS_LOCK = threading.Lock()
UPLOAD_JOB_CONTEXTS: dict[str, MediaAnalysisContext] = {}
UPLOAD_JOB_RUNTIME: dict[str, dict[str, Any]] = {}
INFERENCE_LOCK = threading.RLock()
LIVE_CAMERA_LOCK = threading.RLock()
LIVE_CAMERA_STREAM: LiveCameraStream | None = None
LIVE_CAMERA_STREAMS: dict[str, LiveCameraStream] = {}
LIVE_CAMERA_CONTEXT: dict[str, Any] = {}
LIVE_CAMERA_RUNTIME_MANAGER = LiveCameraRuntimeManager(
    scale_zone_fn=lambda zone, w, h: scale_camera_zone(zone, w, h),
    scale_roi_fn=lambda roi, zone, w, h: scale_camera_roi(roi, zone, w, h),
    crop_buffer_factory=lambda: TrackCropBuffer(),
)
CAMERA_CONFIG_SERVICE = CameraConfigService(
    db_connection_factory=lambda: get_db_connection(),
    initialize_db=lambda: initialize_evidence_db(),
    on_config_saved=LIVE_CAMERA_RUNTIME_MANAGER.notify_config_updated,
)
VIOLATION_RECORD_SERVICE = ViolationRecordService(
    db_connection_factory=lambda: get_db_connection(),
    initialize_db=lambda: initialize_evidence_db(),
    output_dir_getter=lambda: OUTPUT_DIR,
    safe_output_path_fn=lambda rel: safe_output_path(rel),
    normalize_plate_fn=lambda plate: normalize_plate(plate),
    validate_plate_fn=lambda plate, **kw: validate_vietnamese_plate(plate, **kw),
    demo_mode_enabled_fn=lambda: demo_mode_enabled(),
    write_image_fn=lambda path, img: write_evidence_image(path, img),
)
def find_ffmpeg() -> str | None:
    configured = os.environ.get('FFMPEG_BIN') or shutil.which('ffmpeg')
    if configured:
        return configured
    # Some Windows installs bundle FFmpeg with imageio in the base interpreter,
    # but do not put it on PATH or expose that package to this venv.
    for prefix in (sys.prefix, sys.base_prefix):
        binaries = Path(prefix) / 'Lib/site-packages/imageio_ffmpeg/binaries'
        if binaries.is_dir():
            candidates = sorted(binaries.glob('ffmpeg*.exe'))
            if candidates:
                return str(candidates[-1])
    return None


FFMPEG_BIN = find_ffmpeg()

COLORS_A = {
    "car": (0, 220, 255),
    "motorcycle": (0, 180, 255),
    "truck": (132, 94, 255),
    "bus": (18, 140, 255),
    "red_light": (0, 0, 255),
    "yellow_light": (0, 215, 255),
    "green_light": (0, 255, 0),
}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".jpe", ".bmp", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".webm"}
VEHICLE_CLASSES = {"car", "motorcycle", "truck", "bus"}
LIGHT_CLASSES = {"red_light", "yellow_light", "green_light"}
DEFAULT_STOP_LINE_RATIO = 0.74
PUBLIC_UPLOAD_CAMERA_ID = "PUBLIC-UPLOAD"
MAX_PUBLIC_SESSION_JOBS = 10
MAX_VIDEO_SECONDS = 180
MAX_MEDIA_PIXELS = 25_000_000
MAX_ACTIVE_JOBS = 2


def _ensure_column(connection: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


@contextmanager
def get_db_connection() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def initialize_evidence_db() -> None:
    with get_db_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS violations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plate TEXT,
                vehicle_type TEXT,
                camera_id TEXT,
                location TEXT,
                violation_time TEXT,
                reason TEXT,
                light_state TEXT,
                confidence REAL,
                source_path TEXT,
                result_path TEXT,
                status TEXT DEFAULT 'pending',
                raw_metadata TEXT,
                session_id TEXT,
                frame_index INTEGER,
                source_timestamp_seconds REAL,
                crossing_timestamp_seconds REAL,
                confirmation_timestamp_seconds REAL,
                crossing_frame_index INTEGER,
                confirmation_frame_index INTEGER,
                track_id INTEGER,
                evidence_path TEXT,
                vehicle_crop_path TEXT,
                plate_crop_path TEXT,
                test_only INTEGER NOT NULL DEFAULT 0,
                demo_event_code TEXT,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_accounts (
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'admin',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                last_login_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS camera_zones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                camera_id TEXT NOT NULL,
                stop_line_ratio REAL NOT NULL DEFAULT 0.74,
                stop_line_x1 INTEGER NOT NULL DEFAULT 0,
                stop_line_x2 INTEGER NOT NULL DEFAULT 0,
                stop_line_y1 INTEGER,
                stop_line_y2 INTEGER,
                stop_line_configured INTEGER NOT NULL DEFAULT 0,
                allowed_direction TEXT,
                direction TEXT DEFAULT 'straight',
                location TEXT,
                signal_roi_json TEXT,
                vehicle_detection_roi_json TEXT,
                lane_roi_json TEXT,
                direction_vector_json TEXT,
                reference_width INTEGER,
                reference_height INTEGER,
                established_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            )
            """
        )
        _ensure_column(connection, "camera_zones", "stop_line_y1", "INTEGER")
        _ensure_column(connection, "camera_zones", "stop_line_y2", "INTEGER")
        _ensure_column(connection, "camera_zones", "stop_line_configured", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(connection, "camera_zones", "allowed_direction", "TEXT")
        connection.execute(
            """INSERT INTO camera_zones (camera_id, stop_line_ratio, stop_line_x1, stop_line_x2, stop_line_configured, direction, location)
               SELECT ?, ?, ?, ?, ?, ?, ?
               WHERE NOT EXISTS (SELECT 1 FROM camera_zones WHERE camera_id = ?)""",
            ("CAM-01", 0.74, 140, 3200, 0, "straight", "Ngã ba Lê Lợi - Võ Thị Sáu", "CAM-01"),
        )
        for column, definition in (
            ("session_id", "TEXT"),
            ("frame_index", "INTEGER"),
            ("source_timestamp_seconds", "REAL"),
            ("crossing_timestamp_seconds", "REAL"),
            ("confirmation_timestamp_seconds", "REAL"),
            ("crossing_frame_index", "INTEGER"),
            ("confirmation_frame_index", "INTEGER"),
            ("track_id", "INTEGER"),
            ("evidence_path", "TEXT"),
            ("vehicle_crop_path", "TEXT"),
            ("plate_crop_path", "TEXT"),
            ("test_only", "INTEGER NOT NULL DEFAULT 0"),
            ("demo_event_code", "TEXT"),
        ):
            _ensure_column(connection, "violations", column, definition)
        for column, definition in (("signal_roi_json", "TEXT"), ("vehicle_detection_roi_json", "TEXT"), ("lane_roi_json", "TEXT"), ("direction_vector_json", "TEXT"), ("reference_width", "INTEGER"), ("reference_height", "INTEGER"), ("stop_line_y1", "INTEGER"), ("stop_line_y2", "INTEGER"), ("stop_line_configured", "INTEGER NOT NULL DEFAULT 0")):
            _ensure_column(connection, "camera_zones", column, definition)
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_demo_event_code ON violations(demo_event_code) WHERE demo_event_code IS NOT NULL")
        connection.commit()


def demo_mode_enabled() -> bool:
    return os.environ.get("TRAFFIC_AI_DEMO_MODE", "0") == "1"


def get_admin_account(username: str) -> sqlite3.Row | None:
    initialize_evidence_db()
    with get_db_connection() as connection:
        return connection.execute(
            "SELECT username, password_hash, role, is_active, created_at, last_login_at FROM admin_accounts WHERE username = ?",
            (username,),
        ).fetchone()


def create_admin_account(username: str, password: str) -> bool:
    username = (username or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username):
        raise ValueError("Tên tài khoản chỉ được gồm chữ, số, dấu chấm, gạch ngang hoặc gạch dưới.")
    if len(password or "") < 8:
        raise ValueError("Mật khẩu Admin phải có ít nhất 8 ký tự.")
    initialize_evidence_db()
    with get_db_connection() as connection:
        existing = connection.execute("SELECT 1 FROM admin_accounts WHERE username = ?", (username,)).fetchone()
        if existing:
            return False
        connection.execute(
            "INSERT INTO admin_accounts (username, password_hash, role, is_active) VALUES (?, ?, 'admin', 1)",
            (username, generate_password_hash(password, method="scrypt")),
        )
        connection.commit()
    return True


def reset_admin_password(username: str, password: str) -> bool:
    """Reset an existing active Admin password without changing account state."""
    username = (username or "").strip()
    if len(password or "") < 16:
        raise ValueError("Mật khẩu mới phải có ít nhất 16 ký tự.")
    initialize_evidence_db()
    with get_db_connection() as connection:
        cursor = connection.execute(
            "UPDATE admin_accounts SET password_hash = ? WHERE username = ? AND role = 'admin' AND is_active = 1",
            (generate_password_hash(password, method="scrypt"), username),
        )
        connection.commit()
        return cursor.rowcount == 1


def verify_admin_credentials(username: str, password: str) -> bool:
    account = get_admin_account((username or "").strip())
    return bool(
        account
        and int(account["is_active"] or 0) == 1
        and account["role"] == "admin"
        and check_password_hash(account["password_hash"], password or "")
    )


def mark_admin_login(username: str) -> None:
    with get_db_connection() as connection:
        connection.execute(
            "UPDATE admin_accounts SET last_login_at = ? WHERE username = ?",
            (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), username),
        )
        connection.commit()


def seed_demo_records() -> int:
    initialize_evidence_db()
    demo_rows = (
        ("DEMO-30H-89234", "30H-892.34", "car", "2025-01-15T08:30:00Z", "Vượt đèn đỏ", "Ngã tư mô phỏng B, TP. Thái Nguyên"),
        ("DEMO-29D1-56789", "29D1-567.89", "motorcycle", "2025-01-15T09:10:00Z", "Vượt đèn đỏ", "Ngã tư mô phỏng A, TP. Thái Nguyên"),
    )
    inserted = 0
    with get_db_connection() as connection:
        for event_code, plate, vehicle_type, simulated_time, reason, demo_location in demo_rows:
            metadata_json = json.dumps(
                {"test_only": True, "simulated": True, "source": "demo_seed", "demo_illustration_url": "/static/demo-illustration.svg"},
                ensure_ascii=False,
            )
            connection.execute(
                """
                UPDATE violations
                SET plate = ?, vehicle_type = ?, location = ?, violation_time = ?, reason = ?,
                    light_state = 'red', status = 'test_pending', raw_metadata = ?, result_path = ?
                WHERE demo_event_code = ? AND test_only = 1
                """,
                (
                    normalize_plate(plate),
                    vehicle_type,
                    demo_location,
                    simulated_time,
                    reason,
                    metadata_json,
                    "/static/demo-illustration.svg",
                    event_code,
                ),
            )
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO violations
                    (plate, vehicle_type, camera_id, location, violation_time, reason, light_state,
                     confidence, status, raw_metadata, result_path, test_only, demo_event_code)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    normalize_plate(plate),
                    vehicle_type,
                    "DEMO-CAM-01",
                    demo_location,
                    simulated_time,
                    reason,
                    "red",
                    0.0,
                    "test_pending",
                    metadata_json,
                    "/static/demo-illustration.svg",
                    event_code,
                ),
            )
            inserted += int(cursor.rowcount > 0)
        connection.commit()
    return inserted


def ensure_demo_profiles() -> int:
    """Idempotently keep the two public lookup examples in the evidence database."""
    try:
        return seed_demo_records()
    except Exception as exc:  # noqa: BLE001
        LOGGER.error("Không thể seed hồ sơ mô phỏng: %s", exc)
        return 0


def clear_demo_records() -> int:
    if not demo_mode_enabled():
        raise RuntimeError("Chỉ được xóa dữ liệu demo khi TRAFFIC_AI_DEMO_MODE=1.")
    initialize_evidence_db()
    with get_db_connection() as connection:
        cursor = connection.execute("DELETE FROM violations WHERE test_only = 1")
        connection.commit()
        return int(cursor.rowcount)


def admin_is_authenticated() -> bool:
    username = session.get("admin_username")
    if not username or session.get("role") != "admin":
        return False
    account = get_admin_account(str(username))
    return bool(account and int(account["is_active"] or 0) == 1 and account["role"] == "admin")


def require_admin_api():
    if admin_is_authenticated():
        return None
    return jsonify({"error": "Chỉ tài khoản Admin đã xác thực mới được truy cập."}), 403


def _public_visibility_sql() -> str:
    """Expose lookup examples and valid non-rejected official records (including pending and verified)."""
    return (
        "(test_only = 1 OR (test_only = 0 AND "
        "lower(coalesce(status, 'pending')) NOT IN ('rejected', 'deleted', 'cancelled', 'từ chối', 'tu choi')))"
    )


@app.cli.command("admin-create")
@click.option("--username", default="admin_local", show_default=True)
def admin_create_command(username: str) -> None:
    """Create one local Admin account with a hidden terminal password prompt."""
    password = click.prompt("Nhập mật khẩu Admin", hide_input=True, confirmation_prompt=True)
    try:
        created = create_admin_account(username, password)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if not created:
        raise click.ClickException(f"Tài khoản {username} đã tồn tại; không ghi đè mật khẩu.")
    click.echo(f"Đã tạo tài khoản Admin {username}. Không lưu mật khẩu dạng plaintext.")


@app.cli.command("admin-reset")
@click.option("--username", required=True)
def admin_reset_command(username: str) -> None:
    """Back up the active database and rotate one existing Admin password."""
    backup_dir = BASE_DIR / ".codex_backups" / "admin_recovery"
    backup_dir.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        backup_path = backup_dir / f"{DB_PATH.stem}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{DB_PATH.suffix}"
        shutil.copy2(DB_PATH, backup_path)
    password = secrets.token_urlsafe(24)
    if not reset_admin_password(username, password):
        raise click.ClickException(f"Không tìm thấy Admin đang hoạt động: {username}; database đã được sao lưu nếu tồn tại.")
    if not verify_admin_credentials(username, password):
        raise click.ClickException(f"Không xác minh được mật khẩu mới; bản sao lưu: {backup_path if DB_PATH.exists() else 'không có database trước đó'}")
    client = app.test_client()
    host = "http://127.0.0.1:5000"
    login = client.post("/api/login", base_url=host, data={"employeeCode": username, "password": password})
    authorized = login.status_code in {200, 302} and client.get("/admin", base_url=host).status_code == 200
    client.get("/api/logout", base_url=host)
    logged_out = client.get("/api/admin/overview", base_url=host).status_code == 403
    if not (authorized and logged_out):
        raise click.ClickException(f"Kiểm tra login/session/logout thất bại; khôi phục từ backup: {backup_path if DB_PATH.exists() else 'không có database trước đó'}")
    if DB_PATH.exists() and not backup_path.is_file():
        raise click.ClickException("Không tạo được bản sao lưu trước khi đổi mật khẩu.")
    if DB_PATH.exists():
        click.echo(f"Database backup: {backup_path}")
    click.echo(f"Tài khoản Admin: {username}")
    click.echo(f"Mật khẩu khởi tạo (chỉ hiển thị lần này): {password}")


@app.cli.command("demo-seed")
def demo_seed_command() -> None:
    """Seed the two local test-only profiles when demo mode is enabled."""
    try:
        click.echo(f"Đã thêm {seed_demo_records()} bản ghi demo.")
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc


@app.cli.command("demo-clear")
def demo_clear_command() -> None:
    """Delete only test-only demo records."""
    try:
        click.echo(f"Đã xóa {clear_demo_records()} bản ghi demo; hồ sơ thật được giữ nguyên.")
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc


def list_camera_zones() -> list[dict[str, Any]]:
    return CAMERA_CONFIG_SERVICE.list_cameras()


def camera_zone_exists(camera_id: str) -> bool:
    return CAMERA_CONFIG_SERVICE.camera_exists(camera_id)


def get_camera_zone(camera_id: str = "CAM-01", *, require_exists: bool = False) -> dict[str, Any]:
    return CAMERA_CONFIG_SERVICE.get_camera_config(camera_id, require_exists=require_exists)


def create_camera_zone(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return CAMERA_CONFIG_SERVICE.create_camera_config(camera_id, payload)


def update_camera_zone(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return CAMERA_CONFIG_SERVICE.update_camera_config(camera_id, payload)


def save_camera_zone(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return CAMERA_CONFIG_SERVICE.save_camera_config(camera_id, payload)


def delete_camera_zone(camera_id: str) -> bool:
    deleted = CAMERA_CONFIG_SERVICE.delete_camera_config(camera_id)
    LIVE_CAMERA_RUNTIME_MANAGER.clear_camera(camera_id)
    return deleted


def normalize_plate(plate: str | None) -> str:
    return normalize_plate_for_lookup(plate)


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return None
    if isinstance(value, (np.integer, np.floating)):
        return value.item()
    return value


def _violation_row_to_dict(
    row: sqlite3.Row,
    public: bool = False,
    *,
    include_evidence_check: bool = False,
) -> dict[str, Any]:
    return VIOLATION_RECORD_SERVICE.row_to_dict(
        row,
        public=public,
        include_evidence_check=include_evidence_check,
    )


def record_violation(record: dict[str, Any], *, staged_bundle: Any = None) -> dict[str, Any]:
    return VIOLATION_RECORD_SERVICE.record_violation(record, staged_bundle=staged_bundle)


def _normalize_lookup_vehicle_filter(vehicle_type: str | None) -> tuple[str, ...] | None:
    token = str(vehicle_type or "").strip().lower()
    if not token or token in {"all", "tất cả", "tat ca"}:
        return None
    if token in {"car", "ô tô", "o to", "oto"}:
        return ("car", "truck", "bus")
    if token in {"truck", "xe tải", "xe tai"}:
        return ("truck",)
    if token in {"bus", "xe buýt", "xe buyt"}:
        return ("bus",)
    if token in {"motorcycle", "motorbike", "xe máy", "xe may"}:
        return ("motorcycle", "motorbike")
    return (token,)


def _compact_plate_key(value: str | None) -> str:
    compact = re.sub(r"[^A-Z0-9]", "", str(value or "").upper())
    if not compact or compact == "UNKNOWN":
        return ""
    return compact


def get_violations_for_plate(
    plate: str | None,
    vehicle_type: str | None = None,
    *,
    include_admin_fields: bool = False,
) -> list[dict[str, Any]]:
    initialize_evidence_db()
    query_plate = normalize_plate(plate)
    compact_query = _compact_plate_key(plate)
    lookup_candidates: set[str] = set()
    if query_plate != "UNKNOWN":
        lookup_candidates.add(query_plate)
    elif plate:
        # Citizen public lookup may omit hyphens/dots on an 8-char plate (e.g. "51A17556", "30H89234").
        # Match against already-stored canonical DB records without relaxing OCR or persistence validation.
        check = validate_vietnamese_plate(plate, vehicle_type=vehicle_type, channel="lookup")
        if check.reason_code == "ambiguous_series_serial_boundary_4_vs_5":
            compact = re.sub(r"[^A-Z0-9]", "", str(plate).upper())
            if len(compact) == 8:
                if vehicle_type not in {"motorcycle", "motorbike"}:
                    car_cand = normalize_plate(f"{compact[:3]}-{compact[3:6]}.{compact[6:]}")
                    if car_cand != "UNKNOWN":
                        lookup_candidates.add(car_cand)
                if vehicle_type in {None, "", "all", "motorcycle", "motorbike"}:
                    moto4_cand = normalize_plate(f"{compact[:4]}-{compact[4:]}")
                    if moto4_cand != "UNKNOWN":
                        lookup_candidates.add(moto4_cand)
    compact_candidates: set[str] = {_compact_plate_key(c) for c in lookup_candidates if _compact_plate_key(c)}
    if len(compact_query) >= 6:
        compact_candidates.add(compact_query)
    if not lookup_candidates and not compact_candidates:
        return []
    vehicle_filter = _normalize_lookup_vehicle_filter(vehicle_type)
    with get_db_connection() as connection:
        query = "SELECT * FROM violations WHERE " + _public_visibility_sql()
        params: list[Any] = []
        if vehicle_filter:
            placeholders = ", ".join("?" for _ in vehicle_filter)
            query += f" AND lower(coalesce(vehicle_type, '')) IN ({placeholders})"
            params.extend(vehicle_filter)
        query += " ORDER BY test_only ASC, id DESC"
        rows = connection.execute(query, params).fetchall()
        matches = []
        for row in rows:
            raw_plate = str(row["plate"] or "")
            norm_row = normalize_plate(raw_plate)
            compact_row = _compact_plate_key(raw_plate)
            if (norm_row != "UNKNOWN" and norm_row in lookup_candidates) or (
                len(compact_row) >= 6 and compact_row in compact_candidates
            ):
                matches.append(row)
        return [_violation_row_to_dict(row, public=not include_admin_fields) for row in matches]


def get_latest_violations(limit: int = 10, *, include_admin_fields: bool = False) -> list[dict[str, Any]]:
    initialize_evidence_db()
    with get_db_connection() as connection:
        rows = connection.execute(
            "SELECT * FROM violations WHERE " + _public_visibility_sql() + " ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_violation_row_to_dict(row, public=not include_admin_fields) for row in rows]


def get_admin_violations(limit: int = 100, *, include_demo: bool = True) -> list[dict[str, Any]]:
    initialize_evidence_db()
    with get_db_connection() as connection:
        if include_demo:
            rows = connection.execute(
                "SELECT * FROM violations ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM violations WHERE COALESCE(test_only, 0) = 0 ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_violation_row_to_dict(row) for row in rows]


def get_admin_overview() -> dict[str, Any]:
    initialize_evidence_db()
    with get_db_connection() as connection:
        rows = connection.execute(
            "SELECT status, test_only, COUNT(*) AS count FROM violations GROUP BY status, test_only"
        ).fetchall()
    counts = {
        "total": 0,
        "ai_detected": 0,
        "pending": 0,
        "verified": 0,
        "rejected": 0,
        "processed": 0,
        "demo": 0,
        "real_total": 0,
    }
    for row in rows:
        count = int(row["count"])
        if row["test_only"]:
            counts["demo"] += count
            continue
        counts["real_total"] += count
        counts["total"] += count
        status = str(row["status"] or "pending").lower()
        if status in counts:
            counts[status] += count
    return counts


def get_gpu_status() -> dict[str, Any]:
    gpu = {
        "available": bool(torch.cuda.is_available()),
        "device": "CPU",
        "driver": "N/A",
        "cuda_version": torch.version.cuda or "N/A",
        "memory_total_mb": None,
        "memory_free_mb": None,
    }

    if torch.cuda.is_available():
        gpu["device"] = torch.cuda.get_device_name(0)
        free_bytes, total_bytes = torch.cuda.mem_get_info()
        gpu["memory_total_mb"] = round(total_bytes / (1024 * 1024), 1)
        gpu["memory_free_mb"] = round(free_bytes / (1024 * 1024), 1)

    try:
        import subprocess

        nvidia_result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            check=False,
        )
        if nvidia_result.returncode == 0 and nvidia_result.stdout.strip():
            line = nvidia_result.stdout.strip().splitlines()[0]
            parts = [part.strip() for part in line.split(",")]
            if len(parts) >= 2:
                gpu["driver"] = parts[1]
    except FileNotFoundError:
        pass

    return gpu


def get_runtime_device() -> str:
    return "cuda:0" if torch.cuda.is_available() else "cpu"


@lru_cache(maxsize=1)
def load_models() -> "LoadedModels":
    validate_three_model_config(MODEL_CONFIG)
    device = get_runtime_device()
    models: dict[Path, YOLO] = {}
    core_roles = (
        MODEL_CONFIG.vehicle_detector,
        MODEL_CONFIG.traffic_light_detector,
        MODEL_CONFIG.plate_detector,
    )
    loaded_core: list[YOLO] = []
    for spec in core_roles:
        if not spec.available:
            raise FileNotFoundError(f"Không tìm thấy checkpoint cho {spec.name}: {spec.checkpoint}")
        assert spec.checkpoint is not None
        if spec.checkpoint not in models:
            model = YOLO(str(spec.checkpoint))
            validate_class_mapping(model, spec.classes)
            validate_cbam_compatibility(model)
            if device.startswith('cuda'):
                model.to(device)
            models[spec.checkpoint] = model
        loaded_core.append(models[spec.checkpoint])
        LOGGER.info('Model role=%s required=True checkpoint=%s classes=%s device=%s', spec.name, spec.checkpoint, loaded_core[-1].names, device)

    stop_spec = MODEL_CONFIG.stop_line_detector
    stop_line_model: YOLO | None = None
    stop_line_status = "disabled"
    stop_line_error: str | None = None
    if stop_spec.enabled:
        if not stop_spec.available or stop_spec.checkpoint is None:
            stop_line_status = "missing"
            stop_line_error = f"Không tìm thấy checkpoint tùy chọn cho {stop_spec.name}: {stop_spec.checkpoint}"
            LOGGER.warning("%s; tiếp tục chạy với 3 model cốt lõi (YOLO-A/B/C).", stop_line_error)
        else:
            try:
                candidate = YOLO(str(stop_spec.checkpoint))
                validate_class_mapping(candidate, stop_spec.classes)
                validate_cbam_compatibility(candidate)
                validate_segmentation_compatibility(candidate)
                if device.startswith('cuda'):
                    candidate.to(device)
                stop_line_model = candidate
                stop_line_status = "loaded"
                LOGGER.info('Model role=%s required=False checkpoint=%s classes=%s device=%s', stop_spec.name, stop_spec.checkpoint, candidate.names, device)
            except Exception as exc:  # noqa: BLE001
                stop_line_model = None
                stop_line_status = "load_failed"
                stop_line_error = str(exc)
                LOGGER.warning(
                    "Không thể tải model tùy chọn %s (%s): %s; không fallback checkpoint khác, tiếp tục chạy với YOLO-A/B/C.",
                    stop_spec.name,
                    stop_spec.checkpoint,
                    exc,
                )

    return LoadedModels(
        vehicle_detector=loaded_core[0],
        signal_detector=loaded_core[1],
        plate_detector=loaded_core[2],
        stop_line_detector=stop_line_model,
        device=device,
        stop_line_status=stop_line_status,
        stop_line_error=stop_line_error,
    )


@dataclass(frozen=True, slots=True)
class LoadedModels:
    """Unified runtime model contract: required YOLO-A/B/C and optional YOLO-D."""

    vehicle_detector: YOLO
    signal_detector: YOLO
    plate_detector: YOLO
    stop_line_detector: YOLO | None = None
    device: str = "cpu"
    stop_line_status: str = "loaded"
    stop_line_error: str | None = None

    @property
    def core_ready(self) -> bool:
        return all(
            model is not None
            for model in (self.vehicle_detector, self.signal_detector, self.plate_detector)
        )

    @property
    def optional_stop_line_ready(self) -> bool:
        return self.stop_line_detector is not None and self.stop_line_status == "loaded"


def reset_tracking_state(model: YOLO) -> None:
    """Reset Ultralytics tracker state before a new independent source/job."""

    predictor = getattr(model, "predictor", None)
    if predictor is not None and hasattr(predictor, "trackers"):
        for tracker in predictor.trackers:
            tracker.reset()
        if hasattr(predictor, 'vid_path'):
            predictor.vid_path = [None] * len(predictor.vid_path)


def model_runtime_info() -> dict[str, Any]:
    traffic_light_profile = 'v2' if MODEL_CONFIG.traffic_light_detector.classes == TRAFFIC_LIGHT_V2_CLASSES else 'legacy_vehicle_detector'
    stop_spec = MODEL_CONFIG.stop_line_detector
    optional_status = "available" if stop_spec.available else ("disabled" if not stop_spec.enabled else "missing")
    optional_error: str | None = None
    cache_info = getattr(load_models, "cache_info", None)
    if callable(cache_info):
        currsize = getattr(cache_info(), "currsize", 0)
        if isinstance(currsize, int) and currsize > 0:
            cached_models = load_models()
            if isinstance(cached_models, LoadedModels):
                optional_status = cached_models.stop_line_status
                optional_error = cached_models.stop_line_error
    return {
        'mode': MODEL_CONFIG.mode,
        'device': get_runtime_device(),
        'ocr': 'Tesseract',
        'traffic_light_profile': traffic_light_profile,
        'core_models_ready': MODEL_CONFIG.three_models_ready,
        'optional_models': {
            stop_spec.name: {
                'required': False,
                'enabled': stop_spec.enabled,
                'available': stop_spec.available,
                'status': optional_status,
                'error': optional_error,
            }
        },
        'roles': {
            spec.name: {
                'required': spec.required,
                'available': spec.available,
                'checkpoint': str(spec.checkpoint) if spec.checkpoint else None,
                'architecture': str(spec.architecture) if spec.architecture else None,
                'fallback_checkpoint': str(spec.fallback_checkpoint) if spec.fallback_checkpoint else None,
                'task': spec.task,
                'classes': list(spec.classes),
            }
            for spec in (
                MODEL_CONFIG.vehicle_detector,
                MODEL_CONFIG.traffic_light_detector,
                MODEL_CONFIG.plate_detector,
                MODEL_CONFIG.stop_line_detector,
            )
        },
    }


def write_evidence_image(path: Path, image: np.ndarray) -> None:
    """Atomically write and verify evidence image (safe on Windows Unicode paths)."""
    write_evidence_image_atomic(path, image)


def compute_box_thickness(frame_shape: tuple[int, int, int]) -> int:
    height, width = frame_shape[:2]
    characteristic = max(width, height)
    return max(1, min(3, round(characteristic / 650)))


@lru_cache(maxsize=8)
def get_unicode_font(font_scale: float) -> Any:
    if ImageFont is None:
        return None
    candidates = (
        os.environ.get("TRAFFIC_AI_FONT"),
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\tahoma.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    )
    pixel_size = max(12, int(font_scale * 24))
    for candidate in candidates:
        if candidate:
            try:
                return ImageFont.truetype(candidate, pixel_size)
            except (OSError, IOError):
                continue
    return ImageFont.load_default()


def draw_unicode_text(frame: np.ndarray, text: str, position: tuple[int, int], font_scale: float = 0.48, color: tuple[int, int, int] = (255, 255, 255), thickness: int = 1) -> tuple[int, int]:
    x, y = position
    if Image is None:
        cv2.putText(frame, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color, thickness, cv2.LINE_AA)
        (width, height), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
        return width, height + baseline
    pil_image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    drawing = ImageDraw.Draw(pil_image)
    font = get_unicode_font(font_scale)
    if font is None:
        return 0, 0
    rgb = tuple(reversed(color))
    drawing.text((x, y), text, font=font, fill=rgb, stroke_width=max(0, thickness - 1), stroke_fill=rgb)
    frame[:] = cv2.cvtColor(np.asarray(pil_image), cv2.COLOR_RGB2BGR)
    box = drawing.textbbox((x, y), text, font=font)
    return max(0, box[2] - box[0]), max(0, box[3] - box[1])


def draw_box(frame: np.ndarray, x1: int, y1: int, x2: int, y2: int, label: str, color: tuple[int, int, int]) -> None:
    thickness = compute_box_thickness(frame.shape)
    x1, y1, x2, y2 = map(int, (x1, y1, x2, y2))
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, thickness)

    font_scale = 0.48 if max(frame.shape[:2]) <= 1080 else 0.62
    padding = 4
    if ImageFont is not None:
        font = get_unicode_font(font_scale)
        text_box = font.getbbox(label)
        text_w, text_h = max(0, text_box[2] - text_box[0]), max(0, text_box[3] - text_box[1])
    else:
        font = cv2.FONT_HERSHEY_SIMPLEX
        (text_w, text_h), _ = cv2.getTextSize(label, font, font_scale, thickness)
    box_top = max(0, y1 - text_h - padding * 2)
    box_left = max(0, min(x1, frame.shape[1] - text_w - padding * 2))
    cv2.rectangle(frame, (box_left, box_top), (box_left + text_w + padding * 2, box_top + text_h + padding * 2), (20, 20, 20), -1)
    draw_unicode_text(frame, label, (box_left + padding, box_top + padding), font_scale, color, thickness)


def normalize_signal_detections(
    result: Any,
    *,
    frame_index: int | None = None,
    source_id: str | None = None,
    timestamp: float | None = None,
) -> list[Detection]:
    """Normalize light detections while preserving their raw model identity."""
    aliases = (
        TRAFFIC_LIGHT_V2_CLASS_ALIASES
        if MODEL_CONFIG.traffic_light_detector.classes == TRAFFIC_LIGHT_V2_CLASSES
        else None
    )
    return normalize_result_boxes(
        result,
        frame_index=frame_index,
        source_id=source_id,
        timestamp=timestamp,
        model_type="traffic_light_detector",
        class_aliases=aliases,
    )


def verify_signal_roi_lamp_state(
    frame: np.ndarray | None,
    signal_roi: tuple[int, int, int, int] | None,
) -> tuple[str, float]:
    """Evidence-based lamp luminance & color verifier strictly scoped to a CONFIRMED Signal ROI.

    Never runs on full frames (cannot trigger on tail lights or billboards). Splits the confirmed
    3-bulb housing into its 3 spatial lamp zones (top/mid/bot for vertical, left/mid/right for
    horizontal) and requires a single clearly lit, saturated bulb dominating the two dark bulbs.
    """
    if frame is None or frame.size == 0 or signal_roi is None or len(signal_roi) != 4:
        return "unknown", 0.0
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = (int(round(float(v))) for v in signal_roi)
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    rw, rh = x2 - x1, y2 - y1
    if rw < 12 or rh < 12:
        return "unknown", 0.0
    roi = frame[y1:y2, x1:x2]
    if roi.size == 0:
        return "unknown", 0.0

    # Inset slightly to avoid housing frame reflections
    mx, my = max(1, int(round(rw * 0.06))), max(1, int(round(rh * 0.06)))
    inner = roi[my:max(my + 1, rh - my), mx:max(mx + 1, rw - mx)]
    ih, iw = inner.shape[:2]
    if ih < 6 or iw < 6:
        return "unknown", 0.0

    is_horizontal = iw > ih * 1.15
    if is_horizontal:
        z_size = iw // 3
        if z_size < 3:
            return "unknown", 0.0
        zones = {
            "red": inner[:, 0:z_size],
            "yellow": inner[:, z_size:2 * z_size],
            "green": inner[:, 2 * z_size:iw],
        }
    else:
        z_size = ih // 3
        if z_size < 3:
            return "unknown", 0.0
        zones = {
            "red": inner[0:z_size, :],
            "yellow": inner[z_size:2 * z_size, :],
            "green": inner[2 * z_size:ih, :],
        }

    zone_energy: dict[str, float] = {}
    zone_bright: dict[str, float] = {}
    for color_name, patch in zones.items():
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        h_ch = hsv[:, :, 0].astype(np.int32)
        s_ch = hsv[:, :, 1].astype(np.float32)
        v_ch = hsv[:, :, 2].astype(np.float32)
        lit_mask = (v_ch >= 145.0) & (s_ch >= 70.0)
        b_ch = patch[:, :, 0].astype(np.float32)
        g_ch = patch[:, :, 1].astype(np.float32)
        r_ch = patch[:, :, 2].astype(np.float32)
        if color_name == "red":
            hue_ok = ((h_ch <= 14) | (h_ch >= 160)) & (r_ch >= 160.0) & ((r_ch - g_ch) >= 35.0)
        elif color_name == "yellow":
            hue_ok = (h_ch >= 12) & (h_ch <= 38) & (r_ch >= 165.0) & (g_ch >= 125.0) & ((np.minimum(r_ch, g_ch) - b_ch) >= 45.0)
        else:
            hue_ok = (h_ch >= 42) & (h_ch <= 105) & (g_ch >= 145.0) & ((g_ch - r_ch) >= 25.0)
        matched = lit_mask & hue_ok
        area = float(max(1, patch.shape[0] * patch.shape[1]))
        matched_ratio = float(np.count_nonzero(matched)) / area
        # Weight by brightness of matched pixels
        mean_v = float(np.mean(v_ch[matched])) / 255.0 if np.any(matched) else 0.0
        zone_energy[color_name] = matched_ratio * mean_v
        zone_bright[color_name] = float(np.count_nonzero(lit_mask)) / area

    ranked = sorted(zone_energy.items(), key=lambda kv: kv[1], reverse=True)
    top_color, top_val = ranked[0]
    second_val = ranked[1][1]
    if top_val >= 0.035 and top_val >= max(0.015, second_val * 2.0):
        conf = min(0.88, 0.45 + min(0.43, top_val * 2.5))
        return top_color, round(conf, 3)
    return "unknown", 0.0


def _classify_green_arrow_direction(green_patch: np.ndarray) -> tuple[str, str]:
    return _shared_classify_green_arrow_direction(green_patch)


def analyze_signal_head_aspects(
    frame: np.ndarray | None,
    signal_roi: tuple[int, int, int, int] | None,
    *,
    detections: Sequence[Any] | None = None,
) -> dict[str, Any]:
    return _shared_analyze_signal_head_aspects(frame, signal_roi, detections=detections)


def detect_signal_state(
    result_a: Any,
    signal_roi: tuple[int, int, int, int] | None = None,
    *,
    detections: list[Detection] | None = None,
    frame: np.ndarray | None = None,
) -> str:
    if signal_roi is None:
        return "unknown"
    # Task 33E/33F: Check for multi-aspect signal head (e.g. circular RED + green right-turn arrow).
    # Never allow a co-illuminated green right-turn arrow to override circular RED for straight-through traffic.
    if frame is not None:
        aspects = analyze_signal_head_aspects(frame, signal_roi, detections=detections)
        if aspects.get("multi_aspect") and aspects.get("circular") == "red":
            return "red"
    light_scores = {"red": 0.0, "yellow": 0.0, "green": 0.0, "unknown": 0.0}
    normalized = detections if detections is not None else normalize_signal_detections(result_a)
    for detection in normalized:
        if detection.class_name not in SIGNAL_CLASS_STATES:
            continue
        if signal_roi is not None:
            x1, y1, x2, y2 = detection.bbox
            cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            if not (signal_roi[0] <= cx <= signal_roi[2] and signal_roi[1] <= cy <= signal_roi[3]):
                continue
        state_name = SIGNAL_CLASS_STATES[detection.class_name]
        light_scores[state_name] = max(light_scores.get(state_name, 0.0), detection.confidence)
    candidates = sorted(
        [(score, state) for state, score in light_scores.items() if score >= 0.25 and state != "unknown"],
        reverse=True,
    )
    if len(candidates) == 1:
        return candidates[0][1]
    if len(candidates) >= 2:
        top_score, top_state = candidates[0]
        second_score, _ = candidates[1]
        # Resolve dominant lamp when a weak overlapping secondary class (e.g. countdown/halo)
        # co-fires on the same signal housing, while keeping genuinely ambiguous ties as unknown.
        if top_score >= 0.55 and (top_score - second_score) >= 0.12:
            return top_state
        # Task 18A: When two states conflict in a confirmed ROI, verify which physical bulb is lit.
        if frame is not None:
            lamp_state, lamp_conf = verify_signal_roi_lamp_state(frame, signal_roi)
            if lamp_state in {st for _, st in candidates} and lamp_conf >= 0.50:
                return lamp_state
        return "unknown"
    # Task 18A: When YOLO-B misses a frame inside a confirmed Signal ROI (e.g. horizontal yellow),
    # recover ONLY when a single physical bulb clearly dominates the 3-zone housing.
    if frame is not None:
        lamp_state, lamp_conf = verify_signal_roi_lamp_state(frame, signal_roi)
        if lamp_state in {"red", "yellow", "green"} and lamp_conf >= 0.52:
            return lamp_state
    return "unknown"


def detect_signals_on_confirmed_roi(
    frame: np.ndarray,
    signal_detector: Any,
    signal_roi: tuple[int, int, int, int] | None,
    *,
    imgsz_b: int,
    signal_confidence: float,
    device: str,
    frame_index: int = 0,
    source_id: str = "",
    timestamp: float | None = None,
    padding_ratio: float = 0.20,
    target_min_side: int = 256,
    max_scale: float = 4.0,
) -> tuple[Any | None, list[Detection], dict[str, Any]]:
    """Run YOLO-B on a padded, reasonably upscaled crop of a CONFIRMED signal ROI
    and map detected boxes accurately back to source-frame pixel coordinates.

    Returns empty detections when the ROI/crop is invalid so downstream signal
    evaluation stays strictly UNKNOWN (never promotes UNKNOWN to RED).
    """
    if frame is None or frame.size == 0 or signal_roi is None or len(signal_roi) != 4:
        return None, [], {"mode": "invalid_crop", "crop_box": None, "scale": 1.0}
    height, width = frame.shape[:2]
    rx1, ry1, rx2, ry2 = (int(round(float(v))) for v in signal_roi)
    if rx1 < 0 or ry1 < 0 or rx2 > width or ry2 > height or (rx2 - rx1) < 2 or (ry2 - ry1) < 2:
        return None, [], {"mode": "invalid_crop", "crop_box": None, "scale": 1.0}

    roi_w = rx2 - rx1
    roi_h = ry2 - ry1
    pad_x = max(14, int(round(max(roi_w, roi_h * 0.25) * padding_ratio)))
    pad_y = max(10, int(round(max(roi_h, roi_w * 0.25) * padding_ratio)))
    cx1 = max(0, rx1 - pad_x)
    cy1 = max(0, ry1 - pad_y)
    cx2 = min(width, rx2 + pad_x)
    cy2 = min(height, ry2 + pad_y)
    crop = frame[cy1:cy2, cx1:cx2]
    if crop is None or crop.size == 0:
        return None, [], {"mode": "invalid_crop", "crop_box": None, "scale": 1.0}

    crop_h, crop_w = crop.shape[:2]
    min_side = min(crop_w, crop_h)
    max_side = max(crop_w, crop_h)
    if min_side < target_min_side:
        scale = min(max_scale, target_min_side / float(min_side), max(float(imgsz_b), 640.0) / float(max_side))
    else:
        scale = 1.0
    if scale > 1.05:
        resized_w = max(2, int(round(crop_w * scale)))
        resized_h = max(2, int(round(crop_h * scale)))
        crop_input = cv2.resize(crop, (resized_w, resized_h), interpolation=cv2.INTER_CUBIC)
    else:
        scale = 1.0
        crop_input = crop

    inv_x = crop_w / float(crop_input.shape[1])
    inv_y = crop_h / float(crop_input.shape[0])
    # Task 18A: 320px ROI inference caused -15% recall loss on small signals (388) and spurious yellow
    # co-detections (398/420); 480px preserves small-lamp accuracy while remaining faster than 640px.
    roi_imgsz = min(int(imgsz_b), 480) if int(imgsz_b) >= 480 else int(imgsz_b)
    predict_kwargs: dict[str, Any] = {
        "source": crop_input,
        "imgsz": roi_imgsz,
        "conf": signal_confidence,
        "verbose": False,
        "device": device,
    }
    if device.startswith("cuda"):
        predict_kwargs["half"] = True
    crop_result = signal_detector.predict(**predict_kwargs)[0]
    crop_detections = normalize_signal_detections(
        crop_result,
        frame_index=frame_index,
        source_id=source_id,
        timestamp=timestamp,
    )
    # Task 14D / Task 34B: Horizontal overhead gantry ROIs (width > 1.25 * height) align with
    # vertical-trained YOLO-B geometry (Red-top / Yellow-mid / Green-bottom) when rotated 90° CW.
    # Benchmark (Task 34B): ROI 2x + 90° CW lifts horizontal IoU>=0.50 recall to 100% and class
    # accuracy from 86.7% -> 100.0% with 0 FP, while leaving vertical ROIs completely untouched.
    is_real_detector = hasattr(signal_detector, "model")
    best_upright_conf = max((d.confidence for d in crop_detections), default=0.0)
    if is_real_detector and roi_w > roi_h * 1.25:
        rot_cw = cv2.rotate(crop_input, cv2.ROTATE_90_CLOCKWISE)
        rot_kwargs = {**predict_kwargs, "source": rot_cw}
        rot_result = signal_detector.predict(**rot_kwargs)[0]
        rot_dets = normalize_signal_detections(
            rot_result,
            frame_index=frame_index,
            source_id=source_id,
            timestamp=timestamp,
        )
        if rot_dets:
            in_h = float(crop_input.shape[0])
            remapped_rot: list[Detection] = []
            for rdet in rot_dets:
                rx1, ry1, rx2, ry2 = rdet.bbox
                # Inverse of ROTATE_90_CLOCKWISE: orig_x = rot_y, orig_y = orig_h - 1 - rot_x
                ux1, ux2 = sorted((ry1, ry2))
                uy1, uy2 = sorted(((in_h - 1.0) - rx2, (in_h - 1.0) - rx1))
                remapped_rot.append(
                    Detection(
                        class_id=rdet.class_id,
                        class_name=rdet.class_name,
                        confidence=rdet.confidence,
                        bbox=(ux1, uy1, ux2, uy2),
                        track_id=rdet.track_id,
                        frame_index=rdet.frame_index,
                        source_id=rdet.source_id,
                        timestamp=rdet.timestamp,
                        raw_class_name=rdet.raw_class_name,
                        model_type=rdet.model_type,
                        coordinate_space=rdet.coordinate_space,
                    )
                )
            best_rot_conf = max(d.confidence for d in remapped_rot)
            if best_rot_conf >= 0.35 or best_rot_conf > best_upright_conf:
                crop_detections = remapped_rot

    mapped: list[Detection] = []
    for det in crop_detections:
        bx1, by1, bx2, by2 = det.bbox
        fx1 = max(0.0, min(float(width), cx1 + bx1 * inv_x))
        fy1 = max(0.0, min(float(height), cy1 + by1 * inv_y))
        fx2 = max(0.0, min(float(width), cx1 + bx2 * inv_x))
        fy2 = max(0.0, min(float(height), cy1 + by2 * inv_y))
        if fx2 <= fx1 or fy2 <= fy1:
            continue
        mapped.append(
            Detection(
                class_id=det.class_id,
                class_name=det.class_name,
                confidence=det.confidence,
                bbox=(fx1, fy1, fx2, fy2),
                track_id=det.track_id,
                frame_index=det.frame_index,
                source_id=det.source_id,
                timestamp=det.timestamp,
                raw_class_name=det.raw_class_name,
                model_type=det.model_type,
                coordinate_space="source_frame_pixels_xyxy",
            )
        )

    # Task 14D Blocker B: When a real detector emits a low-confidence single-frame tie between
    # competing lamp states (e.g. red=0.27 vs green=0.28 from a countdown digit / reflection inside
    # the confirmed ROI), disambiguate via actual illuminated HSV lamp pixels in each detected box.
    if is_real_detector and len(mapped) >= 2:
        state_best: dict[str, Detection] = {}
        for d in mapped:
            st = SIGNAL_CLASS_STATES.get(d.class_name)
            if st in {"red", "yellow", "green"}:
                if st not in state_best or d.confidence > state_best[st].confidence:
                    state_best[st] = d
        if len(state_best) >= 2:
            ranked = sorted(state_best.items(), key=lambda item: item[1].confidence, reverse=True)
            top_st, top_det = ranked[0]
            sec_st, sec_det = ranked[1]
            if max(top_det.confidence, sec_det.confidence) < 0.45 and abs(top_det.confidence - sec_det.confidence) <= 0.08:
                def _lamp_illumination_ratio(box_xyxy: tuple[float, float, float, float], color_name: str) -> float:
                    lx1, ly1 = max(0, int(round(box_xyxy[0]))), max(0, int(round(box_xyxy[1])))
                    lx2, ly2 = min(width, int(round(box_xyxy[2]))), min(height, int(round(box_xyxy[3])))
                    patch = frame[ly1:ly2, lx1:lx2]
                    if patch is None or patch.size == 0:
                        return 0.0
                    hsv_p = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
                    h_ch, s_ch, v_ch = hsv_p[:, :, 0], hsv_p[:, :, 1], hsv_p[:, :, 2]
                    if color_name == "red":
                        mask = (((h_ch <= 14) | (h_ch >= 165)) & (s_ch >= 70) & (v_ch >= 120))
                    elif color_name == "green":
                        mask = ((h_ch >= 38) & (h_ch <= 92) & (s_ch >= 70) & (v_ch >= 120))
                    else:
                        mask = ((h_ch >= 15) & (h_ch <= 37) & (s_ch >= 70) & (v_ch >= 120))
                    return float(np.mean(mask))

                top_illum = _lamp_illumination_ratio(top_det.bbox, top_st)
                sec_illum = _lamp_illumination_ratio(sec_det.bbox, sec_st)
                if top_illum >= 0.04 and top_illum >= sec_illum * 2.0:
                    mapped = [d for d in mapped if SIGNAL_CLASS_STATES.get(d.class_name) == top_st]
                elif sec_illum >= 0.04 and sec_illum >= top_illum * 2.0:
                    mapped = [d for d in mapped if SIGNAL_CLASS_STATES.get(d.class_name) == sec_st]

    return crop_result, mapped, {
        "mode": "confirmed_roi_crop",
        "crop_box": [cx1, cy1, cx2, cy2],
        "input_size": [int(crop_input.shape[1]), int(crop_input.shape[0])],
        "scale": round(float(scale), 3),
    }


def evaluate_violation_event(signal_state: str, crossed_stop_line: bool, already_recorded: bool, track_is_stable: bool) -> bool:
    return evaluate_violation_event_core(signal_state, crossed_stop_line, already_recorded, track_is_stable)


def _draw_dashed_line(
    frame: np.ndarray,
    pt1: tuple[int, int],
    pt2: tuple[int, int],
    color: tuple[int, int, int],
    thickness: int = 2,
    dash_len: int = 12,
    gap_len: int = 8,
) -> None:
    """Draw a clean dashed line segment for candidate stop-lines and review polygons."""
    x1, y1 = float(pt1[0]), float(pt1[1])
    x2, y2 = float(pt2[0]), float(pt2[1])
    dist = math.hypot(x2 - x1, y2 - y1)
    if dist < 2.0:
        return
    step = float(max(4, dash_len + gap_len))
    dx, dy = (x2 - x1) / dist, (y2 - y1) / dist
    pos = 0.0
    while pos < dist:
        end_pos = min(dist, pos + float(dash_len))
        p_start = (int(round(x1 + dx * pos)), int(round(y1 + dy * pos)))
        p_end = (int(round(x1 + dx * end_pos)), int(round(y1 + dy * end_pos)))
        cv2.line(frame, p_start, p_end, color, thickness, cv2.LINE_AA)
        pos += step


def _draw_dashed_polygon(
    frame: np.ndarray,
    points: Sequence[tuple[int, int]],
    color: tuple[int, int, int],
    thickness: int = 2,
) -> None:
    if len(points) < 2:
        return
    count = len(points)
    for idx in range(count):
        _draw_dashed_line(frame, points[idx], points[(idx + 1) % count], color, thickness=thickness, dash_len=10, gap_len=7)


def draw_traffic_zone(
    frame: np.ndarray,
    stop_line_ratio: float = DEFAULT_STOP_LINE_RATIO,
    *,
    stop_line: StopLineConfig | None = None,
) -> tuple[int, int, int]:
    height, width = frame.shape[:2]
    config = stop_line or StopLineConfig(stop_line_ratio=stop_line_ratio, enabled=False)
    stop_y = config.y_for_height(height)
    if not config.enabled:
        return stop_y, 0, 0
    x1 = config.stop_line_x1
    x2 = config.stop_line_x2
    y1 = config.stop_line_y1 if config.stop_line_y1 is not None else stop_y
    y2 = config.stop_line_y2 if config.stop_line_y2 is not None else stop_y
    stop_y = int((y1 + y2) / 2)
    # Task 32 §VI.C: draw 1 crisp, thin red-orange Stop-line (no clutter text in clean mode).
    cv2.line(frame, (x1, y1), (x2, y2), (0, 35, 255), 3, cv2.LINE_AA)
    return stop_y, x1, x2


def _violation_vehicle_type_label(class_name: str) -> str:
    mapping = {
        "car": "Car",
        "motorcycle": "Motorcycle",
        "motorbike": "Motorcycle",
        "bus": "Bus",
        "truck": "Truck",
    }
    return f"Loại: {mapping.get(str(class_name or '').strip().lower(), 'Car')}"


def draw_confirmed_violation_annotation(
    annotated: np.ndarray,
    *,
    bbox: tuple[float, float, float, float],
    class_name: str,
    track_id: int | None,
    plate_crop: np.ndarray | None,
    plate_text: str | None,
    corridor_id: str | None = None,
    violation_id: int | str | None = None,
    plate_bbox: Sequence[int] | None = None,
    show_debug: bool = False,
) -> dict[str, Any]:
    """Render the mandatory red-light violation visual layout for ONE confirmed violating vehicle.

    Strict visual acceptance rules (Task 14B Section III):
      1. Red bounding box around the entire vehicle + road-contact point marker.
      2. Red label 'Vượt đèn đỏ' (optional English 'RED-LIGHT VIOLATION') above the bounding box.
      3. Yellow label 'Loại: Car | Motorcycle | Bus | Truck'.
      4. Enlarged plate crop inset from THIS vehicle's own best frame, framed inside or above bbox.
      5. OCR text ('OCR: <plate>' or 'OCR: UNKNOWN') directly below the enlarged plate crop inset.
    Never called unless ViolationEngine has confirmed a valid red-light violation.
    """
    fh, fw = annotated.shape[:2]
    raw_x1 = max(0, min(fw - 1, int(round(bbox[0]))))
    raw_y1 = max(0, min(fh - 1, int(round(bbox[1]))))
    raw_x2 = max(raw_x1 + 1, min(fw - 1, int(round(bbox[2]))))
    raw_y2 = max(raw_y1 + 1, min(fh - 1, int(round(bbox[3]))))
    raw_bw = raw_x2 - raw_x1
    raw_bh = raw_y2 - raw_y1
    # Task 18 Section G: visual-only 9% symmetric padding so the red alert frame clearly
    # encompasses the violating vehicle without altering tracking/violation geometry.
    pad_x = max(4, int(round(raw_bw * 0.09)))
    pad_y = max(4, int(round(raw_bh * 0.09)))
    x1 = max(0, raw_x1 - pad_x)
    y1 = max(0, raw_y1 - pad_y)
    x2 = min(fw - 1, raw_x2 + pad_x)
    y2 = min(fh - 1, raw_y2 + pad_y)
    bw = x2 - x1
    bh = y2 - y1

    # 1. Red bounding box around entire violating vehicle + exact road-contact point marker
    cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 0, 255), 3)
    cx_pt = int(round((raw_x1 + raw_x2) / 2.0))
    cv2.circle(annotated, (cx_pt, raw_y2), 5, (255, 255, 255), -1, cv2.LINE_AA)
    cv2.circle(annotated, (cx_pt, raw_y2), 3, (0, 0, 255), -1, cv2.LINE_AA)

    # Optional separate plate detection box inside vehicle when available on this frame
    if plate_bbox and len(plate_bbox) == 4:
        px1 = max(0, min(fw - 1, int(plate_bbox[0])))
        py1 = max(0, min(fh - 1, int(plate_bbox[1])))
        px2 = max(px1 + 1, min(fw - 1, int(plate_bbox[2])))
        py2 = max(py1 + 1, min(fh - 1, int(plate_bbox[3])))
        cv2.rectangle(annotated, (px1, py1), (px2, py2), (0, 255, 255), 2)

    # 2 & 3. Above bounding box: crisp readable 'VƯỢT ĐÈN ĐỎ | ID | Loại' (clamped inside frame)
    type_label = _violation_vehicle_type_label(class_name)
    ocr_clean = str(plate_text or "UNKNOWN").strip() or "UNKNOWN"
    has_recognized_plate = ocr_clean.upper() not in {"UNKNOWN", "N/A", ""}
    meta_suffix = f" · ID: {track_id}" if track_id is not None else ""
    if violation_id is not None:
        meta_suffix += f" · #{violation_id}"
    header_line1 = f"Vượt đèn đỏ{meta_suffix}"
    header_line2 = f"{type_label} · {corridor_id}" if (show_debug and corridor_id) else type_label

    lbl_x = max(4, min(fw - 230, x1))
    strip_h = 50
    strip_w = min(fw - lbl_x - 2, max(225, bw))
    if y1 >= strip_h + 6:
        strip_y1 = y1 - strip_h - 4
    else:
        strip_y1 = max(4, y1 + 4)
    strip_y2 = min(fh - 2, strip_y1 + strip_h)
    overlay_bg = annotated.copy()
    cv2.rectangle(overlay_bg, (lbl_x, strip_y1), (lbl_x + strip_w, strip_y2), (18, 18, 24), -1)
    cv2.addWeighted(overlay_bg, 0.80, annotated, 0.20, 0.0, annotated)
    cv2.rectangle(annotated, (lbl_x, strip_y1), (lbl_x + strip_w, strip_y2), (0, 0, 255), 2)

    draw_unicode_text(annotated, header_line1, (lbl_x + 8, strip_y1 + 3), 0.60, (60, 60, 255), 2)
    draw_unicode_text(annotated, header_line2, (lbl_x + 8, strip_y1 + 26), 0.54, (0, 255, 255), 2)

    # 4 & 5. Task 32 §VI.D: ONLY draw plate crop inset when OCR actually recognized a valid plate
    # (or in Admin Debug mode) — NEVER paste 'OCR: UNKNOWN' over the violating vehicle in clean mode!
    inset_rect: list[int] | None = None
    ocr_label = f"OCR: {ocr_clean}"
    if (has_recognized_plate or show_debug) and isinstance(plate_crop, np.ndarray) and plate_crop.size > 0 and plate_crop.shape[0] >= 4 and plate_crop.shape[1] >= 4:
        ph, pw = plate_crop.shape[:2]
        target_w = max(92, min(168, int(round(max(bw * 0.72, pw * 2.0)))))
        scale = target_w / float(pw)
        target_h = max(34, min(92, int(round(ph * scale))))
        enlarged = cv2.resize(plate_crop, (target_w, target_h), interpolation=cv2.INTER_CUBIC)
        if enlarged.ndim == 2:
            enlarged = cv2.cvtColor(enlarged, cv2.COLOR_GRAY2BGR)
        ocr_bar_h = 24
        card_w = target_w + 8
        card_h = target_h + ocr_bar_h + 8
        if strip_y1 >= card_h + 6:
            card_x = max(4, min(fw - card_w - 4, x1))
            card_y = strip_y1 - card_h - 4
        elif x2 + card_w + 8 < fw:
            card_x = x2 + 6
            card_y = max(4, min(fh - card_h - 4, y1))
        else:
            card_x = max(4, min(fw - card_w - 4, x1 + max(4, (bw - card_w) // 2)))
            card_y = max(4, min(fh - card_h - 4, y1 + 6))
        cv2.rectangle(annotated, (card_x, card_y), (card_x + card_w, card_y + card_h), (20, 20, 28), -1)
        cv2.rectangle(annotated, (card_x, card_y), (card_x + card_w, card_y + card_h), (0, 255, 255), 2)
        iy1, ix1 = card_y + 4, card_x + 4
        iy2, ix2 = min(fh, iy1 + target_h), min(fw, ix1 + target_w)
        annotated[iy1:iy2, ix1:ix2] = enlarged[: (iy2 - iy1), : (ix2 - ix1)]
        draw_unicode_text(
            annotated,
            ocr_label,
            (card_x + 6, min(fh - 20, card_y + target_h + 6)),
            0.46,
            (255, 255, 255),
            2,
        )
        inset_rect = [card_x, card_y, card_x + card_w, card_y + card_h]
    elif show_debug:
        ocr_y = min(fh - 22, strip_y2 + 2)
        draw_unicode_text(annotated, ocr_label, (lbl_x + 4, ocr_y), 0.46, (255, 255, 255), 2)

    return {
        "bbox": [x1, y1, x2, y2],
        "raw_bbox": [raw_x1, raw_y1, raw_x2, raw_y2],
        "contact_point": [cx_pt, raw_y2],
        "header_line1": header_line1,
        "header_line2": header_line2,
        "ocr_display": ocr_clean,
        "ocr_label": ocr_label,
        "inset_rect": inset_rect,
        "corridor_id": corridor_id,
    }


def classify_vehicle_name(class_name: str) -> str:
    return class_name if class_name in VEHICLE_CLASSES else "car"


def _is_auxiliary_blue_placard(
    crop: np.ndarray,
    *,
    bbox: tuple[int, int, int, int],
    vehicle_shape: tuple[int, ...],
    conf: float,
) -> tuple[bool, dict[str, float]]:
    """Detect auxiliary student-driver / bumper placards (e.g. teal/blue 'TẬP LÁI' sign).

    Evaluates the unpadded interior of the detected box so white bumper padding cannot
    dilute placard saturation. Never blindly rejects high-confidence government plates.
    """
    if crop is None or crop.size == 0 or crop.ndim != 3:
        return False, {"blue_ratio": 0.0, "white_ratio": 0.0, "rel_y": 0.0}
    vh = max(1, int(vehicle_shape[0]))
    rel_y = ((bbox[1] + bbox[3]) / 2.0) / float(vh)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h_ch, s_ch, v_ch = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    # Covers both royal-blue and teal/cyan-blue 'TẬP LÁI' signs under CCTV white balance.
    blue_ratio = float(np.mean((h_ch >= 80) & (h_ch <= 138) & (s_ch >= 60) & (v_ch >= 40)))
    white_ratio = float(np.mean((s_ch <= 75) & (v_ch >= 120)))
    is_aux = bool(blue_ratio >= 0.30 and conf < 0.65 and rel_y >= 0.76)
    return is_aux, {
        "blue_ratio": round(blue_ratio, 3),
        "white_ratio": round(white_ratio, 3),
        "rel_y": round(rel_y, 3),
    }


def _locate_white_plate_above_placard(
    vehicle_crop: np.ndarray,
    placard_bbox: tuple[int, int, int, int],
) -> tuple[np.ndarray, tuple[int, int, int, int]] | None:
    """When a low bumper auxiliary sign (e.g. teal/blue 'TẬP LÁI') is rejected, locate the
    genuine license plate directly above it on the rear trunk using dark-character black-hat
    stroke clustering (works cleanly even on white-bodied vehicles).
    """
    if vehicle_crop is None or vehicle_crop.size == 0 or vehicle_crop.ndim != 3:
        return None
    vh, vw = vehicle_crop.shape[:2]
    px1, py1, px2, py2 = placard_bbox
    pw = max(12, px2 - px1)
    ph = max(10, py2 - py1)
    sx1 = max(0, int(round(px1 - max(8.0, pw * 0.18))))
    sx2 = min(vw, int(round(px2 + max(8.0, pw * 0.18))))
    sy1 = max(int(vh * 0.35), int(round(py1 - ph * 1.65)))
    sy2 = min(vh, max(sy1 + 12, int(round(py1 - 2))))
    if sx2 - sx1 < 24 or sy2 - sy1 < 16:
        return None
    strip = vehicle_crop[sy1:sy2, sx1:sx2]
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    # Black-hat highlights dark alphanumeric character strokes on a bright white/yellow plate.
    bh_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5))
    blackhat = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, bh_kernel)
    _, thresh = cv2.threshold(blackhat, 22, 255, cv2.THRESH_BINARY)
    close_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (13, 7))
    closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, close_kernel)
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best_score = 0.0
    best_rect: tuple[int, int, int, int] | None = None
    placard_cx = (px1 + px2) / 2.0
    for cnt in contours:
        rx, ry, rw, rh = cv2.boundingRect(cnt)
        if rw < 24 or rh < 12 or rw > int(vw * 0.55) or rh > int(vh * 0.30):
            continue
        aspect = rw / float(rh)
        if not (1.0 <= aspect <= 4.8):
            continue
        sub_hsv = hsv[ry:ry + rh, rx:rx + rw]
        sub_gray = gray[ry:ry + rh, rx:rx + rw]
        if sub_gray.size == 0:
            continue
        b_ratio = float(np.mean((sub_hsv[:, :, 0] >= 80) & (sub_hsv[:, :, 0] <= 138) & (sub_hsv[:, :, 1] >= 60)))
        if b_ratio >= 0.15:
            continue
        w_ratio = float(np.mean((sub_hsv[:, :, 1] <= 85) & (sub_hsv[:, :, 2] >= 115)))
        contrast = float(np.std(sub_gray))
        if w_ratio < 0.30 or contrast < 18.0:
            continue
        gx1, gy1, gx2, gy2 = sx1 + rx, sy1 + ry, sx1 + rx + rw, sy1 + ry + rh
        cand_cx = (gx1 + gx2) / 2.0
        horiz_align = max(0.2, 1.0 - abs(cand_cx - placard_cx) / max(1.0, float(vw) * 0.35))
        score = float(cv2.contourArea(cnt)) * w_ratio * contrast * horiz_align
        if score > best_score:
            best_score = score
            best_rect = (gx1, gy1, gx2, gy2)
    if best_rect is None:
        return None
    bx1, by1, bx2, by2 = best_rect
    pad_x = max(3, int((bx2 - bx1) * 0.08))
    pad_y = max(4, int((by2 - by1) * 0.25))
    cx1, cy1 = max(0, bx1 - pad_x), max(0, by1 - pad_y)
    cx2, cy2 = min(vw, bx2 + pad_x), min(py1 - 1, by2 + pad_y)
    if cy2 <= cy1 + 8 or cx2 <= cx1 + 16:
        return None
    plate_img = vehicle_crop[cy1:cy2, cx1:cx2]
    if plate_img is None or plate_img.size == 0:
        return None
    return plate_img.copy(), (int(cx1), int(cy1), int(cx2), int(cy2))


def detect_plate_crop_with_bbox(
    frame: np.ndarray,
    plate_detector: YOLO,
    device: str,
) -> tuple[str, float, np.ndarray | None, tuple[int, int, int, int] | None]:
    if frame is None or frame.size == 0:
        return "UNKNOWN", 0.0, None, None

    plate_result = plate_detector.predict(source=frame, imgsz=640, conf=0.18, verbose=False, device=device)[0]

    candidates: list[tuple[float, tuple[int, int, int, int], np.ndarray]] = []
    rejected_placards: list[tuple[float, tuple[int, int, int, int]]] = []
    fh, fw = frame.shape[:2]
    for box in getattr(plate_result, "boxes", []) or []:
        conf = float(box.conf[0]) if len(box.conf) else 0.0
        if conf < 0.12:
            continue
        x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
        ix1, iy1 = max(0, x1), max(0, y1)
        ix2, iy2 = min(fw, x2), min(fh, y2)
        unpadded_crop = frame[iy1:iy2, ix1:ix2]
        pad_x = max(2, int((x2 - x1) * 0.08))
        pad_y = max(2, int((y2 - y1) * 0.15))
        cx1 = max(0, x1 - pad_x)
        cy1 = max(0, y1 - pad_y)
        cx2 = min(fw, x2 + pad_x)
        cy2 = min(fh, y2 + pad_y)
        crop = frame[cy1:cy2, cx1:cx2]
        if crop.size == 0 or unpadded_crop.size == 0:
            continue
        # Task 14D Blocker C4: Reject low-confidence teal/blue bumper auxiliary signs (e.g. 'TẬP LÁI')
        # using the unpadded interior so white car paint padding cannot dilute placard saturation.
        is_aux, _aux_meta = _is_auxiliary_blue_placard(
            unpadded_crop,
            bbox=(x1, y1, x2, y2),
            vehicle_shape=frame.shape,
            conf=conf,
        )
        if is_aux:
            rejected_placards.append((conf, (x1, y1, x2, y2)))
            continue
        candidates.append((conf, (int(x1), int(y1), int(x2), int(y2)), crop))

    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        best_conf, best_bbox, best_crop = candidates[0]
        return "UNKNOWN", best_conf, best_crop, best_bbox

    # If the only YOLO-C detection was a rejected blue bumper placard (e.g. 'TẬP LÁI'),
    # check directly above it on the rear trunk for the actual white license plate.
    if rejected_placards:
        rejected_placards.sort(key=lambda item: item[0], reverse=True)
        placard_conf, placard_box = rejected_placards[0]
        recovered = _locate_white_plate_above_placard(frame, placard_box)
        if recovered is not None:
            rec_crop, rec_bbox = recovered
            return "UNKNOWN", round(min(0.45, placard_conf), 4), rec_crop, rec_bbox

    return "UNKNOWN", 0.0, None, None


def estimate_plate_from_crop(frame: np.ndarray, plate_detector: YOLO, device: str) -> tuple[str, float, np.ndarray | None]:
    text, best_conf, crop, _bbox = detect_plate_crop_with_bbox(frame, plate_detector, device)
    return text, best_conf, crop


def configure_tesseract_if_available() -> str:
    candidates = [
        os.environ.get("TESSERACT_BIN"),
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        r"D:\Tesseract-OCR\tesseract.exe",
    ]

    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if path.exists():
            try:
                import pytesseract  # type: ignore

                pytesseract.pytesseract.tesseract_cmd = str(path)
                return str(path)
            except Exception:
                continue
    return ""


def _normalize_ocr_text(raw: str) -> str:
    return normalize_ocr_text_safe(raw)


def _is_valid_plate_format(value: str) -> bool:
    return is_safe_ocr_plate_format(value)


def _box_iou(first: tuple[float, float, float, float], second: tuple[float, float, float, float]) -> float:
    ax1, ay1, ax2, ay2 = first
    bx1, by1, bx2, by2 = second
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    intersection = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    first_area = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    second_area = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def associate_plate_to_vehicle(
    plate_detection: Detection,
    vehicle_detections: list[Detection],
) -> Detection | None:
    """Associate a plate with one vehicle using geometry, never OCR text."""

    px1, py1, px2, py2 = plate_detection.bbox
    pcx, pcy = (px1 + px2) / 2.0, (py1 + py2) / 2.0
    best: tuple[float, Detection] | None = None
    for vehicle in vehicle_detections:
        if vehicle.class_name not in VEHICLE_CLASSES:
            continue
        vx1, vy1, vx2, vy2 = vehicle.bbox
        width = max(1.0, vx2 - vx1)
        height = max(1.0, vy2 - vy1)
        expanded = (vx1 - width * 0.15, vy1 - height * 0.20, vx2 + width * 0.15, vy2 + height * 0.20)
        center_inside = expanded[0] <= pcx <= expanded[2] and expanded[1] <= pcy <= expanded[3]
        overlap = _box_iou(plate_detection.bbox, vehicle.bbox)
        if not center_inside and overlap < 0.01:
            continue
        # Center containment is the strongest signal; IoU breaks ties when
        # vehicles overlap in a crowded scene.
        score = (3.0 if center_inside else 0.0) + min(1.5, overlap * 10.0)
        if best is None or score > best[0]:
            best = (score, vehicle)
    return best[1] if best is not None and best[0] >= 1.5 else None


class TrackCropBuffer:
    """Bounded per-track / per-journey buffer retaining the sharpest, least-occluded vehicle crops."""

    def __init__(
        self,
        *,
        max_crops_per_track: int = 20,
        max_tracks: int = 64,
        max_age_frames: int = 90,
        min_crop_width: int = 24,
        min_crop_height: int = 24,
    ) -> None:
        self.max_crops_per_track = max(1, int(max_crops_per_track))
        self.max_tracks = max(4, int(max_tracks))
        self.max_age_frames = max(10, int(max_age_frames))
        self.min_crop_width = max(8, int(min_crop_width))
        self.min_crop_height = max(8, int(min_crop_height))
        self._by_track: dict[int, list[dict[str, Any]]] = {}
        self._by_journey: dict[int, list[dict[str, Any]]] = {}
        self._last_seen_track: dict[int, int] = {}
        self._last_seen_journey: dict[int, int] = {}

    @staticmethod
    def score_crop(
        crop: np.ndarray,
        bbox: tuple[float, float, float, float],
        frame_shape: tuple[int, ...],
        *,
        detection_conf: float = 1.0,
        other_bboxes: list[tuple[float, float, float, float]] | None = None,
    ) -> float:
        if crop is None or crop.size == 0:
            return 0.0
        ch, cw = crop.shape[:2]
        if cw < 16 or ch < 16:
            return 0.0
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
        lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        sharpness_factor = min(3.0, math.log1p(max(0.0, lap_var)) / 3.0 + 0.15)
        area = float(cw * ch)
        size_factor = min(4.0, math.sqrt(area) / 64.0)
        fh, fw = int(frame_shape[0]), int(frame_shape[1])
        x1, y1, x2, y2 = bbox
        touches = sum((x1 <= 2, y1 <= 2, x2 >= fw - 2, y2 >= fh - 2))
        border_factor = max(0.35, 1.0 - 0.25 * touches)
        max_overlap = 0.0
        if other_bboxes:
            for other in other_bboxes:
                max_overlap = max(max_overlap, _box_iou(bbox, other))
        occlusion_factor = max(0.30, 1.0 - max(0.0, max_overlap - 0.15) * 1.2)
        conf_factor = max(0.2, min(1.0, float(detection_conf)))
        return round(size_factor * sharpness_factor * border_factor * occlusion_factor * conf_factor, 4)

    def _insert(self, bucket: dict[int, list[dict[str, Any]]], key: int, entry: dict[str, Any]) -> None:
        items = bucket.setdefault(key, [])
        # Task 33E/33F: Keep at most 1 highest-scoring crop per 2-frame temporal bucket so a brief
        # headlight/streetlight glare burst cannot monopolize all buffer slots while retaining
        # dense multi-frame coverage for sub-pixel aligned temporal median OCR.
        entry_slot = int(entry["frame_index"]) // 2
        kept: list[dict[str, Any]] = []
        replaced = False
        for existing in items:
            if int(existing["frame_index"]) // 2 == entry_slot:
                if entry["score"] >= existing["score"]:
                    kept.append(entry)
                else:
                    kept.append(existing)
                replaced = True
            else:
                kept.append(existing)
        if not replaced:
            kept.append(entry)
        kept.sort(key=lambda item: (item["score"], item["frame_index"]), reverse=True)
        bucket[key] = kept[: self.max_crops_per_track]

    def record(
        self,
        *,
        track_id: int,
        journey_id: int | None,
        frame_index: int,
        frame: np.ndarray,
        bbox: tuple[float, float, float, float],
        detection_conf: float = 1.0,
        other_bboxes: list[tuple[float, float, float, float]] | None = None,
    ) -> float:
        fh, fw = frame.shape[:2]
        x1 = max(0, int(round(bbox[0])))
        y1 = max(0, int(round(bbox[1])))
        x2 = min(fw, int(round(bbox[2])))
        y2 = min(fh, int(round(bbox[3])))
        if (x2 - x1) < self.min_crop_width or (y2 - y1) < self.min_crop_height:
            return 0.0
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return 0.0
        score = self.score_crop(crop, bbox, frame.shape, detection_conf=detection_conf, other_bboxes=other_bboxes)
        if score <= 0.0:
            return 0.0
        entry = {
            "track_id": int(track_id),
            "journey_id": int(journey_id) if journey_id is not None else None,
            "frame_index": int(frame_index),
            "score": score,
            "bbox": (x1, y1, x2, y2),
            "crop": crop.copy(),
        }
        self._insert(self._by_track, int(track_id), entry)
        self._last_seen_track[int(track_id)] = int(frame_index)
        if journey_id is not None:
            self._insert(self._by_journey, int(journey_id), entry)
            self._last_seen_journey[int(journey_id)] = int(frame_index)
        return score

    def get_best_crops(self, *, track_id: int, journey_id: int | None = None, limit: int = 4) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        if journey_id is not None and int(journey_id) in self._by_journey:
            candidates.extend(self._by_journey[int(journey_id)])
        if int(track_id) in self._by_track:
            candidates.extend(self._by_track[int(track_id)])
        seen_frames: set[int] = set()
        unique: list[dict[str, Any]] = []
        for item in sorted(candidates, key=lambda entry: (entry["score"], entry["frame_index"]), reverse=True):
            if item["frame_index"] in seen_frames:
                continue
            seen_frames.add(item["frame_index"])
            unique.append(item)
            if len(unique) >= max(1, int(limit)):
                break
        return unique

    def prune(self, current_frame_index: int) -> None:
        for tid, last_seen in list(self._last_seen_track.items()):
            if current_frame_index - last_seen > self.max_age_frames:
                self._last_seen_track.pop(tid, None)
                self._by_track.pop(tid, None)
        for jid, last_seen in list(self._last_seen_journey.items()):
            if current_frame_index - last_seen > self.max_age_frames:
                self._last_seen_journey.pop(jid, None)
                self._by_journey.pop(jid, None)
        if len(self._by_track) > self.max_tracks:
            oldest = sorted(self._last_seen_track.items(), key=lambda pair: pair[1])[: len(self._by_track) - self.max_tracks]
            for tid, _ in oldest:
                self._last_seen_track.pop(tid, None)
                self._by_track.pop(tid, None)
        if len(self._by_journey) > self.max_tracks:
            oldest = sorted(self._last_seen_journey.items(), key=lambda pair: pair[1])[: len(self._by_journey) - self.max_tracks]
            for jid, _ in oldest:
                self._last_seen_journey.pop(jid, None)
                self._by_journey.pop(jid, None)


OCR_TESSERACT_WHITELIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-."
OCR_MIN_PLATE_WIDTH = 28
OCR_MIN_PLATE_HEIGHT = 12
OCR_MIN_PLATE_AREA = 480
OCR_CONFIDENCE_FLOOR = 0.55
OCR_EARLY_EXIT_CONFIDENCE = 0.70
OCR_AMBIGUITY_CONF_MARGIN = 0.08


def _deskew_plate_crop(crop: np.ndarray) -> tuple[np.ndarray, float]:
    """Lightly deskew a tilted plate crop using minAreaRect only when angle is reliable.

    Straight plates (|angle| < 2.5 deg) or noisy/low-confidence shapes are returned untouched.
    Uses clean white border fill instead of BORDER_REPLICATE so dark fenders do not smear.
    """
    if crop is None or crop.size == 0:
        return crop, 0.0
    h, w = crop.shape[:2]
    if w < 40 or h < 16:
        return crop, 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 50, 150)
    ys, xs = np.nonzero(edges)
    if len(xs) < 25:
        return crop, 0.0
    coords = np.column_stack((xs, ys)).astype(np.float32)
    rect = cv2.minAreaRect(coords)
    (_cx, _cy), (rw, rh), raw_angle = rect
    if rw <= 1.0 or rh <= 1.0:
        return crop, 0.0
    long_side = max(rw, rh)
    short_side = min(rw, rh)
    if long_side / short_side < 1.25:
        return crop, 0.0
    coverage = (rw * rh) / float(max(1, w * h))
    if coverage < 0.20:
        return crop, 0.0
    angle = float(raw_angle)
    if rw < rh:
        angle = angle + 90.0
    while angle > 45.0:
        angle -= 90.0
    while angle <= -45.0:
        angle += 90.0
    if abs(angle) < 2.5 or abs(angle) > 18.0:
        return crop, 0.0
    matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
    fill_val: Any = (255, 255, 255) if crop.ndim == 3 else 255
    rotated = cv2.warpAffine(
        crop,
        matrix,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=fill_val,
    )
    return rotated, round(angle, 2)


def _resize_plate_single_stage(gray: np.ndarray, *, is_two_line: bool) -> np.ndarray:
    """Single-stage aspect-preserving resize targeted to Tesseract 5 LSTM line height.

    1-line plates cap at 112px height (character height ~60-85px); 2-line plates cap at
    240px height (per-line character height ~60-95px), avoiding oversized LSTM misreads.
    """
    h, w = gray.shape[:2]
    if h <= 0 or w <= 0:
        return gray.copy()
    target_h = 128 if is_two_line else 80
    max_h = 240 if is_two_line else 112
    max_w = 560
    if h < target_h:
        scale = min(4.0, float(target_h) / float(h))
        if w * scale > max_w:
            scale = max(1.0, float(max_w) / float(w))
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        return cv2.resize(gray, (new_w, new_h), interpolation=cv2.INTER_CUBIC)
    if h > max_h or w > max_w:
        scale = min(float(max_h) / float(h), float(max_w) / float(w))
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        return cv2.resize(gray, (new_w, new_h), interpolation=cv2.INTER_AREA)
    return gray.copy()


def _trim_dark_plate_border(gray: np.ndarray) -> np.ndarray:
    """Trim strictly contiguous outer dark fender/frame bands without clipping characters."""
    h, w = gray.shape[:2]
    if w < 48 or h < 20:
        return gray.copy()
    cy1, cy2 = int(round(h * 0.25)), int(round(h * 0.75))
    cx1, cx2 = int(round(w * 0.18)), int(round(w * 0.82))
    interior = gray[cy1:cy2, cx1:cx2] if cy2 > cy1 and cx2 > cx1 else gray
    center_mean = float(np.mean(interior))
    if center_mean < 40.0:
        return gray.copy()

    # Stop immediately on the first bright row/column so interior characters near edges
    # (e.g. left digit '5' on S037 or tight 2-line crops like S014) are never sliced.
    dark_px_thresh = min(115.0, center_mean * 0.68)
    max_y = int(round(h * 0.12))
    max_x = int(round(w * 0.07))

    top = 0
    while top < max_y and float(np.mean(gray[top, cx1:cx2] < dark_px_thresh)) >= 0.75:
        top += 1
    bottom = h
    while (h - bottom) < max_y and float(np.mean(gray[bottom - 1, cx1:cx2] < dark_px_thresh)) >= 0.75:
        bottom -= 1
    left = 0
    while left < max_x and float(np.mean(gray[cy1:cy2, left] < dark_px_thresh)) >= 0.75:
        left += 1
    right = w
    while (w - right) < max_x and float(np.mean(gray[cy1:cy2, right - 1] < dark_px_thresh)) >= 0.75:
        right -= 1

    if (bottom - top) < max(12, int(round(h * 0.75))) or (right - left) < max(24, int(round(w * 0.84))):
        return gray.copy()
    return gray[top:bottom, left:right].copy()


def _add_white_ocr_margin(gray: np.ndarray, pad_px: int = 16) -> np.ndarray:
    """Add clean white padding around resized plate crop for Tesseract LSTM stability."""
    return cv2.copyMakeBorder(gray, pad_px, pad_px, pad_px, pad_px, cv2.BORDER_CONSTANT, value=255)


def _ocr_variants(crop: np.ndarray) -> tuple[list[np.ndarray], float]:
    """Build clean single-stage resized preprocessing variants without mutating the original crop."""
    orig_copy = crop.copy()
    h, w = orig_copy.shape[:2]
    is_two_line = (float(h) / float(max(1, w))) > 0.45
    deskewed, deskew_angle = _deskew_plate_crop(orig_copy)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))

    def _make_clean_pair(src: np.ndarray, *, trim_border: bool) -> tuple[np.ndarray, np.ndarray]:
        gray = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY) if src.ndim == 3 else src.copy()
        if trim_border:
            gray = _trim_dark_plate_border(gray)
        resized = _resize_plate_single_stage(gray, is_two_line=is_two_line)
        padded_gray = _add_white_ocr_margin(resized, pad_px=16)
        padded_clahe = _add_white_ocr_margin(clahe.apply(resized), pad_px=16)
        return padded_gray, padded_clahe

    orig_trim_gray, orig_trim_clahe = _make_clean_pair(orig_copy, trim_border=True)
    orig_full_gray, orig_full_clahe = _make_clean_pair(orig_copy, trim_border=False)
    orig_bilateral = cv2.bilateralFilter(orig_trim_clahe, d=5, sigmaColor=35, sigmaSpace=35)
    blurred = cv2.GaussianBlur(orig_trim_clahe, (3, 3), 0)
    _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Task 14D Blocker C3: Controlled mild-sharpen + adaptive threshold ONLY for small/soft CCTV plates
    # (never alters clean full-resolution crops).
    extra_small_variants: list[np.ndarray] = []
    if w < 120 or h < 48:
        unsharp = cv2.addWeighted(orig_trim_clahe, 1.45, blurred, -0.45, 0)
        extra_small_variants.append(unsharp)

    if abs(deskew_angle) >= 2.5:
        deskew_trim_gray, deskew_trim_clahe = _make_clean_pair(deskewed, trim_border=True)
        # Keep BOTH deskewed and non-deskewed clean variants so an imperfect deskew angle never hurts a valid crop.
        variants = [
            deskew_trim_gray,
            deskew_trim_clahe,
            orig_trim_clahe,
            orig_bilateral,
            orig_full_clahe,
            otsu,
            *extra_small_variants,
        ]
    else:
        variants = [
            orig_trim_gray,
            orig_trim_clahe,
            orig_bilateral,
            orig_full_clahe,
            otsu,
            *extra_small_variants,
        ]
    # Add inverted Otsu only for dark-background (e.g. blue/dark) plates with light text.
    if float(np.mean(orig_trim_gray)) < 110.0:
        variants.append(cv2.bitwise_not(otsu))
    return variants, deskew_angle


def _select_best_ocr_attempt(
    attempts: list[dict[str, Any]],
    *,
    early_exit_attempt: dict[str, Any] | None = None,
    confidence_floor: float = OCR_CONFIDENCE_FLOOR,
    ambiguity_margin: float = OCR_AMBIGUITY_CONF_MARGIN,
) -> dict[str, Any]:
    """Select the winning OCR candidate safely without allowing zero-conf frequency overrides."""
    if not attempts:
        return {
            "raw_ocr": "UNKNOWN",
            "normalized_ocr": "UNKNOWN",
            "ocr_confidence": 0.0,
            "validation_status": "unverified",
            "agreement_count": 0,
            "ocr_reason": "empty_ocr_output",
        }

    # Aggregate statistics per normalized candidate.
    grouped: dict[str, dict[str, Any]] = {}
    for attempt in attempts:
        norm = str(attempt["normalized"])
        conf = float(attempt["confidence"])
        valid = bool(attempt["valid"])
        bucket = grouped.get(norm)
        if bucket is None:
            grouped[norm] = {
                "normalized": norm,
                "valid": valid,
                "count": 1,
                "trusted_count": 1 if (valid and conf >= confidence_floor) else 0,
                "max_conf": conf,
                "best_attempt": attempt,
            }
        else:
            bucket["count"] += 1
            if valid and conf >= confidence_floor:
                bucket["trusted_count"] += 1
            if conf > bucket["max_conf"]:
                bucket["max_conf"] = conf
                bucket["best_attempt"] = attempt
            bucket["valid"] = bucket["valid"] or valid

    def _extract_validator_meta(attempt_obj: dict[str, Any]) -> dict[str, Any]:
        meta: dict[str, Any] = {}
        for key in (
            "plate_classification",
            "plate_reason_code",
            "plate_format_family",
            "province_code",
            "context_warnings",
            "ground_truth_status",
        ):
            if key in attempt_obj:
                meta[key] = attempt_obj[key]
        return meta

    # Guarantee early-exit winner is never overwritten by lower-confidence repeats.
    if early_exit_attempt is not None and early_exit_attempt.get("valid") and float(early_exit_attempt.get("confidence", 0.0)) >= confidence_floor:
        norm = str(early_exit_attempt["normalized"])
        bucket = grouped.get(norm)
        conf = float(early_exit_attempt["confidence"])
        return {
            "raw_ocr": early_exit_attempt["raw"],
            "normalized_ocr": norm,
            "ocr_confidence": round(conf, 3) if conf else None,
            "validation_status": "format_valid",
            "agreement_count": bucket["count"] if bucket is not None else 1,
            "ocr_reason": "ok",
            **_extract_validator_meta(early_exit_attempt),
        }

    trusted_groups = [
        item for item in grouped.values()
        if item["valid"] and item["max_conf"] >= confidence_floor
    ]
    if trusted_groups:
        # Rank trusted candidates strictly by max_conf first, then trusted_count (never raw zero-conf repeats).
        trusted_groups.sort(key=lambda item: (item["max_conf"], item["trusted_count"], item["count"]), reverse=True)
        top = trusted_groups[0]
        if len(trusted_groups) >= 2:
            runner = trusted_groups[1]
            conf_gap = top["max_conf"] - runner["max_conf"]
            if conf_gap < ambiguity_margin and top["trusted_count"] <= runner["trusted_count"]:
                return {
                    "raw_ocr": top["best_attempt"]["raw"],
                    "normalized_ocr": "UNKNOWN",
                    "ocr_confidence": round(float(top["max_conf"]), 3) if top["max_conf"] else None,
                    "validation_status": "unverified",
                    "agreement_count": top["count"],
                    "ocr_reason": "ambiguous_ocr_candidates",
                    **_extract_validator_meta(top["best_attempt"]),
                }
        return {
            "raw_ocr": top["best_attempt"]["raw"],
            "normalized_ocr": top["normalized"],
            "ocr_confidence": round(float(top["max_conf"]), 3) if top["max_conf"] else None,
            "validation_status": "format_valid",
            "agreement_count": top["count"],
            "ocr_reason": "ok",
            **_extract_validator_meta(top["best_attempt"]),
        }

    # No trusted valid candidate: report highest-confidence diagnostic candidate (valid first) and return UNKNOWN.
    best_group = max(grouped.values(), key=lambda item: (item["valid"], item["max_conf"], item["count"]))
    best_attempt = best_group["best_attempt"]
    reason = "below_confidence_threshold" if best_group["valid"] else "invalid_vn_plate_format"
    return {
        "raw_ocr": best_attempt["raw"],
        "normalized_ocr": "UNKNOWN",
        "ocr_confidence": round(float(best_group["max_conf"]), 3) if best_group["max_conf"] else None,
        "validation_status": "unverified",
        "agreement_count": best_group["count"],
        "ocr_reason": reason,
        **_extract_validator_meta(best_attempt),
    }


def ocr_plate_details(
    crop: np.ndarray | None,
    *,
    vehicle_type: str | None = None,
    plate_color: str | None = None,
    registration_period: str | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    if crop is None or crop.size == 0:
        return {
            "raw_ocr": "UNKNOWN",
            "normalized_ocr": "UNKNOWN",
            "ocr_confidence": 0.0,
            "validation_status": "no_crop",
            "ocr_reason": "no_plate_crop",
            "plate_classification": "UNVERIFIED",
            "plate_reason_code": "no_plate_crop",
            "tesseract_calls": 0,
            "early_exit": False,
            "deskew_angle": 0.0,
            "ocr_elapsed_ms": 0.0,
        }

    h, w = crop.shape[:2]
    if w < OCR_MIN_PLATE_WIDTH or h < OCR_MIN_PLATE_HEIGHT or (w * h) < OCR_MIN_PLATE_AREA:
        return {
            "raw_ocr": "UNKNOWN",
            "normalized_ocr": "UNKNOWN",
            "ocr_confidence": 0.0,
            "validation_status": "unverified",
            "ocr_reason": "plate_crop_too_small",
            "plate_classification": "UNVERIFIED",
            "plate_reason_code": "plate_crop_too_small",
            "tesseract_calls": 0,
            "early_exit": False,
            "deskew_angle": 0.0,
            "input_dimensions": [int(w), int(h)],
            "ocr_elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }

    try:
        import pytesseract  # type: ignore

        tesseract_path = configure_tesseract_if_available()
        if not tesseract_path:
            return {
                "raw_ocr": "OCR_UNAVAILABLE",
                "normalized_ocr": "UNKNOWN",
                "ocr_confidence": 0.0,
                "validation_status": "unavailable",
                "ocr_reason": "tesseract_unavailable",
                "tesseract_calls": 0,
                "early_exit": False,
                "deskew_angle": 0.0,
                "ocr_elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
            }

        attempts: list[dict[str, Any]] = []
        variants, deskew_angle = _ocr_variants(crop)
        aspect_ratio = (float(h) / float(w)) if w > 0 else 0.0
        # Two-line motorbike plates (taller aspect) benefit from PSM 6 first; single-line plates PSM 7 first.
        # Keep PSM 11 as fallback so readable plates (e.g. 20A-155.46, 20AK-025.57) preserve 80% E2E exact match.
        psm_order = (6, 7, 11) if aspect_ratio > 0.45 else (7, 6, 11)
        tesseract_calls = 0
        early_exit = False
        early_exit_attempt: dict[str, Any] | None = None
        for psm in psm_order:
            for image in variants:
                tesseract_calls += 1
                data = pytesseract.image_to_data(
                    image,
                    config=f"--psm {psm} --oem 3 -c tessedit_char_whitelist={OCR_TESSERACT_WHITELIST} -c load_system_dawg=0 -c load_freq_dawg=0",
                    output_type=pytesseract.Output.DICT,
                    lang='eng',
                    timeout=3,
                )
                texts = data.get("text", [])
                raw_confs = data.get("conf", [])
                raw = " ".join(str(value).strip() for value in texts if str(value).strip()).strip()
                if raw:
                    confidences: list[float] = []
                    for idx, value in enumerate(raw_confs):
                        token = str(texts[idx]).strip() if idx < len(texts) else ""
                        if not token:
                            continue
                        try:
                            number = float(value)
                        except (TypeError, ValueError):
                            continue
                        if number >= 0:
                            confidences.append(number)
                    conf_score = (sum(confidences) / len(confidences) / 100.0) if confidences else 0.0
                    validation = validate_vietnamese_plate(
                        raw,
                        vehicle_type=vehicle_type,
                        plate_color=plate_color,
                        registration_period=registration_period,
                        source_image_quality={"crop_w": int(w), "crop_h": int(h)},
                        ocr_confidence=conf_score,
                        channel="ocr",
                    )
                    cleaned = (
                        validation.normalized_candidate
                        if validation.normalized_candidate != "UNKNOWN"
                        else normalize_ocr_text_safe(raw, vehicle_type=vehicle_type)
                    )
                    is_valid = bool(validation.is_ocr_auto_accepted)
                    if cleaned:
                        attempt = {
                            "raw": validation.raw_text,
                            "normalized": cleaned,
                            "confidence": conf_score,
                            "valid": is_valid,
                            "plate_classification": validation.classification,
                            "plate_reason_code": validation.reason_code,
                            "plate_format_family": validation.format_family,
                            "province_code": validation.province_code,
                            "context_warnings": list(validation.context_warnings),
                            "ground_truth_status": validation.ground_truth_status,
                        }
                        attempts.append(attempt)
                        # Early exit ONLY when policy allows OCR auto-accept AND confidence >= 0.70.
                        if is_valid and conf_score >= OCR_EARLY_EXIT_CONFIDENCE:
                            early_exit = True
                            early_exit_attempt = attempt
                            break
            if early_exit:
                break

        # Task 14D Blocker C3: For 2-line Vietnamese plates (h/w > 0.45) that did not hit early-exit,
        # attempt a controlled horizontal-valley 2-line split (top row PSM 7 + bottom row PSM 7)
        # validated strictly through validate_vietnamese_plate().
        if not early_exit and aspect_ratio > 0.45 and variants:
            split_src = variants[1] if len(variants) > 1 else variants[0]
            sh, sw = split_src.shape[:2]
            band_y1, band_y2 = int(sh * 0.36), int(sh * 0.64)
            band_x1, band_x2 = int(sw * 0.12), int(sw * 0.88)
            if band_y2 > band_y1 + 4 and band_x2 > band_x1 + 8:
                split_y = band_y1 + int(np.argmax(split_src[band_y1:band_y2, band_x1:band_x2].mean(axis=1)))
                top_strip = _add_white_ocr_margin(split_src[:split_y, :], pad_px=12)
                bot_strip = _add_white_ocr_margin(split_src[split_y:, :], pad_px=12)
                if top_strip.shape[0] >= 16 and bot_strip.shape[0] >= 16:
                    cfg_line = f"--psm 7 --oem 3 -c tessedit_char_whitelist={OCR_TESSERACT_WHITELIST}"
                    d_top = pytesseract.image_to_data(top_strip, config=cfg_line, output_type=pytesseract.Output.DICT, lang='eng', timeout=3)
                    d_bot = pytesseract.image_to_data(bot_strip, config=cfg_line, output_type=pytesseract.Output.DICT, lang='eng', timeout=3)
                    tesseract_calls += 2
                    t_tokens = [str(v).strip() for v in d_top.get("text", []) if str(v).strip()]
                    b_tokens = [str(v).strip() for v in d_bot.get("text", []) if str(v).strip()]
                    combined_raw = " ".join(t_tokens + b_tokens).strip()
                    if combined_raw:
                        c_vals: list[float] = []
                        for d_part in (d_top, d_bot):
                            ptexts = d_part.get("text", [])
                            pconfs = d_part.get("conf", [])
                            for idx_p, val_p in enumerate(pconfs):
                                if idx_p < len(ptexts) and str(ptexts[idx_p]).strip():
                                    try:
                                        num_p = float(val_p)
                                        if num_p >= 0:
                                            c_vals.append(num_p)
                                    except (TypeError, ValueError):
                                        pass
                        split_conf = (sum(c_vals) / len(c_vals) / 100.0) if c_vals else 0.0
                        val_split = validate_vietnamese_plate(
                            combined_raw,
                            vehicle_type=vehicle_type,
                            plate_color=plate_color,
                            registration_period=registration_period,
                            source_image_quality={"crop_w": int(w), "crop_h": int(h)},
                            ocr_confidence=split_conf,
                            channel="ocr",
                        )
                        cleaned_split = (
                            val_split.normalized_candidate
                            if val_split.normalized_candidate != "UNKNOWN"
                            else normalize_ocr_text_safe(combined_raw, vehicle_type=vehicle_type)
                        )
                        if cleaned_split:
                            attempts.append({
                                "raw": val_split.raw_text,
                                "normalized": cleaned_split,
                                "confidence": split_conf,
                                "valid": bool(val_split.is_ocr_auto_accepted),
                                "plate_classification": val_split.classification,
                                "plate_reason_code": val_split.reason_code,
                                "plate_format_family": val_split.format_family,
                                "province_code": val_split.province_code,
                                "context_warnings": list(val_split.context_warnings),
                                "ground_truth_status": val_split.ground_truth_status,
                            })

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        selected = _select_best_ocr_attempt(attempts, early_exit_attempt=early_exit_attempt)
        return {
            **selected,
            "tesseract_calls": tesseract_calls,
            "early_exit": early_exit,
            "deskew_angle": deskew_angle,
            "input_dimensions": [int(w), int(h)],
            "ocr_elapsed_ms": elapsed_ms,
        }
    except Exception:
        return {
            "raw_ocr": "OCR_UNAVAILABLE",
            "normalized_ocr": "UNKNOWN",
            "ocr_confidence": 0.0,
            "validation_status": "error",
            "ocr_reason": "ocr_exception",
            "tesseract_calls": 0,
            "early_exit": False,
            "deskew_angle": 0.0,
            "ocr_elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }


def _char_level_multiframe_consensus(
    frame_reads: Sequence[tuple[str, float]],
    *,
    vehicle_type: str | None = None,
) -> tuple[str | None, float, int]:
    """Character-level confidence-weighted voting across >= 2 frames of the SAME vehicle track.

    Strictly re-validates the consensus string via `validate_vietnamese_plate(..., channel='ocr')`
    and never loosens format or confidence thresholds.
    """
    cleaned_reads: list[tuple[str, float]] = []
    for raw_text, conf in frame_reads:
        alnum = "".join(ch for ch in str(raw_text or "").upper() if ch.isalnum())
        if 7 <= len(alnum) <= 9 and float(conf or 0.0) >= 0.45:
            cleaned_reads.append((alnum, float(conf)))
    if len(cleaned_reads) < 2:
        return None, 0.0, 0
    by_len: dict[int, list[tuple[str, float]]] = {}
    for alnum, conf in cleaned_reads:
        by_len.setdefault(len(alnum), []).append((alnum, conf))
    best_group = max(by_len.values(), key=lambda grp: (len(grp), sum(c for _, c in grp)))
    if len(best_group) < 2:
        return None, 0.0, 0
    length = len(best_group[0][0])
    chars: list[str] = []
    pos_confs: list[float] = []
    for pos in range(length):
        weights: dict[str, float] = {}
        for alnum, conf in best_group:
            ch = alnum[pos]
            weights[ch] = weights.get(ch, 0.0) + max(0.05, conf)
        winner_ch = max(weights, key=lambda k: weights[k])
        total_w = sum(weights.values())
        if weights[winner_ch] / max(1e-6, total_w) < 0.55:
            return None, 0.0, 0
        chars.append(winner_ch)
        pos_confs.append(weights[winner_ch] / len(best_group))
    consensus_raw = "".join(chars)
    mean_conf = round(min(1.0, sum(pos_confs) / max(1, len(pos_confs))), 3)
    if mean_conf < 0.55:
        return None, 0.0, 0
    val = validate_vietnamese_plate(
        consensus_raw,
        vehicle_type=vehicle_type,
        ocr_confidence=mean_conf,
        channel="ocr",
    )
    if val.is_ocr_auto_accepted and val.normalized_candidate != "UNKNOWN":
        return val.normalized_candidate, mean_conf, len(best_group)
    return None, 0.0, 0


def _extract_deskewed_bright_plate_patch(crop: np.ndarray) -> np.ndarray | None:
    """Extract and deskew the bright rectangular plate interior from a dark-bumper YOLO-C crop."""
    if crop is None or crop.size == 0:
        return None
    h, w = crop.shape[:2]
    if w < 36 or h < 14:
        return None
    aspect = float(h) / float(w)
    if aspect > 0.58:
        return None
    up = cv2.resize(crop, (w * 4, h * 4), interpolation=cv2.INTER_LANCZOS4)
    gray = cv2.cvtColor(up, cv2.COLOR_BGR2GRAY) if up.ndim == 3 else up
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    largest = max(contours, key=cv2.contourArea)
    area_ratio = float(cv2.contourArea(largest)) / float(max(1, gray.shape[0] * gray.shape[1]))
    if not (0.20 <= area_ratio <= 0.92):
        return None
    (cx, cy), (rw, rh), ang = cv2.minAreaRect(largest)
    if rw < rh:
        rw, rh = rh, rw
        ang += 90.0
    if rw < 80 or rh < 24 or abs(ang) > 20.0:
        return None
    rot_mat = cv2.getRotationMatrix2D((cx, cy), ang, 1.0)
    rot = cv2.warpAffine(gray, rot_mat, (gray.shape[1], gray.shape[0]), flags=cv2.INTER_CUBIC, borderValue=255)
    # Trim dark top/bottom frame and recessed bumper cavity shadow cleanly
    x1 = max(0, int(round(cx - rw / 2.0 + 6.0)))
    x2 = min(rot.shape[1], int(round(cx + rw / 2.0 - 6.0)))
    y1 = max(0, int(round(cy - rh / 2.0 + rh * 0.16)))
    y2 = min(rot.shape[0], int(round(cy + rh / 2.0 - rh * 0.06)))
    if (x2 - x1) < 60 or (y2 - y1) < 18:
        return None
    return rot[y1:y2, x1:x2]


def _ocr_multiframe_temporal_median(
    plate_candidates: Sequence[dict[str, Any]],
    *,
    vehicle_type: str | None = None,
) -> dict[str, Any] | None:
    """Multi-frame temporal median fusion across >= 3 non-glare crops of the SAME Track ID / Journey ID.

    Task 33F:
      1. Extracts deskewed bright plate interior across all candidate crops of this track.
      2. Filters out washed-out headlight/streetlight glare frames by interior stroke contrast (p85 - p10 >= 90).
      3. Selects up to 5 largest (closest) non-glare interior patches and aligns them with cv2.phaseCorrelate.
      4. Fuses via pixel-wise temporal median and runs Tesseract LSTM without the whitelist-zero-confidence bug,
         strictly validated through validate_vietnamese_plate(channel='ocr') and OCR_CONFIDENCE_FLOOR.
    """
    extracted: list[tuple[float, int, np.ndarray]] = []
    for cand in plate_candidates:
        p_crop = cand.get("plate_crop")
        if p_crop is None or p_crop.size == 0:
            continue
        patch = _extract_deskewed_bright_plate_patch(p_crop)
        if patch is None:
            continue
        contrast = float(np.percentile(patch, 85) - np.percentile(patch, 10))
        extracted.append((contrast, int(patch.shape[1]), patch))

    # Adaptive non-glare filter: keep frames within >= 85% of this track's peak stroke contrast
    # (rejects washed-out headlight/streetlight glare bursts automatically on any video).
    max_contrast = max((item[0] for item in extracted), default=0.0)
    contrast_thresh = max(90.0, 0.85 * max_contrast)
    non_glare = [item for item in extracted if item[0] >= contrast_thresh]
    pool = non_glare if len(non_glare) >= 3 else extracted
    if len(pool) < 3:
        return None
    # Among non-glare frames, prioritize largest pixel width (closest to camera).
    pool.sort(key=lambda item: (item[1], item[0]), reverse=True)
    try:
        import pytesseract  # type: ignore

        if not configure_tesseract_if_available():
            return None
        for top_k in (5, 4):
            if len(pool) < top_k:
                continue
            patches = [item[2] for item in pool[:top_k]]
            aspects = [float(p.shape[0]) / float(max(1, p.shape[1])) for p in patches]
            median_aspect = float(np.median(aspects))
            target_w = 240
            target_h = max(32, min(64, int(round(target_w * median_aspect))))
            resized = [cv2.resize(p, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4) for p in patches]
            ref_f32 = resized[0].astype(np.float32)
            aligned = [resized[0]]
            for cur in resized[1:]:
                try:
                    (dx, dy), _ = cv2.phaseCorrelate(ref_f32, cur.astype(np.float32))
                    if abs(dx) <= 12.0 and abs(dy) <= 8.0:
                        shift_mat = np.float32([[1.0, 0.0, -dx], [0.0, 1.0, -dy]])
                        cur = cv2.warpAffine(cur, shift_mat, (target_w, target_h), flags=cv2.INTER_CUBIC, borderValue=255)
                except Exception:
                    pass
                aligned.append(cur)
            fused = np.median(np.stack(aligned, axis=0), axis=0).astype(np.uint8)
            # Trim 5% left/right edge border so residual dark frame pixels never create leading garbage glyphs.
            trim_x = max(4, int(round(target_w * 0.05)))
            fused_clean = fused[:, trim_x : target_w - trim_x]
            clean_w = fused_clean.shape[1]
            for sy in (1.0, 0.85, 0.75, 0.72):
                view = (
                    fused_clean
                    if sy == 1.0
                    else cv2.resize(fused_clean, (clean_w, max(30, int(round(target_h * sy)))), interpolation=cv2.INTER_CUBIC)
                )
                padded = cv2.copyMakeBorder(view, 32, 32, 32, 32, cv2.BORDER_CONSTANT, value=255)
                for psm in (7, 6):
                    data = pytesseract.image_to_data(
                        padded,
                        config=f"--psm {psm} --oem 3",
                        output_type=pytesseract.Output.DICT,
                        lang="eng",
                        timeout=3,
                    )
                    texts = data.get("text", [])
                    confs_raw = data.get("conf", [])
                    raw = " ".join(str(t).strip() for t in texts if str(t).strip()).strip()
                    if not raw:
                        continue
                    cvals = []
                    for idx_t, val_c in enumerate(confs_raw):
                        if idx_t < len(texts) and str(texts[idx_t]).strip():
                            try:
                                num_c = float(val_c)
                                if num_c >= 0:
                                    cvals.append(num_c)
                            except (TypeError, ValueError):
                                pass
                    conf_score = (sum(cvals) / len(cvals) / 100.0) if cvals else 0.0
                    if conf_score < OCR_CONFIDENCE_FLOOR:
                        continue
                    val = validate_vietnamese_plate(
                        raw,
                        vehicle_type=vehicle_type,
                        ocr_confidence=conf_score,
                        channel="ocr",
                    )
                    if val.is_ocr_auto_accepted and val.normalized_candidate != "UNKNOWN":
                        return {
                            "raw_ocr": val.raw_text,
                            "normalized_ocr": val.normalized_candidate,
                            "ocr_confidence": round(conf_score, 3),
                            "validation_status": "format_valid",
                            "ocr_reason": "multiframe_temporal_median_ocr",
                            "plate_classification": val.classification,
                            "plate_reason_code": val.reason_code,
                            "plate_format_family": val.format_family,
                            "province_code": val.province_code,
                            "multi_frame_agreement": len(patches),
                            "tesseract_calls": 1,
                        }
    except Exception:
        return None
    return None


def resolve_violation_plate_from_crops(
    *,
    current_vehicle_crop: np.ndarray,
    current_frame_index: int,
    track_id: int,
    journey_id: int | None,
    track_crop_buffer: TrackCropBuffer | None,
    plate_detector: Any,
    device: str,
    timings: dict[str, float] | None = None,
    max_vehicle_crops: int = 18,
    max_ocr_plate_crops: int = 8,
    vehicle_type: str | None = None,
) -> tuple[str, float, np.ndarray | None, dict[str, Any], np.ndarray | None, dict[str, Any]]:
    """Run YOLO-C + Tesseract ONLY on best vehicle crops belonging strictly to this violating track/journey."""
    candidate_entries: list[dict[str, Any]] = []
    if track_crop_buffer is not None:
        candidate_entries.extend(
            track_crop_buffer.get_best_crops(track_id=track_id, journey_id=journey_id, limit=max_vehicle_crops)
        )
    if current_vehicle_crop is not None and current_vehicle_crop.size > 0:
        if not any(entry.get("frame_index") == current_frame_index for entry in candidate_entries):
            candidate_entries.append({
                "track_id": track_id,
                "journey_id": journey_id,
                "frame_index": current_frame_index,
                "score": 0.0,
                "crop": current_vehicle_crop,
            })
    candidate_entries = candidate_entries[:max_vehicle_crops]
    best_vehicle_entry = candidate_entries[0] if candidate_entries else None
    best_vehicle_crop = best_vehicle_entry["crop"] if best_vehicle_entry is not None else current_vehicle_crop

    plate_candidates: list[dict[str, Any]] = []
    if timings is not None:
        timings["plate_event_calls"] = timings.get("plate_event_calls", 0) + 1
    for entry in candidate_entries:
        v_crop = entry["crop"]
        if v_crop is None or v_crop.size == 0:
            continue
        c_started = time.perf_counter()
        _, plate_conf, p_crop, p_bbox_local = detect_plate_crop_with_bbox(v_crop, plate_detector, device)
        if timings is not None:
            timings["plate_detection_seconds"] = timings.get("plate_detection_seconds", 0.0) + time.perf_counter() - c_started
            timings["plate_crop_detector_calls"] = timings.get("plate_crop_detector_calls", 0) + 1
        if p_crop is not None and p_crop.size > 0:
            ph, pw = p_crop.shape[:2]
            p_gray = cv2.cvtColor(p_crop, cv2.COLOR_BGR2GRAY) if p_crop.ndim == 3 else p_crop
            p_sharp = float(cv2.Laplacian(p_gray, cv2.CV_64F).var())
            glare_penalty = 1.0
            if p_crop.ndim == 3:
                p_hsv = cv2.cvtColor(p_crop, cv2.COLOR_BGR2HSV)
                clipped = float(np.mean((p_hsv[:, :, 2] >= 245) & (p_hsv[:, :, 1] <= 35)))
                if clipped > 0.25:
                    glare_penalty = max(0.35, 1.0 - (clipped - 0.25) * 1.4)
            p_score = float(plate_conf) * math.sqrt(max(1.0, float(pw * ph))) * (1.0 + math.log1p(max(0.0, p_sharp)) * 0.2) * glare_penalty
            plate_candidates.append({
                "plate_crop": p_crop,
                "plate_conf": float(plate_conf),
                "plate_score": round(p_score, 4),
                "plate_bbox_local": list(p_bbox_local) if p_bbox_local is not None else None,
                "vehicle_crop": v_crop,
                "frame_index": entry["frame_index"],
                "vehicle_score": entry["score"],
            })

    if not plate_candidates:
        empty_details = {
            "raw_ocr": "UNKNOWN",
            "normalized_ocr": "UNKNOWN",
            "ocr_confidence": 0.0,
            "validation_status": "no_plate",
            "ocr_reason": "no_plate_detected_on_best_crops",
            "tesseract_calls": 0,
            "early_exit": False,
            "deskew_angle": 0.0,
            "ocr_elapsed_ms": 0.0,
        }
        return (
            "UNKNOWN",
            0.0,
            None,
            empty_details,
            best_vehicle_crop,
            {
                "best_crop_frame_index": best_vehicle_entry["frame_index"] if best_vehicle_entry else current_frame_index,
                "best_crop_score": best_vehicle_entry["score"] if best_vehicle_entry else 0.0,
                "evaluated_vehicle_crops": len(candidate_entries),
                "detected_plate_crops": 0,
            },
        )

    plate_candidates.sort(key=lambda item: (item["plate_score"], item["plate_conf"]), reverse=True)
    chosen = plate_candidates[0]
    best_ocr_details: dict[str, Any] | None = None
    # Task 14D Blocker C5 + Task 14H Blocker B5: Multi-frame OCR + character-level consensus voting
    # strictly across crops of THIS track/journey.
    frame_ocr_votes: dict[str, dict[str, Any]] = {}
    raw_multiframe_reads: list[tuple[str, float]] = []
    for candidate in plate_candidates[:max_ocr_plate_crops]:
        ocr_started = time.perf_counter()
        details = ocr_plate_details(candidate["plate_crop"], vehicle_type=vehicle_type)
        if timings is not None:
            timings["ocr_seconds"] = timings.get("ocr_seconds", 0.0) + time.perf_counter() - ocr_started
            timings["ocr_calls"] = timings.get("ocr_calls", 0) + 1
            timings["tesseract_calls"] = timings.get("tesseract_calls", 0) + int(details.get("tesseract_calls", 0))
        norm_p = str(details.get("normalized_ocr") or "UNKNOWN")
        raw_p = str(details.get("raw_ocr") or "")
        is_valid_p = details.get("validation_status") == "format_valid" and norm_p != "UNKNOWN"
        conf_p = float(details.get("ocr_confidence") or 0.0)
        if raw_p and raw_p not in {"UNKNOWN", "OCR_UNAVAILABLE"}:
            raw_multiframe_reads.append((norm_p if norm_p != "UNKNOWN" else raw_p, conf_p))
        if is_valid_p:
            bucket = frame_ocr_votes.setdefault(
                norm_p,
                {"count": 0, "max_conf": 0.0, "best_details": details, "best_candidate": candidate},
            )
            bucket["count"] += 1
            if conf_p >= bucket["max_conf"]:
                bucket["max_conf"] = conf_p
                bucket["best_details"] = details
                bucket["best_candidate"] = candidate
        if best_ocr_details is None:
            best_ocr_details = details
            chosen = candidate
        else:
            prev_valid = best_ocr_details.get("validation_status") == "format_valid"
            prev_conf = float(best_ocr_details.get("ocr_confidence") or 0.0)
            if (is_valid_p and not prev_valid) or (is_valid_p == prev_valid and conf_p > prev_conf):
                best_ocr_details = details
                chosen = candidate
        if is_valid_p and conf_p >= 0.70:
            break

    if frame_ocr_votes:
        voted_winner = max(
            frame_ocr_votes.values(),
            key=lambda item: (item["count"] >= 2, item["max_conf"], item["count"]),
        )
        best_ocr_details = {
            **voted_winner["best_details"],
            "multi_frame_agreement": int(voted_winner["count"]),
            "evaluated_plate_crops": min(len(plate_candidates), max_ocr_plate_crops),
        }
        chosen = voted_winner["best_candidate"]
    elif best_ocr_details is not None:
        cons_plate, cons_conf, cons_n = _char_level_multiframe_consensus(
            raw_multiframe_reads, vehicle_type=vehicle_type
        )
        if cons_plate is not None:
            best_ocr_details = {
                **best_ocr_details,
                "normalized_ocr": cons_plate,
                "ocr_confidence": cons_conf,
                "validation_status": "format_valid",
                "ocr_reason": "char_level_multiframe_consensus",
                "multi_frame_agreement": int(cons_n),
                "evaluated_plate_crops": min(len(plate_candidates), max_ocr_plate_crops),
            }
        else:
            fused_ocr = _ocr_multiframe_temporal_median(plate_candidates, vehicle_type=vehicle_type)
            if fused_ocr is not None:
                best_ocr_details = {
                    **best_ocr_details,
                    **fused_ocr,
                    "evaluated_plate_crops": min(len(plate_candidates), max_ocr_plate_crops),
                }
            else:
                best_ocr_details = {
                    **best_ocr_details,
                    "multi_frame_agreement": 0,
                    "evaluated_plate_crops": min(len(plate_candidates), max_ocr_plate_crops),
                }

    assert best_ocr_details is not None
    plate_text = (
        best_ocr_details.get("normalized_ocr", "UNKNOWN")
        if best_ocr_details.get("validation_status") == "format_valid"
        else "UNKNOWN"
    )
    return (
        plate_text,
        chosen["plate_conf"],
        chosen["plate_crop"],
        best_ocr_details,
        chosen["vehicle_crop"],
        {
            "best_crop_frame_index": chosen["frame_index"],
            "best_crop_score": chosen["vehicle_score"],
            "best_plate_score": chosen["plate_score"],
            "plate_bbox_in_vehicle_crop": chosen.get("plate_bbox_local"),
            "evaluated_vehicle_crops": len(candidate_entries),
            "detected_plate_crops": len(plate_candidates),
        },
    )


def ocr_plate_crop(crop: np.ndarray | None) -> str:
    details = ocr_plate_details(crop)
    if details["normalized_ocr"] != "UNKNOWN":
        return str(details["normalized_ocr"])
    return "UNKNOWN"


def _recognition_row(
    *,
    vehicle: Detection | None,
    plate: Detection | None,
    details: dict[str, Any],
) -> dict[str, Any]:
    format_valid = details.get("validation_status") == "format_valid" and details.get("normalized_ocr") != "UNKNOWN"
    reference = vehicle or plate
    row = {
        "source_id": reference.source_id if reference is not None else None,
        "frame_index": reference.frame_index if reference is not None else None,
        "timestamp": reference.timestamp if reference is not None else None,
        "vehicle_type": vehicle.class_name if vehicle is not None and vehicle.class_name in VEHICLE_CLASSES else "unknown",
        "track_id": vehicle.track_id if vehicle is not None else None,
        "vehicle_detection_confidence": round(vehicle.confidence, 3) if vehicle is not None else None,
        "plate": details.get("normalized_ocr") if format_valid else "UNKNOWN",
        "raw_ocr": details.get("raw_ocr") or "UNKNOWN",
        "normalized_ocr": details.get("normalized_ocr") if format_valid else "UNKNOWN",
        "ocr_confidence": details.get("ocr_confidence"),
        "validation_status": details.get("validation_status", "unverified"),
        "agreement_count": details.get("agreement_count", 0),
        "detection_status": "plate_detected_associated" if plate is not None and vehicle is not None else (
            "vehicle_detected_no_plate" if vehicle is not None else "plate_detected_unassigned"
        ),
        "recognition_status": "recognized_unverified" if format_valid else "unverified",
        "tracking_status": "tracked" if vehicle is not None and vehicle.track_id is not None else "not_tracked",
        "ocr_source_frame_index": details.get('ocr_source_frame_index'),
        "ocr_source_timestamp_seconds": details.get('ocr_source_timestamp_seconds'),
        "ocr_source_bbox": details.get('ocr_source_bbox'),
    }
    if vehicle is not None:
        row["vehicle_bbox"] = [round(float(value), 2) for value in vehicle.bbox]
    if plate is not None:
        row["plate_detection_confidence"] = round(plate.confidence, 3)
        row["plate_bbox"] = [round(float(value), 2) for value in plate.bbox]
    else:
        row["plate_detection_confidence"] = None
        row["plate_bbox"] = None
    return row


def _filter_unconfirmed_signal_detections(
    signal_detections: list[Detection],
    vehicle_detections: list[Detection],
    frame_height: int,
    *,
    signal_roi_confirmed: bool = False,
    signal_roi: tuple[int, int, int, int] | None = None,
    road_roi: tuple[int, ...] | None = None,
    frame: np.ndarray | None = None,
) -> list[Detection]:
    """Geometrically associate & denoise YOLO-B detections.

    1. Runs class-agnostic NMS (IoU >= 0.35 / IoS >= 0.60) so overlapping yellow/red/green
       boxes never pile up on the same signal head.
    2. When `frame` is provided, rejects non-luminous reflective road-sign false positives
       (e.g. blue/red no-parking signs and circular red/white prohibited-turn signs).
    3. When `signal_roi_confirmed` is False:
       - Rejects signal boxes whose center falls inside a detected YOLO-A vehicle bbox.
       - Keeps signals geometrically associated with an estimated `signal_roi` (25% margin)
         when available, or excludes boxes sitting on the lower driving surface of `road_roi`.
       - Drops top-edge-clipped small arch/overhead decorative boxes (`y1 <= 4`, height < 6% H)
         whenever a full vertical traffic light exists in the scene.
    """
    deduped = suppress_overlapping_signal_detections(signal_detections, iou_threshold=0.35, ios_threshold=0.60)
    if frame is not None:
        deduped = [
            det for det in deduped
            if is_luminous_traffic_light(frame, det.bbox, det.class_name)
        ]
    if signal_roi_confirmed or frame_height <= 0:
        return deduped
    vehicle_class_names = VEHICLE_CLASSES | {"motorbike", "bicycle"}
    vehicle_boxes = [
        d.bbox for d in (vehicle_detections or [])
        if getattr(d, "class_name", None) in vehicle_class_names and len(getattr(d, "bbox", ())) == 4
    ]
    expanded_sig_roi: tuple[float, float, float, float] | None = None
    if signal_roi is not None and len(signal_roi) == 4:
        rx1, ry1, rx2, ry2 = (float(v) for v in signal_roi)
        mx = max(24.0, (rx2 - rx1) * 0.25)
        my = max(24.0, (ry2 - ry1) * 0.25)
        expanded_sig_roi = (rx1 - mx, ry1 - my, rx2 + mx, ry2 + my)
    road_poly: np.ndarray | None = None
    road_lower_y_min: float | None = None
    road_coords = getattr(road_roi, "polygon", road_roi)
    if road_coords is not None and isinstance(road_coords, (tuple, list)) and len(road_coords) >= 6:
        pts = np.asarray(list(zip(road_coords[::2], road_coords[1::2])), dtype=np.float32)
        road_poly = pts.reshape((-1, 1, 2))
        ry_min = float(np.min(pts[:, 1]))
        ry_max = float(np.max(pts[:, 1]))
        road_lower_y_min = ry_min + 0.25 * max(1.0, ry_max - ry_min)

    kept: list[Detection] = []
    for det in deduped:
        sx1, sy1, sx2, sy2 = det.bbox
        cx = (sx1 + sx2) * 0.5
        cy = (sy1 + sy2) * 0.5
        if any(vx1 <= cx <= vx2 and vy1 <= cy <= vy2 for vx1, vy1, vx2, vy2 in vehicle_boxes):
            continue
        if expanded_sig_roi is not None:
            ex1, ey1, ex2, ey2 = expanded_sig_roi
            if not (ex1 <= cx <= ex2 and ey1 <= cy <= ey2):
                continue
        elif road_poly is not None and road_lower_y_min is not None:
            if cy >= road_lower_y_min and cv2.pointPolygonTest(road_poly, (float(cx), float(cy)), False) >= 0:
                continue
        kept.append(det)
    # Suppress tiny top-edge-clipped arch/banner lights when a full vertical signal head is present.
    has_full_vertical = any(
        d.bbox[1] > 4.0 and (d.bbox[3] - d.bbox[1]) >= max(45.0, (d.bbox[2] - d.bbox[0]) * 1.35)
        for d in kept
    )
    if has_full_vertical and len(kept) > 1:
        kept = [
            d for d in kept
            if not (d.bbox[1] <= 4.0 and (d.bbox[3] - d.bbox[1]) < frame_height * 0.06)
        ]
    return kept


def _public_recognition_row(row: dict[str, Any]) -> dict[str, Any]:
    """Remove internal ndarray/crop handles before Flask serializes job data."""

    return {key: value for key, value in row.items() if not key.startswith("_")}


_LIVE_GATE_CACHE: dict[str, tuple[Any, CrossingGateRegistry]] = {}


def process_traffic_frame(
    frame: np.ndarray,
    conf_a: float,
    conf_b: float,
    imgsz_a: int,
    imgsz_b: int,
    track_history: dict[int, dict[str, Any]] | None = None,
    *,
    frame_index: int = 0,
    source_id: str = "",
    timestamp_seconds: float | None = None,
    stop_line_config: StopLineConfig | None = None,
    stop_line_overlay: tuple[int, int, int, int] | None = None,
    show_candidate_overlay: bool = False,
    show_debug_overlay: bool = False,
    stop_line_overlay_label: str = "debug stop-line candidate",
    signal_roi: tuple[int, int, int, int] | None = None,
    signal_roi_confirmed: bool = False,
    vehicle_detection_roi: tuple[int, int, int, int] | None = None,
    detection_filter: DetectionFilter | None = None,
    vehicle_tracker: PreTrackByteTracker | None = None,
    vehicle_zone_filter: VehicleZoneFilter | None = None,
    spatial_model: UnifiedSpatialModel | None = None,
    track_ledger: VehicleTrackLedger | None = None,
    track_crop_buffer: TrackCropBuffer | None = None,
    violation_engine: ViolationEngine | None = None,
    signal_smoother: SignalStateSmoother | None = None,
    crossing_gates: CrossingGateRegistry | None = None,
    ocr_results: list[dict[str, Any]] | None = None,
    use_tracking: bool = False,
    analysis_mode: bool = True,
    run_ocr: bool = True,
    ocr_cache: dict[Any, dict[str, Any]] | None = None,
    frame_metadata: dict[str, Any] | None = None,
    timings: dict[str, float] | None = None,
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    loaded_models = load_models()
    vehicle_detector = loaded_models.vehicle_detector
    signal_detector = loaded_models.signal_detector
    plate_detector = loaded_models.plate_detector
    device = loaded_models.device
    timings = timings if timings is not None else {}
    annotated = frame.copy()
    zone = stop_line_config or StopLineConfig(enabled=False)
    stop_y, _, _ = draw_traffic_zone(annotated, stop_line=zone)
    if show_debug_overlay and zone.enabled and spatial_model is not None and spatial_model.geometry_confirmed:
        zone_tint = annotated.copy()
        has_z3 = False
        for _b in spatial_model.corridor_bindings:
            if _b.enforcement_ready and _b.post_line_violation_region and len(_b.post_line_violation_region) >= 6:
                _pts = np.asarray(
                    list(zip(_b.post_line_violation_region[::2], _b.post_line_violation_region[1::2])),
                    dtype=np.int32,
                )
                cv2.fillPoly(zone_tint, [_pts], (0, 0, 210))
                cv2.polylines(annotated, [_pts], True, (0, 0, 235), 2, cv2.LINE_AA)
                _z3_x = int(np.min(_pts[:, 0])) + 8
                _z3_y = max(20, int(np.min(_pts[:, 1])) + 16)
                draw_unicode_text(annotated, "Vùng vi phạm", (_z3_x, _z3_y), 0.48, (80, 80, 255), 2)
                has_z3 = True
        if has_z3:
            cv2.addWeighted(zone_tint, 0.16, annotated, 0.84, 0.0, annotated)
    elif not zone.enabled and spatial_model is not None and show_debug_overlay:
        # Task 14F Section IX: candidate geometry is NEVER drawn on the normal output video.
        # It is only rendered in the Admin debug overlay (geometry review is reported in job stats).
        if spatial_model.road_roi is not None and len(spatial_model.road_roi.geometry) >= 6:
            _rg = spatial_model.road_roi.geometry
            _rpts = [(int(_rg[i]), int(_rg[i + 1])) for i in range(0, len(_rg), 2)]
            _draw_dashed_polygon(annotated, _rpts, (180, 210, 60), thickness=1)
        if spatial_model.candidate_stop_line is not None and len(spatial_model.candidate_stop_line) == 4:
            _csl = spatial_model.candidate_stop_line
            _draw_dashed_line(
                annotated,
                (int(_csl[0]), int(_csl[1])),
                (int(_csl[2]), int(_csl[3])),
                (0, 200, 255),
                thickness=3,
                dash_len=14,
                gap_len=8,
            )
            draw_unicode_text(
                annotated,
                "STOP-LINE CANDIDATE",
                (int(_csl[0]) + 6, max(20, int(min(_csl[1], _csl[3])) - 22)),
                0.50,
                (0, 210, 255),
                2,
            )
            if spatial_model.candidate_post_line_region and len(spatial_model.candidate_post_line_region) >= 6:
                _cz = spatial_model.candidate_post_line_region
                _cpts = [(int(_cz[i]), int(_cz[i + 1])) for i in range(0, len(_cz), 2)]
                _draw_dashed_polygon(annotated, _cpts, (0, 175, 255), thickness=1)
        else:
            draw_unicode_text(
                annotated,
                "Vạch dừng: CHƯA XÁC ĐỊNH",
                (24, 64),
                0.48,
                (0, 210, 255),
                2,
            )
    if show_candidate_overlay and stop_line_overlay is not None and not zone.enabled:
        cv2.line(
            annotated,
            (int(stop_line_overlay[0]), int(stop_line_overlay[1])),
            (int(stop_line_overlay[2]), int(stop_line_overlay[3])),
            (255, 0, 255),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            annotated,
            stop_line_overlay_label,
            (int(stop_line_overlay[0]), max(18, int(min(stop_line_overlay[1], stop_line_overlay[3]) - 8))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (255, 0, 255),
            1,
            cv2.LINE_AA,
        )
    track_history = track_history if track_history is not None else {}
    events: list[dict[str, Any]] = []
    lane_filter_counts: dict[str, int] = {}

    with torch.inference_mode():
        predict_kwargs_a = {"source": frame, "imgsz": imgsz_a, "conf": conf_a, "verbose": False, "device": device}
        signal_confidence = (
            TRAFFIC_LIGHT_CONFIDENCE_THRESHOLD
            if MODEL_CONFIG.traffic_light_detector.classes == TRAFFIC_LIGHT_V2_CLASSES
            else conf_b
        )
        predict_kwargs_b = {"source": frame, "imgsz": imgsz_b, "conf": signal_confidence, "verbose": False, "device": device}
        if device.startswith("cuda"):
            predict_kwargs_a["half"] = True
            predict_kwargs_b["half"] = True

        vehicle_class_ids = [index for index, name in vehicle_detector.names.items() if VEHICLE_CLASS_ALIASES.get(name, name) in VEHICLE_CLASSES]
        predict_kwargs_a['classes'] = vehicle_class_ids
        detection_started = time.perf_counter()

        # Build Layer 1 DetectionFilter from explicit filter or available spatial ROIs.
        active_detection_filter = detection_filter
        if active_detection_filter is None and (
            vehicle_detection_roi is not None
            or (vehicle_zone_filter is not None and bool(vehicle_zone_filter.corridor_rois))
        ):
            active_detection_filter = DetectionFilter(
                corridor_rois=vehicle_zone_filter.corridor_rois if vehicle_zone_filter is not None else (),
                detection_roi=vehicle_detection_roi,
                enable_perspective_filter=False,
            )

        detection_filter_rejected: list[dict[str, Any]] = []
        detection_filter_counts: dict[str, int] = {}
        detection_filter_warning: str | None = None

        # Respect legacy unit-test mocks that configure vehicle_detector.track.side_effect
        # without providing predict() outputs; real YOLO models always use pre-track filtering.
        track_attr = getattr(vehicle_detector, "track", None)
        predict_attr = getattr(vehicle_detector, "predict", None)
        legacy_track_only_mock = bool(
            hasattr(track_attr, "side_effect")
            and getattr(track_attr, "side_effect", None) is not None
            and getattr(predict_attr, "side_effect", None) is None
            and not isinstance(getattr(predict_attr, "return_value", None), list)
        )

        if use_tracking and vehicle_tracker is not None and not legacy_track_only_mock:
            # Architecture Phase 3: YOLO-A predict() -> Layer 1 DetectionFilter -> ByteTrack
            result_a = vehicle_detector.predict(**predict_kwargs_a)[0]
            raw_normalized_a = normalize_result_boxes(
                result_a,
                frame_index=frame_index,
                source_id=source_id,
                timestamp=timestamp_seconds,
                model_type="vehicle_detector",
                class_aliases=VEHICLE_CLASS_ALIASES,
            )
            raw_vehicle_detection_count = sum(item.class_name in VEHICLE_CLASSES for item in raw_normalized_a)
            if active_detection_filter is not None:
                filter_result = active_detection_filter.filter(raw_normalized_a, frame.shape)
                filtered_before_track = filter_result.kept
                detection_filter_rejected = filter_result.rejected
                detection_filter_counts = filter_result.counts
                detection_filter_warning = filter_result.warning
            else:
                filtered_before_track = raw_normalized_a
            raw_vehicle_detections_before_lane_roi = sum(item.class_name in VEHICLE_CLASSES for item in filtered_before_track)
            normalized_a = vehicle_tracker.update(filtered_before_track, frame)
        elif use_tracking:
            # Legacy compatibility path for direct callers/mocks without an explicit PreTrackByteTracker.
            predict_kwargs_a.update({"persist": True, "tracker": "bytetrack.yaml"})
            result_a = vehicle_detector.track(**predict_kwargs_a)[0]
            raw_normalized_a = normalize_result_boxes(
                result_a,
                frame_index=frame_index,
                source_id=source_id,
                timestamp=timestamp_seconds,
                model_type="vehicle_detector",
                class_aliases=VEHICLE_CLASS_ALIASES,
            )
            raw_vehicle_detection_count = sum(item.class_name in VEHICLE_CLASSES for item in raw_normalized_a)
            if active_detection_filter is not None:
                filter_result = active_detection_filter.filter(raw_normalized_a, frame.shape)
                normalized_a = filter_result.kept
                detection_filter_rejected = filter_result.rejected
                detection_filter_counts = filter_result.counts
                detection_filter_warning = filter_result.warning
            else:
                normalized_a = raw_normalized_a
            raw_vehicle_detections_before_lane_roi = sum(item.class_name in VEHICLE_CLASSES for item in normalized_a)
        else:
            result_a = vehicle_detector.predict(**predict_kwargs_a)[0]
            raw_normalized_a = normalize_result_boxes(
                result_a,
                frame_index=frame_index,
                source_id=source_id,
                timestamp=timestamp_seconds,
                model_type="vehicle_detector",
                class_aliases=VEHICLE_CLASS_ALIASES,
            )
            raw_vehicle_detection_count = sum(item.class_name in VEHICLE_CLASSES for item in raw_normalized_a)
            if active_detection_filter is not None:
                filter_result = active_detection_filter.filter(raw_normalized_a, frame.shape)
                normalized_a = filter_result.kept
                detection_filter_rejected = filter_result.rejected
                detection_filter_counts = filter_result.counts
                detection_filter_warning = filter_result.warning
            else:
                normalized_a = raw_normalized_a
            raw_vehicle_detections_before_lane_roi = sum(item.class_name in VEHICLE_CLASSES for item in normalized_a)

        timings['vehicle_detection_tracking_seconds'] = timings.get('vehicle_detection_tracking_seconds', 0.0) + time.perf_counter() - detection_started
        timings['vehicle_model_internal_seconds'] = timings.get('vehicle_model_internal_seconds', 0.0) + sum(result_a.speed.values()) / 1000.0
        for detection in normalized_a:
            if detection.class_name not in VEHICLE_CLASSES:
                detection.track_id = None
        if vehicle_zone_filter is not None:
            vehicle_zone_filter.prune_stale(frame_index)
        if violation_engine is not None and use_tracking:
            violation_engine.prune_stale(frame_index)
        for stale_id, state in list(track_history.items()):
            if frame_index - int(state.get("last_seen_frame", frame_index)) > 30:
                track_history.pop(stale_id, None)

        signal_started = time.perf_counter()
        signal_inference_info: dict[str, Any] = {"mode": "full_frame", "crop_box": None, "scale": 1.0}
        if signal_roi_confirmed and signal_roi is not None:
            signal_result, normalized_signal_detections, signal_inference_info = detect_signals_on_confirmed_roi(
                frame,
                signal_detector,
                signal_roi,
                imgsz_b=imgsz_b,
                signal_confidence=signal_confidence,
                device=device,
                frame_index=frame_index,
                source_id=source_id,
                timestamp=timestamp_seconds,
            )
        else:
            signal_result = signal_detector.predict(**predict_kwargs_b)[0]
            normalized_signal_detections = normalize_signal_detections(
                signal_result,
                frame_index=frame_index,
                source_id=source_id,
                timestamp=timestamp_seconds,
            )
        timings['signal_detection_seconds'] = timings.get('signal_detection_seconds', 0.0) + time.perf_counter() - signal_started
        signal_detections = _filter_unconfirmed_signal_detections(
            [
                item for item in normalized_signal_detections
                if item.class_name in SIGNAL_CLASS_STATES
            ],
            raw_normalized_a,
            frame.shape[0],
            signal_roi_confirmed=signal_roi_confirmed,
            signal_roi=signal_roi,
            road_roi=(spatial_model.road_roi if spatial_model is not None else None),
            frame=frame,
        )
        if frame_metadata is not None:
            frame_metadata["raw_diagnostics"] = {
                "yolo_a_raw_count": len(raw_normalized_a),
                "yolo_b_raw_count": len(normalized_signal_detections),
                "yolo_b_associated_count": len(signal_detections),
                "signal_roi_confirmed": bool(signal_roi_confirmed),
                "signal_inference_mode": signal_inference_info.get("mode", "full_frame"),
            }
        raw_signal_state = detect_signal_state(
            signal_result,
            signal_roi=signal_roi,
            detections=signal_detections,
            frame=frame,
        )
        raw_signal_conf = max((d.confidence for d in signal_detections), default=(0.65 if raw_signal_state != "unknown" else 0.0))
        if signal_smoother is not None:
            try:
                signal_state = signal_smoother.update(raw_signal_state, confidence=raw_signal_conf)
            except TypeError:
                signal_state = signal_smoother.update(raw_signal_state)
        else:
            signal_state = raw_signal_state
        if violation_engine is not None and hasattr(violation_engine, "observe_signal"):
            violation_engine.observe_signal(frame_index, signal_state)
        if crossing_gates:
            # Per-frame signal timeline: the crossing gate later reads the state AT the crossing frame.
            crossing_gates.observe_signal(frame_index, signal_state)
        # Task 18A / 33F: detection class, multi-aspect signal head, and displayed state must agree per frame.
        display_signal_state = signal_state
        det_aspects_cache: list[tuple[Detection, str, dict[str, Any]]] = []
        for det in signal_detections:
            st = SIGNAL_CLASS_STATES[det.class_name]
            asp = analyze_signal_head_aspects(frame, det.bbox)
            if asp.get("multi_aspect") and asp.get("circular") == "red":
                st = "red"
            det_aspects_cache.append((det, st, asp))
        if signal_state == "unknown" and not signal_roi_confirmed:
            _lit = {
                st for det, st, _ in det_aspects_cache
                if det.confidence >= 0.30 and st in {"red", "yellow", "green"}
            }
            if len(_lit) == 1:
                display_signal_state = next(iter(_lit))
            elif "red" in _lit and any(asp.get("multi_aspect") for _, _, asp in det_aspects_cache):
                display_signal_state = "red"
        _signal_color_map = {
            "red": (0, 0, 255),
            "yellow": (0, 215, 255),
            "green": (0, 200, 0),
            "unknown": (180, 180, 180),
        }
        _signal_label_map = {
            "red": "Đèn đỏ",
            "yellow": "Đèn vàng",
            "green": "Đèn xanh",
            "unknown": "Đèn chưa rõ",
        }
        if signal_roi_confirmed and signal_roi is not None and display_signal_state in {"red", "yellow", "green"}:
            confirmed_aspects = analyze_signal_head_aspects(frame, signal_roi, detections=signal_detections)
            if (
                display_signal_state == "red"
                and confirmed_aspects.get("multi_aspect")
                and confirmed_aspects.get("circular") == "red"
                and confirmed_aspects.get("red_box") is not None
            ):
                draw_box(
                    annotated,
                    *confirmed_aspects["red_box"],
                    "Đèn đỏ",
                    _signal_color_map["red"],
                )
                if confirmed_aspects.get("right_arrow") == "green" and confirmed_aspects.get("green_arrow_box") is not None:
                    draw_box(
                        annotated,
                        *confirmed_aspects["green_arrow_box"],
                        "Rẽ phải →",
                        _signal_color_map["green"],
                    )
                elif confirmed_aspects.get("left_arrow") == "green" and confirmed_aspects.get("green_arrow_box") is not None:
                    draw_box(
                        annotated,
                        *confirmed_aspects["green_arrow_box"],
                        "Rẽ trái ←",
                        _signal_color_map["green"],
                    )
            else:
                # Stable box anchored to confirmed Signal ROI so the lamp box never jitters or disappears on dropout.
                draw_box(
                    annotated,
                    *signal_roi,
                    _signal_label_map[display_signal_state],
                    _signal_color_map[display_signal_state],
                )
        else:
            for detection, state, asp in det_aspects_cache:
                if asp.get("multi_aspect") and asp.get("circular") == "red" and asp.get("red_box") is not None:
                    draw_box(
                        annotated,
                        *asp["red_box"],
                        "Đèn đỏ",
                        _signal_color_map["red"],
                    )
                    if asp.get("right_arrow") == "green" and asp.get("green_arrow_box") is not None:
                        draw_box(
                            annotated,
                            *asp["green_arrow_box"],
                            "Rẽ phải →",
                            _signal_color_map["green"],
                        )
                elif state in {"red", "yellow", "green"}:
                    draw_box(
                        annotated,
                        *detection.bbox,
                        _signal_label_map[state],
                        _signal_color_map[state],
                    )

        # Debug-only ROI polygons & rejected pre-track detections (never drawn on standard output video).
        if show_debug_overlay:
            if vehicle_detection_roi is not None:
                cv2.rectangle(annotated, vehicle_detection_roi[:2], vehicle_detection_roi[2:], (0, 215, 255), 1)
            if signal_roi:
                cv2.rectangle(annotated, signal_roi[:2], signal_roi[2:], (255, 180, 0), 2)
            debug_corridors = (
                vehicle_zone_filter.corridor_rois
                if vehicle_zone_filter is not None and vehicle_zone_filter.corridor_rois
                else (active_detection_filter.corridor_rois if active_detection_filter is not None else ())
            )
            for corridor in debug_corridors:
                lane_points = np.asarray(list(zip(corridor[::2], corridor[1::2])), dtype=np.int32)
                if len(lane_points) == 2:
                    cv2.rectangle(annotated, tuple(lane_points[0]), tuple(lane_points[1]), (255, 0, 180), 2)
                elif len(lane_points) >= 3:
                    cv2.polylines(annotated, [lane_points], True, (255, 0, 180), 2)
            for rej in detection_filter_rejected:
                rx1, ry1, rx2, ry2 = (int(v) for v in rej["bbox"])
                cv2.rectangle(annotated, (rx1, ry1), (rx2, ry2), (130, 130, 130), 1)
                cv2.putText(
                    annotated,
                    f"rej:{rej['reason']}",
                    (rx1, max(14, ry1 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.36,
                    (160, 160, 160),
                    1,
                    cv2.LINE_AA,
                )

        if display_signal_state in {"red", "yellow", "green"}:
            draw_unicode_text(
                annotated,
                _signal_label_map[display_signal_state],
                (24, 42),
                0.60,
                _signal_color_map[display_signal_state],
                2,
            )
        elif show_debug_overlay:
            draw_unicode_text(annotated, "Đèn: UNKNOWN", (24, 42), 0.55, (200, 200, 200), 2)
        gate_suppressed_events: list[dict[str, Any]] = []
        excluded_events: list[dict[str, Any]] = []

        # Layer 2 (Tracking Filter + Runtime Spatial Intelligence) -> Ledger -> Crop Buffer -> Layer 3 (Violation Eligibility).
        eligible_tracked_vehicles: list[Detection] = []
        eligible_entries: list[tuple[Detection, Any, VehicleSpatialAssessment | None]] = []
        tracking_filter_rejected: list[dict[str, Any]] = []
        spatial_assessments_frame: list[VehicleSpatialAssessment] = []
        spatial_category_counts: dict[str, int] = {}
        spatially_eligible_count = 0
        tracking_eligible_count = 0
        enforcement_eligible_count = 0
        violation_engine_inputs_count = 0

        def _history_direction(tid: int | None, cur_cx: float, cur_cy: float) -> str | None:
            if tid is None:
                return None
            prev_st = track_history.get(tid)
            if not prev_st:
                return None
            traj = prev_st.get("trajectory") or []
            if len(traj) < 2:
                return None
            _, sx, sy = traj[max(0, len(traj) - 6)]
            dx, dy = cur_cx - float(sx), cur_cy - float(sy)
            min_dx = max(4.0, frame.shape[1] * 0.015)
            min_dy = max(4.0, frame.shape[0] * 0.015)
            if abs(dx) < min_dx and abs(dy) < min_dy:
                return None
            if abs(dx) >= 1.25 * abs(dy) and abs(dx) >= min_dx:
                return "right" if dx > 0 else "left"
            if abs(dy) >= 1.25 * abs(dx) and abs(dy) >= min_dy:
                return "down" if dy > 0 else "up"
            return None

        for detection in normalized_a:
            class_name = detection.class_name
            x1, y1, x2, y2 = detection.bbox
            track_id = detection.track_id
            label = {"motorcycle": "Xe máy", "motorbike": "Xe máy", "car": "Ô tô", "truck": "Xe tải", "bus": "Xe buýt"}.get(class_name, class_name)

            if class_name not in VEHICLE_CLASSES:
                continue

            if track_id is None:
                # Untracked vehicle (e.g. static image analysis): already passed DetectionFilter.
                if spatial_model is not None:
                    sa_untracked = assess_vehicle_spatial_context(
                        detection.bbox, frame.shape, spatial_model, class_name=class_name, track_id=None, seen_frames=1
                    )
                    spatial_assessments_frame.append(sa_untracked)
                    spatial_category_counts[sa_untracked.object_category] = spatial_category_counts.get(sa_untracked.object_category, 0) + 1
                    if sa_untracked.spatially_eligible:
                        spatially_eligible_count += 1
                    if not sa_untracked.keep_for_tracking:
                        continue
                eligible_tracked_vehicles.append(detection)
                if show_debug_overlay or not use_tracking:
                    draw_box(annotated, x1, y1, x2, y2, label, COLORS_A.get(class_name, (255, 255, 0)))
                continue

            # Layer 2: Tracking Filter runs BEFORE ledger, drawing, or ViolationEngine.
            zone_decision = None
            if vehicle_zone_filter is not None:
                zone_decision = vehicle_zone_filter.update(track_id, detection.bbox, frame_index)
                lane_filter_counts[zone_decision.status] = lane_filter_counts.get(zone_decision.status, 0) + 1

            # Task 13B: Execute real per-box Spatial Intelligence assessment inside runtime loop.
            spatial_assessment: VehicleSpatialAssessment | None = None
            if spatial_model is not None:
                prev_hist = track_history.get(track_id)
                cur_cx_pt = float((x1 + x2) / 2.0)
                cur_cy_pt = float(y2)
                obs_dir = (
                    zone_decision.direction
                    if (zone_decision is not None and zone_decision.direction)
                    else _history_direction(track_id, cur_cx_pt, cur_cy_pt)
                )
                seen_n = int(prev_hist.get("seen_frames", 0)) + 1 if prev_hist is not None else 1
                grace_active = bool(
                    zone_decision is not None
                    and zone_decision.status == "outside_lane"
                    and not zone_decision.should_forget
                )
                spatial_assessment = assess_vehicle_spatial_context(
                    detection.bbox,
                    frame.shape,
                    spatial_model,
                    class_name=class_name,
                    track_id=track_id,
                    observed_direction=obs_dir,
                    seen_frames=seen_n,
                    outside_grace_active=grace_active,
                )
                spatial_assessments_frame.append(spatial_assessment)
                spatial_category_counts[spatial_assessment.object_category] = (
                    spatial_category_counts.get(spatial_assessment.object_category, 0) + 1
                )
                if spatial_assessment.spatially_eligible:
                    spatially_eligible_count += 1
                if spatial_assessment.tracking_eligible:
                    tracking_eligible_count += 1
                if spatial_assessment.enforcement_eligible:
                    enforcement_eligible_count += 1

            display_allowed = zone_decision.display_eligible if zone_decision is not None else True
            # Task 13B: Spatial assessment genuinely gates corridor TrackLedger & CropBuffer!
            # Off-road/sidewalk, noise boxes, opposing-lane, and cross-traffic tracks never pollute TrackLedger.
            spatial_tracking_allowed = spatial_assessment.tracking_eligible if spatial_assessment is not None else True
            if not display_allowed or not spatial_tracking_allowed:
                if violation_engine is not None and (
                    zone_decision is None
                    or zone_decision.status in {"opposite_direction", "cross_traffic"}
                    or getattr(zone_decision, "should_forget", True)
                    or (spatial_assessment is not None and not spatial_assessment.tracking_eligible)
                ):
                    violation_engine.forget_track(track_id)
                # Keep lightweight trajectory history for direction inference on unconfirmed displays
                # without adding out-of-corridor/off-road tracks into TrackLedger or CropBuffer.
                if spatial_assessment is not None and not spatial_model.geometry_confirmed:
                    hist_entry = track_history.setdefault(
                        track_id,
                        {
                            "cx": float((x1 + x2) / 2.0),
                            "cy": float(y2),
                            "crossed": False,
                            "seen_frames": 0,
                            "track_stable": False,
                            "last_signal_state": signal_state,
                            "last_seen_frame": frame_index,
                            "trajectory": [],
                        },
                    )
                    hist_entry["seen_frames"] = int(hist_entry.get("seen_frames", 0)) + 1
                    hist_entry["last_seen_frame"] = frame_index
                    hist_traj = hist_entry.setdefault("trajectory", [])
                    hist_traj.append((frame_index, float((x1 + x2) / 2.0), float(y2)))
                    del hist_traj[:-64]
                rej_reason = (
                    spatial_assessment.object_category
                    if (spatial_assessment is not None and not spatial_tracking_allowed)
                    else (zone_decision.status if zone_decision is not None else "filtered")
                )
                tracking_filter_rejected.append({
                    "track_id": track_id,
                    "class_name": class_name,
                    "bbox": [round(float(v), 2) for v in detection.bbox],
                    "direction": (
                        spatial_assessment.observed_direction
                        if spatial_assessment is not None
                        else (zone_decision.direction if zone_decision is not None else None)
                    ),
                    "reason": rej_reason,
                })
                if show_debug_overlay:
                    cv2.rectangle(annotated, (int(x1), int(y1)), (int(x2), int(y2)), (90, 90, 200), 1)
                    cv2.putText(
                        annotated,
                        f"ID {track_id} {rej_reason}",
                        (int(x1), max(14, int(y1) - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.38,
                        (120, 120, 230),
                        1,
                        cv2.LINE_AA,
                    )
                continue

            # Task 14F: local crossing-gate scope.  Vehicles of a gated approach that are still far
            # away from (or well beyond) the stop-line never enter the TrackLedger / CropBuffer /
            # ViolationEngine -- only the short pre-line strip, the line and the post-line strip count.
            # A vehicle that already produced a violation keeps being drawn for visual evidence.
            if crossing_gates and spatial_assessment is not None and spatial_assessment.associated_corridor_id is not None:
                _scope_gate = crossing_gates.gate_for(spatial_assessment.associated_corridor_id)
                _already_flagged = bool((track_history.get(track_id) or {}).get("crossed"))
                if _scope_gate is not None and not _already_flagged and not _scope_gate.in_zone((float((x1 + x2) / 2.0), float(y2)), bbox=detection.bbox):
                    if violation_engine is not None:
                        violation_engine.forget_track(track_id)
                    tracking_filter_rejected.append({
                        "track_id": track_id,
                        "class_name": class_name,
                        "bbox": [round(float(v), 2) for v in detection.bbox],
                        "direction": spatial_assessment.observed_direction,
                        "reason": "outside_local_crossing_gate",
                    })
                    continue

            eligible_tracked_vehicles.append(detection)
            eligible_entries.append((detection, zone_decision, spatial_assessment))

        # Update VehicleTrackLedger BEFORE ViolationEngine so ID switches and short-gap
        # motion-predicted re-associations resolve to a stable vehicle_journey_id first.
        corridor_by_track: dict[int, int | str | None] = {}
        direction_by_track: dict[int, str | None] = {}
        for det, zd, sa in eligible_entries:
            if det.track_id is not None:
                if sa is not None and sa.associated_corridor_id is not None:
                    corridor_by_track[det.track_id] = sa.associated_corridor_id
                elif zd is not None:
                    corridor_by_track[det.track_id] = getattr(zd, "corridor_index", None)
                direction_by_track[det.track_id] = (
                    sa.observed_direction
                    if (sa is not None and sa.observed_direction)
                    else (zd.direction if zd is not None else None)
                )
        if track_ledger is not None:
            try:
                tracking_stats = track_ledger.update(
                    eligible_tracked_vehicles,
                    frame_index,
                    corridor_by_track=corridor_by_track,
                    direction_by_track=direction_by_track,
                )
            except TypeError:
                tracking_stats = track_ledger.update(eligible_tracked_vehicles, frame_index)
        else:
            tracking_stats = None

        # Propagate verified journey re-association into VehicleZoneFilter so the
        # newly assigned ByteTrack ID preserves its confirmed direction & trajectory.
        if (
            vehicle_zone_filter is not None
            and track_ledger is not None
            and getattr(track_ledger, "last_reassociations", None)
            and hasattr(vehicle_zone_filter, "inherit_track")
        ):
            reassoc_by_new = {new_tid: old_tid for old_tid, new_tid, _jid in track_ledger.last_reassociations}
            updated_entries: list[tuple[Detection, Any, VehicleSpatialAssessment | None]] = []
            for det, zd, sa in eligible_entries:
                if det.track_id is not None and det.track_id in reassoc_by_new:
                    old_tid = reassoc_by_new[det.track_id]
                    if crossing_gates:
                        crossing_gates.inherit_track(old_tid, det.track_id)
                    if vehicle_zone_filter.inherit_track(old_tid, det.track_id):
                        prev_status = zd.status if zd is not None else None
                        zd = vehicle_zone_filter.update(det.track_id, det.bbox, frame_index)
                        if prev_status is not None and zd.status != prev_status:
                            prev_count = lane_filter_counts.get(prev_status, 0) - 1
                            if prev_count <= 0:
                                lane_filter_counts.pop(prev_status, None)
                            else:
                                lane_filter_counts[prev_status] = prev_count
                            lane_filter_counts[zd.status] = lane_filter_counts.get(zd.status, 0) + 1
                        # Re-evaluate spatial assessment after track inheritance so confirmed
                        # direction & multi-frame history carry over cleanly across short occlusion gaps.
                        if spatial_model is not None:
                            old_hist = track_history.get(old_tid)
                            inherited_seen = max(
                                2,
                                int(old_hist.get("seen_frames", 1)) + 1 if old_hist is not None else 2,
                            )
                            sa = assess_vehicle_spatial_context(
                                det.bbox,
                                frame.shape,
                                spatial_model,
                                class_name=det.class_name,
                                track_id=det.track_id,
                                observed_direction=zd.direction if zd is not None else None,
                                seen_frames=inherited_seen,
                                outside_grace_active=bool(zd is not None and zd.status == "outside_lane_grace"),
                            )
                            if old_hist is not None and det.track_id not in track_history:
                                track_history[det.track_id] = {
                                    **dict(old_hist),
                                    "seen_frames": inherited_seen,
                                    "track_stable": True,
                                    "last_seen_frame": frame_index,
                                }
                        if not zd.display_eligible:
                            if violation_engine is not None and (
                                zd.status in {"opposite_direction", "cross_traffic"}
                                or getattr(zd, "should_forget", True)
                            ):
                                violation_engine.forget_track(det.track_id)
                            tracking_filter_rejected.append({
                                "track_id": det.track_id,
                                "class_name": det.class_name,
                                "bbox": [round(float(v), 2) for v in det.bbox],
                                "direction": zd.direction,
                                "reason": zd.status,
                            })
                            continue
                updated_entries.append((det, zd, sa))
            eligible_entries = updated_entries
        if track_crop_buffer is not None:
            track_crop_buffer.prune(frame_index)
            all_eligible_bboxes = [det.bbox for det, _zd, _sa in eligible_entries]
            for idx_det, (det, _zd, _sa) in enumerate(eligible_entries):
                assert det.track_id is not None
                jid = track_ledger.track_to_entity.get(det.track_id) if track_ledger is not None else None
                others = [b for j, b in enumerate(all_eligible_bboxes) if j != idx_det]
                track_crop_buffer.record(
                    track_id=det.track_id,
                    journey_id=jid,
                    frame_index=frame_index,
                    frame=frame,
                    bbox=det.bbox,
                    detection_conf=det.confidence,
                    other_bboxes=others,
                )

        for detection, zone_decision, spatial_assessment in eligible_entries:
            class_name = detection.class_name
            conf = detection.confidence
            x1, y1, x2, y2 = detection.bbox
            track_id = detection.track_id
            assert track_id is not None
            label = {"motorcycle": "Xe máy", "motorbike": "Xe máy", "car": "Ô tô", "truck": "Xe tải", "bus": "Xe buýt"}.get(class_name, class_name)
            vehicle_journey_id = track_ledger.track_to_entity.get(track_id) if track_ledger is not None else None

            # Use road-contact bottom-centre consistently with lane membership
            # and ViolationEngine crossing geometry.
            cx = float((x1 + x2) / 2.0)
            cy = float(y2)
            previous = track_history.get(track_id)
            if previous is not None and frame_index - int(previous.get("last_seen_frame", frame_index)) > 30:
                if violation_engine is not None:
                    violation_engine.forget_track(track_id)
                track_history.pop(track_id, None)
                previous = None
            if previous is None:
                track_history[track_id] = {
                    "cx": cx,
                    "cy": cy,
                    "crossed": False,
                    "seen_frames": 0,
                    "track_stable": False,
                    "last_signal_state": signal_state,
                    "last_seen_frame": frame_index,
                    "trajectory": [],
                }
                previous = track_history[track_id]
            previous["seen_frames"] = int(previous.get("seen_frames", 1)) + 1
            previous["track_stable"] = previous["seen_frames"] >= 2
            trajectory = previous.setdefault("trajectory", [])
            trajectory.append((frame_index, cx, cy))
            del trajectory[:-64]
            already_recorded = bool(
                not (previous and previous.get("excluded_non_motor"))
                and (
                    (previous and previous.get("crossed"))
                    or (
                        violation_engine is not None
                        and vehicle_journey_id is not None
                        and vehicle_journey_id in getattr(violation_engine, "recorded_journeys", ())
                    )
                )
            )

            # Layer 3: Violation Eligibility (strictly obeys StopLineConfig.enabled,
            # VehicleZoneFilter, AND Task 13B/14A Spatial Intelligence corridor binding + Zone 3).
            spatial_allows_violation = True
            spatial_allows_preline_seeding = False
            active_post_line_region: tuple[int, ...] | None = None
            active_corridor_id: str | None = (
                spatial_assessment.associated_corridor_id
                if spatial_assessment is not None
                else None
            )
            active_stop_line_id: str | None = (
                spatial_assessment.bound_stop_line_id
                if spatial_assessment is not None
                else None
            )
            active_signal_cluster_id: str | None = (
                spatial_assessment.bound_signal_cluster_id
                if spatial_assessment is not None
                else None
            )
            if spatial_model is not None:
                binding = (
                    spatial_model.binding_for_corridor(spatial_assessment.associated_corridor_id)
                    if spatial_assessment is not None
                    else None
                )
                if binding is not None and binding.post_line_violation_region is not None:
                    active_post_line_region = binding.post_line_violation_region
                signal_binding_ok = bool(
                    binding is not None
                    and binding.signal_roi is not None
                    and (signal_roi is None or tuple(int(v) for v in binding.signal_roi) == tuple(int(v) for v in signal_roi))
                )
                stopline_binding_ok = bool(
                    binding is not None
                    and binding.stop_line_endpoints is not None
                    and binding.enforcement_ready
                )
                spatial_allows_violation = bool(
                    spatial_assessment is not None
                    and spatial_assessment.enforcement_eligible
                    and spatial_assessment.violation_eligible
                    and signal_binding_ok
                    and stopline_binding_ok
                )
                # When inside a confirmed, unambiguously bound enforcement corridor and waiting
                # 1 frame for multi-frame direction confirmation (corridor_pending), allow
                # ViolationEngine to seed pre-line anchor with direction_allowed=False (0 violation emitted).
                spatial_allows_preline_seeding = bool(
                    not spatial_allows_violation
                    and spatial_model.geometry_confirmed
                    and spatial_assessment is not None
                    and spatial_assessment.object_category in {"corridor_pending", "distant_valid", "corridor_edge_valid", "corridor_aligned"}
                    and spatial_assessment.direction_relation == "pending_unknown"
                    and signal_binding_ok
                    and stopline_binding_ok
                )
            gate_candidate = None
            if crossing_gates and active_corridor_id is not None:
                _obs_gate = crossing_gates.gate_for(active_corridor_id)
                if _obs_gate is not None:
                    _obs_gate.observe(track_id, (cx, cy), frame_index, timestamp_seconds, bbox=detection.bbox)
                    gate_candidate = _obs_gate.candidates.get(track_id)
            if violation_engine is not None and use_tracking and (spatial_allows_violation or spatial_allows_preline_seeding):
                eval_kwargs: dict[str, Any] = {"frame_shape": frame.shape}
                if vehicle_journey_id is not None:
                    eval_kwargs["journey_id"] = vehicle_journey_id
                if active_post_line_region is not None:
                    eval_kwargs["post_line_violation_region"] = active_post_line_region
                if vehicle_zone_filter is None:
                    if spatial_allows_violation:
                        violation_engine_inputs_count += 1
                    try:
                        should_violate = violation_engine.evaluate(
                            detection,
                            signal_state=signal_state,
                            direction_allowed=bool(spatial_allows_violation),
                            direction_status="allowed_direction" if spatial_allows_violation else "direction_pending",
                            **eval_kwargs,
                        )
                    except TypeError:
                        should_violate = violation_engine.evaluate(detection, signal_state=signal_state, frame_shape=frame.shape) if spatial_allows_violation else False
                elif zone_decision is not None and zone_decision.configured and zone_decision.inside_lane:
                    if zone_decision.status in {"opposite_direction", "cross_traffic"}:
                        violation_engine.forget_track(track_id)
                        should_violate = False
                    else:
                        effective_dir_allowed = bool(zone_decision.allowed and spatial_allows_violation)
                        effective_dir_status = zone_decision.status if spatial_allows_violation else "direction_pending"
                        if spatial_allows_violation:
                            violation_engine_inputs_count += 1
                        # Pass the REAL smoothed signal_state (never fabricate 'unknown' on direction_pending);
                        # gate violation emission separately via direction_allowed/direction_status.
                        dir_kwargs = {
                            **eval_kwargs,
                            "direction_allowed": effective_dir_allowed,
                            "direction_status": effective_dir_status,
                        }
                        try:
                            should_violate = violation_engine.evaluate(detection, signal_state=signal_state, **dir_kwargs)
                        except TypeError:
                            should_violate = violation_engine.evaluate(detection, signal_state=signal_state, frame_shape=frame.shape) if spatial_allows_violation else False
                else:
                    if zone_decision is None or getattr(zone_decision, "should_forget", True):
                        violation_engine.forget_track(track_id)
                    should_violate = False
            else:
                if violation_engine is not None and spatial_model is not None and not spatial_allows_violation:
                    if spatial_assessment is not None and not spatial_assessment.tracking_eligible:
                        violation_engine.forget_track(track_id)
                should_violate = False

            # Task 14F event-first confirmation: the ViolationEngine alone is no longer sufficient.
            # The local crossing gate must have seen THIS track move pre-line -> post-line on the same
            # stop-line segment in the allowed direction and the signal AT that frame must be RED.
            if should_violate and crossing_gates:
                _gate_for_event = crossing_gates.gate_for(active_corridor_id)
                if _gate_for_event is not None:
                    gate_candidate = _gate_for_event.candidates.get(track_id)
                    if gate_candidate is None or not gate_candidate.is_red_light_crossing:
                        gate_suppressed_events.append({
                            "track_id": track_id,
                            "frame_index": frame_index,
                            "corridor_id": active_corridor_id,
                            "gate_status": _gate_for_event.status_of(track_id),
                            "gate_classification": gate_candidate.classification if gate_candidate else None,
                        })
                        should_violate = False

            vx1_i = vy1_i = 0
            plate_text = "UNKNOWN"
            confidence = 0.0
            plate_crop: np.ndarray | None = None
            ocr_details: dict[str, Any] = {}
            best_vehicle_crop: np.ndarray | None = None
            crop_meta: dict[str, Any] = {}
            _verification: dict[str, Any] = {}
            _decision: dict[str, Any] = {"status": "UNVERIFIED", "excluded": False, "vehicle_class": class_name}
            if should_violate:
                vx1_i, vy1_i = max(0, int(x1)), max(0, int(y1))
                vx2_i, vy2_i = min(frame.shape[1], int(x2)), min(frame.shape[0], int(y2))
                vehicle_crop = frame[vy1_i:vy2_i, vx1_i:vx2_i]
                (
                    plate_text,
                    confidence,
                    plate_crop,
                    ocr_details,
                    best_vehicle_crop,
                    crop_meta,
                ) = resolve_violation_plate_from_crops(
                    current_vehicle_crop=vehicle_crop,
                    current_frame_index=frame_index,
                    track_id=track_id,
                    journey_id=vehicle_journey_id,
                    track_crop_buffer=track_crop_buffer,
                    plate_detector=plate_detector,
                    device=device,
                    timings=timings,
                    vehicle_type=classify_vehicle_name(class_name),
                )
                # Event-first vehicle classification (YOLO-A on the event crops) + non-motor guard.
                _verification = verify_vehicle_class_on_crops(
                    vehicle_detector,
                    [best_vehicle_crop, vehicle_crop],
                    aliases=VEHICLE_CLASS_ALIASES,
                    device=device,
                )
                _decision = decide_event_vehicle(
                    VEHICLE_CLASS_ALIASES.get(class_name, class_name),
                    _verification,
                    plate_evidence=bool(plate_crop is not None),
                )
                if _decision["excluded"] and (crossing_gates or isinstance(vehicle_detector, YOLO)):
                    excluded_events.append({
                        "track_id": track_id,
                        "frame_index": frame_index,
                        "status": _decision["status"],
                        "reason": _decision["reason"],
                        "yolo_a_class": class_name,
                        "verification": _verification,
                    })
                    if previous is not None:
                        previous["excluded_non_motor"] = True
                    should_violate = False
                else:
                    class_name = _decision["vehicle_class"]
                    label = {"motorcycle": "Xe máy", "motorbike": "Xe máy", "car": "Ô tô", "truck": "Xe tải", "bus": "Xe buýt"}.get(class_name, class_name)

            if should_violate:
                draw_unicode_text(
                    annotated,
                    "RED-LIGHT VIOLATION · PHƯƠNG TIỆN VƯỢT ĐÈN ĐỎ",
                    (24, 82),
                    0.62,
                    (255, 255, 255),
                    2,
                )
                corr_banner = f" · {active_corridor_id}" if active_corridor_id else ""
                draw_unicode_text(
                    annotated,
                    f"Track {track_id}{corr_banner} · {timestamp_seconds:.2f}s · Đèn đỏ" if timestamp_seconds is not None else f"Track {track_id}{corr_banner} · Đèn đỏ",
                    (24, 116),
                    0.48,
                    (255, 255, 255),
                    2,
                )
                plate_bbox_on_current_frame: list[int] | None = None
                plate_bbox_meta: list[int] | None = None
                local_pb = crop_meta.get("plate_bbox_in_vehicle_crop") if isinstance(crop_meta, dict) else None
                if local_pb and len(local_pb) == 4:
                    if crop_meta.get("best_crop_frame_index") == frame_index:
                        plate_bbox_on_current_frame = [
                            max(0, min(frame.shape[1], vx1_i + int(local_pb[0]))),
                            max(0, min(frame.shape[0], vy1_i + int(local_pb[1]))),
                            max(0, min(frame.shape[1], vx1_i + int(local_pb[2]))),
                            max(0, min(frame.shape[0], vy1_i + int(local_pb[3]))),
                        ]
                        plate_bbox_meta = list(plate_bbox_on_current_frame)
                    else:
                        # Preserve local plate bbox in best_vehicle_crop coordinates for metadata without drawing on current frame.
                        plate_bbox_meta = [int(local_pb[0]), int(local_pb[1]), int(local_pb[2]), int(local_pb[3])]
                engine_history = violation_engine.history.get(track_id) if violation_engine is not None else None
                crossing_timestamp = (
                    engine_history.get("crossing_timestamp")
                    if engine_history is not None
                    else timestamp_seconds
                )
                crossing_signal_state = (
                    engine_history.get("crossing_signal", "unknown")
                    if engine_history is not None else "unknown"
                )
                crossing_frame_index = (
                    engine_history.get("crossing_frame_index")
                    if engine_history is not None else frame_index
                )
                crossing_interpolated = bool(
                    engine_history.get("crossing_interpolated", False)
                    if engine_history is not None else False
                )
                crossing_gap_frames = int(
                    engine_history.get("crossing_gap_frames", 1)
                    if engine_history is not None else 1
                )
                crossing_timestamp_basis = (
                    engine_history.get("crossing_timestamp_basis", "interpolated_adjacent_frames")
                    if engine_history is not None else "direct_observation"
                )
                events.append(
                    {
                        "track_id": track_id,
                        "corridor_id": active_corridor_id,
                        "stop_line_id": active_stop_line_id,
                        "signal_cluster_id": active_signal_cluster_id,
                        "post_line_violation_region": list(active_post_line_region) if active_post_line_region else None,
                        "vehicle_journey_id": vehicle_journey_id,
                        "vehicle_type": classify_vehicle_name(class_name),
                        "signal_state": crossing_signal_state,
                        "crossing_signal_state": crossing_signal_state,
                        "confidence": conf,
                        "plate": plate_text,
                        "plate_confidence": confidence,
                        "plate_bbox": plate_bbox_meta,
                        "ocr_details": ocr_details,
                        "plate_crop": plate_crop,
                        "best_vehicle_crop": best_vehicle_crop,
                        "best_crop_meta": crop_meta,
                        "frame_index": frame_index,
                        "source_id": source_id,
                        "timestamp": timestamp_seconds,
                        "source_timestamp_seconds": timestamp_seconds,
                        "crossing_timestamp_seconds": crossing_timestamp,
                        "confirmation_timestamp_seconds": timestamp_seconds,
                        "crossing_frame_index": crossing_frame_index,
                        "confirmation_frame_index": frame_index,
                        "crossing_interpolated": crossing_interpolated,
                        "crossing_gap_frames": crossing_gap_frames,
                        "crossing_timestamp_basis": crossing_timestamp_basis,
                        "crossing_gate": gate_candidate.as_dict() if gate_candidate is not None else None,
                        "vehicle_class_verification": _verification,
                        "vehicle_class_status": _decision["status"],
                        "x1": int(x1),
                        "y1": int(y1),
                        "x2": int(x2),
                        "y2": int(y2),
                    }
                )
                if ocr_results is not None and not (analysis_mode and run_ocr):
                    row = _recognition_row(vehicle=detection, plate=None, details=ocr_details)
                    row["detection_status"] = "plate_detected_associated" if plate_crop is not None else "vehicle_detected_no_plate"
                    row["plate_detection_confidence"] = round(float(confidence), 3) if confidence else None
                    if plate_crop is not None:
                        row["_plate_crop"] = plate_crop
                    ocr_results.append(row)
                if previous is not None:
                    previous["crossed"] = True
                    previous["violation_corridor_id"] = active_corridor_id
                    previous["violation_plate_text"] = plate_text
                    previous["violation_plate_bbox"] = plate_bbox_on_current_frame
                    previous["violation_plate_crop"] = (
                        plate_crop.copy() if isinstance(plate_crop, np.ndarray) and plate_crop.size > 0 else None
                    )
                    previous["violation_vehicle_type"] = classify_vehicle_name(class_name)
                already_recorded = True

            # Draw exactly ONE clean bounding box per eligible vehicle (no overlapping duplicate boxes).
            # Mandatory visual acceptance layout applies ONLY to ViolationEngine-confirmed violators.
            if already_recorded:
                v_cid = (previous or {}).get("violation_corridor_id") or active_corridor_id
                v_pb = (previous or {}).get("violation_plate_bbox") if should_violate else None
                v_pt = (previous or {}).get("violation_plate_text")
                v_pc = (previous or {}).get("violation_plate_crop")
                v_cls = (previous or {}).get("violation_vehicle_type") or class_name
                draw_confirmed_violation_annotation(
                    annotated,
                    bbox=(x1, y1, x2, y2),
                    class_name=v_cls,
                    track_id=track_id,
                    plate_crop=v_pc,
                    plate_text=v_pt,
                    corridor_id=v_cid,
                    plate_bbox=v_pb,
                    show_debug=show_debug_overlay,
                )
            elif show_debug_overlay or not use_tracking:
                box_label = f"{label} #{track_id}" if show_debug_overlay else label
                if show_debug_overlay and zone_decision is not None and zone_decision.direction:
                    box_label = f"{box_label} ({zone_decision.direction})"
                draw_box(annotated, x1, y1, x2, y2, box_label, COLORS_A.get(class_name, (255, 255, 0)))

            previous["cx"] = cx
            previous["cy"] = cy
            previous["last_signal_state"] = signal_state
            previous["last_seen_frame"] = frame_index

        normalized_a = eligible_tracked_vehicles

        normalized_b = []
        if analysis_mode and run_ocr:
            c_started = time.perf_counter()
            predict_kwargs_c = {
                "source": frame,
                "imgsz": imgsz_b,
                "conf": 0.22,
                "verbose": False,
                "device": device,
            }
            if device.startswith("cuda"):
                predict_kwargs_c["half"] = True
            result_c = plate_detector.predict(**predict_kwargs_c)[0]
            timings['plate_detection_seconds'] = timings.get('plate_detection_seconds', 0.0) + time.perf_counter() - c_started
            timings['plate_analysis_calls'] = timings.get('plate_analysis_calls', 0) + 1
            normalized_b = normalize_result_boxes(
            result_c,
            frame_index=frame_index,
            source_id=source_id,
            timestamp=timestamp_seconds,
            model_type="plate_detector",
            )
        vehicle_detections = [detection for detection in normalized_a if detection.class_name in VEHICLE_CLASSES]
        associated_plate_ids: set[int] = set()
        associated_vehicle_ids: set[int] = set()

        def _is_valid_plate_for_vehicle(plate_det: Detection, veh_det: Detection | None) -> bool:
            """Strict P0-2 vehicle-bound plate geometry filter (rejects side-wall ads/banners like LALAMOVE)."""
            if veh_det is None:
                return False
            px1, py1, px2, py2 = plate_det.bbox
            vx1, vy1, vx2, vy2 = veh_det.bbox
            pw, ph = max(1.0, px2 - px1), max(1.0, py2 - py1)
            vw, vh = max(1.0, vx2 - vx1), max(1.0, vy2 - vy1)
            p_area = pw * ph
            v_area = vw * vh
            ix1, iy1 = max(px1, vx1), max(py1, vy1)
            ix2, iy2 = min(px2, vx2), min(py2, vy2)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            if (inter / p_area) < 0.70:
                return False
            pcx, pcy = 0.5 * (px1 + px2), 0.5 * (py1 + py2)
            rel_y = (pcy - vy1) / vh
            vtype = classify_vehicle_name(veh_det.class_name)
            # Plates sit on lower bumper/tailgate, never upper cargo walls or windshields
            if vtype in {"car", "truck", "bus"}:
                if rel_y < 0.42 or (pw / vw) > 0.58 or (p_area / v_area) > 0.14:
                    return False
            else:
                if rel_y < 0.35 or (pw / vw) > 0.72:
                    return False
            return True

        def _is_ad_banner_text(details_dict: dict[str, Any]) -> bool:
            if details_dict.get("validation_status") == "format_valid":
                return False
            raw_txt = str(details_dict.get("raw_ocr") or "").upper()
            letters = sum(ch.isalpha() for ch in raw_txt)
            digits = sum(ch.isdigit() for ch in raw_txt)
            return letters >= 4 and digits == 0

        if ocr_results is not None:
            plates_by_vehicle: dict[int, list[tuple[Detection, dict[str, Any], np.ndarray]]] = {}
            unmatched: list[tuple[Detection, dict[str, Any], np.ndarray]] = []
            for detection in normalized_b:
                x1, y1, x2, y2 = detection.bbox
                plate_crop = frame[
                    max(0, int(y1)):min(frame.shape[0], int(y2)),
                    max(0, int(x1)):min(frame.shape[1], int(x2)),
                ]
                vehicle = associate_plate_to_vehicle(detection, vehicle_detections)
                if not _is_valid_plate_for_vehicle(detection, vehicle):
                    continue
                cache_key = ('track', vehicle.track_id) if vehicle is not None and vehicle.track_id is not None else None
                cached = ocr_cache.get(cache_key) if ocr_cache is not None and cache_key is not None else None
                details = cached['details'] if cached else {"raw_ocr": "UNKNOWN", "normalized_ocr": "UNKNOWN", "validation_status": "not_read"}
                # Reuse a track's recent OCR, but retry on a materially better
                # crop or after a cooldown. Never cache across jobs.
                crop_area = plate_crop.shape[0] * plate_crop.shape[1]
                now_source = timestamp_seconds or 0.0
                should_read = run_ocr and (cached is None or crop_area > cached['area'] * 1.5 or now_source - cached['timestamp'] >= 2.0)
                if should_read:
                    ocr_started = time.perf_counter()
                    assoc_vtype = classify_vehicle_name(vehicle.class_name) if vehicle is not None else None
                    details = ocr_plate_details(plate_crop, vehicle_type=assoc_vtype)
                    timings['ocr_seconds'] = timings.get('ocr_seconds', 0.0) + time.perf_counter() - ocr_started
                    timings['ocr_calls'] = timings.get('ocr_calls', 0) + 1
                    if ocr_cache is not None and cache_key is not None:
                        ocr_cache[cache_key] = {'details': details, 'area': crop_area, 'timestamp': now_source, 'frame_index': frame_index, 'crop': plate_crop.copy(), 'bbox': list(detection.bbox)}
                if ocr_cache is not None and cache_key is not None:
                    cached = ocr_cache.get(cache_key)
                source_crop = cached['crop'] if cached else plate_crop
                details = {**details, 'ocr_source_frame_index': cached['frame_index'] if cached else frame_index, 'ocr_source_timestamp_seconds': cached['timestamp'] if cached else timestamp_seconds, 'ocr_source_bbox': cached['bbox'] if cached else list(detection.bbox)}
                if vehicle is None or _is_ad_banner_text(details):
                    unmatched.append((detection, details, source_crop))
                    continue
                plates_by_vehicle.setdefault(id(vehicle), []).append((detection, details, source_crop))
                associated_plate_ids.add(id(detection))
                associated_vehicle_ids.add(id(vehicle))

            for vehicle in vehicle_detections:
                candidates = plates_by_vehicle.get(id(vehicle), [])
                if candidates:
                    selected = max(
                        candidates,
                        key=lambda item: (
                            item[1].get("validation_status") == "format_valid",
                            item[1].get("agreement_count", 0),
                            item[1].get("ocr_confidence") or 0.0,
                            item[0].confidence,
                        ),
                    )
                    detection, details, plate_crop = selected
                    row = _recognition_row(vehicle=vehicle, plate=detection, details=details)
                    plate_label = str(row['plate'] or 'UNKNOWN')
                    if plate_label != "UNKNOWN":
                        draw_box(annotated, *detection.bbox, plate_label, (255, 0, 255))
                    elif show_debug_overlay:
                        px1, py1, px2, py2 = [int(round(v)) for v in detection.bbox]
                        cv2.rectangle(annotated, (px1, py1), (px2, py2), (255, 0, 255), 1)
                    row["_plate_crop"] = plate_crop
                    ocr_results.append(row)
                else:
                    ocr_results.append(
                        _recognition_row(
                            vehicle=vehicle,
                            plate=None,
                            details={"raw_ocr": "UNKNOWN", "normalized_ocr": "UNKNOWN", "validation_status": "no_plate"},
                        )
                    )

            # An unmatched plate remains visible as an independent detection,
            # but it is never turned into a guessed vehicle type.
            for detection, details, plate_crop in unmatched:
                row = _recognition_row(vehicle=None, plate=detection, details=details)
                row["_plate_crop"] = plate_crop
                ocr_results.append(row)

        if frame_metadata is not None:
            tracked_ids = {item.track_id for item in vehicle_detections if item.track_id is not None}
            frame_metadata.update({
                'signal_state': signal_state,
                'raw_signal_state': raw_signal_state,
                'signal_inference_mode': signal_inference_info.get('mode'),
                'signal_crop_box': signal_inference_info.get('crop_box'),
                'signal_crop_scale': signal_inference_info.get('scale'),
                'vehicle_detections': len(vehicle_detections),
                'raw_vehicle_detections_before_roi': raw_vehicle_detection_count,
                'raw_vehicle_detections_before_lane_roi': raw_vehicle_detections_before_lane_roi,
                'filtered_vehicle_detections_before_track': raw_vehicle_detections_before_lane_roi,
                'detection_filter_counts': detection_filter_counts,
                'detection_filter_rejected': detection_filter_rejected,
                'detection_filter_warning': detection_filter_warning,
                'tracking_filter_rejected': tracking_filter_rejected,
                'tracked_vehicle_detections': sum(item.track_id is not None for item in vehicle_detections),
                'active_track_ids': len(tracked_ids),
                'signal_detections': len(signal_detections),
                'plate_detections': len(normalized_b),
                'lane_filter_counts': lane_filter_counts,
                'lane_filter_configured': vehicle_zone_filter.configured if vehicle_zone_filter is not None else None,
                'tracking_stats': tracking_stats,
                'spatial_runtime': {
                    'active': spatial_model is not None,
                    'raw_detections': raw_vehicle_detection_count,
                    'after_detection_filter': raw_vehicle_detections_before_lane_roi,
                    'spatially_eligible_count': spatially_eligible_count,
                    'tracking_eligible_count': tracking_eligible_count,
                    'enforcement_eligible_count': enforcement_eligible_count,
                    'violation_engine_inputs_count': violation_engine_inputs_count,
                    'gate_suppressed_events': gate_suppressed_events,
                    'excluded_events': excluded_events,
                    'display_signal_state': display_signal_state,
                    'category_counts': dict(spatial_category_counts),
                    'assessments': [item.as_dict() for item in spatial_assessments_frame],
                },
                'detections': [item.as_dict() for item in normalized_a + signal_detections + normalized_b],
            })
    return annotated, events


def process_frame(frame: np.ndarray, conf_a: float, conf_b: float, imgsz_a: int, imgsz_b: int) -> np.ndarray:
    annotated, _ = process_traffic_frame(frame, conf_a, conf_b, imgsz_a, imgsz_b)
    return annotated


def _live_camera_processor(camera_id: str):
    session_id = f"live_{camera_id}_{uuid.uuid4().hex[:10]}"

    def process(frame: np.ndarray, active_camera_id: str) -> np.ndarray:
        # Atomically acquire an immutable, validated per-camera snapshot & components.
        # Isolated strictly by active_camera_id; never reads upload AutoGeometry contexts.
        bundle = LIVE_CAMERA_RUNTIME_MANAGER.acquire_runtime_bundle(
            active_camera_id,
            frame.shape[:2],
            zone_loader=get_camera_zone,
            session_id=session_id,
        )
        snapshot = bundle.snapshot
        index = int(bundle.frame_index)
        metadata: dict[str, Any] = {}
        live_zone_meta = {
            "allowed_direction": snapshot.allowed_direction,
            "config_version": snapshot.config_version,
        }
        live_spatial_model = build_spatial_model_from_camera_zone(
            active_camera_id,
            live_zone_meta,
            frame.shape[1],
            frame.shape[0],
            scaled_stop_line=snapshot.stop_line,
            scaled_signal_roi=snapshot.signal_roi,
            scaled_lane_roi=snapshot.lane_roi,
            scaled_detection_roi=snapshot.vehicle_detection_roi,
        )
        _gate_key = (bundle.session_id, active_camera_id, snapshot.config_version)
        _cached_gates = _LIVE_GATE_CACHE.get(bundle.session_id)
        if _cached_gates is None or _cached_gates[0] != _gate_key:
            _cached_gates = (_gate_key, CrossingGateRegistry.from_spatial_model(live_spatial_model, frame.shape[:2]))
            _LIVE_GATE_CACHE[bundle.session_id] = _cached_gates
            if len(_LIVE_GATE_CACHE) > 16:
                _LIVE_GATE_CACHE.pop(next(iter(_LIVE_GATE_CACHE)), None)
        with INFERENCE_LOCK:
            annotated, events = process_traffic_frame(
                frame, 0.35, TRAFFIC_LIGHT_CONFIDENCE_THRESHOLD, 640, 640,
                track_history=bundle.track_history, frame_index=index,
                source_id=bundle.session_id, timestamp_seconds=time.monotonic() - bundle.started_monotonic,
                stop_line_config=snapshot.stop_line, signal_roi=snapshot.signal_roi,
                signal_roi_confirmed=snapshot.signal_roi_confirmed,
                vehicle_detection_roi=snapshot.vehicle_detection_roi,
                detection_filter=bundle.detection_filter,
                vehicle_tracker=bundle.vehicle_tracker,
                vehicle_zone_filter=bundle.zone_filter,
                spatial_model=live_spatial_model,
                track_ledger=bundle.ledger,
                track_crop_buffer=bundle.crop_buffer,
                violation_engine=bundle.engine, signal_smoother=bundle.smoother,
                crossing_gates=_cached_gates[1],
                use_tracking=True, analysis_mode=False, run_ocr=False,
                frame_metadata=metadata,
            )
        bundle.frame_index = index + 1
        stop_line_cfg = snapshot.stop_line
        live_h = frame.shape[0]
        live_stop_coords = (
            [
                int(stop_line_cfg.stop_line_x1),
                int(stop_line_cfg.stop_line_y1 if stop_line_cfg.stop_line_y1 is not None else stop_line_cfg.y_for_height(live_h)),
                int(stop_line_cfg.stop_line_x2),
                int(stop_line_cfg.stop_line_y2 if stop_line_cfg.stop_line_y2 is not None else stop_line_cfg.y_for_height(live_h)),
            ]
            if stop_line_cfg.enabled
            else None
        )
        for event in events:
            best_v_crop = event.get("best_vehicle_crop")
            crop = (
                best_v_crop
                if isinstance(best_v_crop, np.ndarray) and best_v_crop.size
                else frame[max(0, int(event["y1"])):min(frame.shape[0], int(event["y2"])), max(0, int(event["x1"])):min(frame.shape[1], int(event["x2"]))]
            )
            if not crop.size:
                raise RuntimeError("Không tạo được crop xe cho vi phạm camera trực tiếp.")
            plate_crop = event.get("plate_crop")
            staged = VIOLATION_RECORD_SERVICE.stage_evidence_bundle(
                session_id=bundle.session_id,
                camera_id=active_camera_id,
                track_id=event.get("track_id"),
                journey_id=str(event["vehicle_journey_id"]) if event.get("vehicle_journey_id") is not None else None,
                frame_index=index,
                evidence_frame=annotated,
                vehicle_crop=crop,
                plate_crop=plate_crop if isinstance(plate_crop, np.ndarray) and plate_crop.size else None,
            )
            # Save clean unannotated original frame alongside annotated evidence frame (Task 14C live/upload parity).
            original_frame_rel: str | None = None
            try:
                ev_parent = (OUTPUT_DIR / Path(staged.evidence_rel)).parent
                tid_tok = event.get("track_id") if event.get("track_id") is not None else "unknown"
                orig_path = ev_parent / f"original_frame_{index:06d}_track_{tid_tok}.jpg"
                if cv2.imwrite(str(orig_path), frame):
                    original_frame_rel = str(orig_path.relative_to(OUTPUT_DIR)).replace("\\", "/")
            except Exception:
                original_frame_rel = None
            ocr_details = event.get("ocr_details") or {}
            best_crop_meta = event.get("best_crop_meta") or {}
            record_violation(
                {
                    "plate": event.get("plate") or "UNKNOWN", "vehicle_type": event.get("vehicle_type") or "car",
                    "camera_id": active_camera_id, "location": snapshot.zone.get("location") or "",
                    "violation_time": datetime.now(timezone.utc).isoformat(), "reason": "Vượt đèn đỏ",
                    "light_state": event.get("signal_state") or "red", "confidence": float(event.get("confidence") or 0.0),
                    "source_path": f"camera://{active_camera_id}", "result_path": None, "status": "pending",
                    "session_id": bundle.session_id, "frame_index": index, "track_id": event.get("track_id"),
                    "vehicle_journey_id": event.get("vehicle_journey_id"),
                    "source_timestamp_seconds": event.get("source_timestamp_seconds", event.get("timestamp")),
                    "crossing_timestamp_seconds": event.get("crossing_timestamp_seconds"),
                    "confirmation_timestamp_seconds": event.get("confirmation_timestamp_seconds"),
                    "crossing_frame_index": event.get("crossing_frame_index"),
                    "confirmation_frame_index": event.get("confirmation_frame_index", index),
                    "evidence_path": staged.evidence_rel,
                    "vehicle_crop_path": staged.vehicle_crop_rel,
                    "plate_crop_path": staged.plate_crop_rel,
                    "raw_metadata": {
                        "track_id": event.get("track_id"),
                        "vehicle_journey_id": event.get("vehicle_journey_id"),
                        "bbox": [event.get("x1"), event.get("y1"), event.get("x2"), event.get("y2")],
                        "stop_line_coords": live_stop_coords,
                        "post_line_violation_region": event.get("post_line_violation_region"),
                        "original_frame_path": original_frame_rel,
                        "plate_bbox": event.get("plate_bbox"),
                        "plate_confidence": event.get("plate_confidence"),
                        "signal_state": event.get("signal_state"),
                        "signal_state_at_crossing": event.get("crossing_signal_state", event.get("signal_state")),
                        "crossing_signal_state": event.get("crossing_signal_state", event.get("signal_state")),
                        "crossing_timestamp": event.get("crossing_timestamp_seconds"),
                        "crossing_timestamp_seconds": event.get("crossing_timestamp_seconds"),
                        "crossing_interpolated": bool(event.get("crossing_interpolated", False)),
                        "crossing_gap_frames": int(event.get("crossing_gap_frames", 1)),
                        "crossing_timestamp_basis": event.get("crossing_timestamp_basis"),
                        "confirmation_timestamp_seconds": event.get("confirmation_timestamp_seconds"),
                        "crossing_frame_index": event.get("crossing_frame_index"),
                        "confirmation_frame_index": event.get("confirmation_frame_index", index),
                        "ocr_confidence": ocr_details.get("ocr_confidence"),
                        "raw_ocr": ocr_details.get("raw_ocr", "UNKNOWN"),
                        "ocr_validation_status": ocr_details.get("validation_status"),
                        "ocr_reason": ocr_details.get("ocr_reason"),
                        "ocr_details": ocr_details,
                        "corridor_id": event.get("corridor_id"),
                        "stop_line_id": event.get("stop_line_id"),
                        "signal_cluster_id": event.get("signal_cluster_id"),
                        "geometry_source": "camera_zone_config",
                        "geometry_confirmed_by": None,
                        "geometry_confirmed_at": snapshot.zone.get("updated_at"),
                        "geometry_confirmation_state": "CAMERA_CONFIGURED",
                        "camera_config_version": snapshot.config_version,
                        "best_crop_frame_index": best_crop_meta.get("best_crop_frame_index"),
                        "best_crop_score": best_crop_meta.get("best_crop_score"),
                        "frame_index": index,
                    },
                },
                staged_bundle=staged,
            )
        return annotated

    return process


def _draw_geo_pill(canvas: np.ndarray, text: str, org: tuple[int, int], color: tuple[int, int, int], scale: float = 0.46) -> None:
    """Draw readable high-contrast dark pill behind geometry overlay labels."""
    x, y = max(4, int(org[0])), max(18, int(org[1]))
    pad_w = max(80, int(len(text) * 8.2 * (scale / 0.46)))
    x2 = min(canvas.shape[1] - 4, x + pad_w)
    y1 = max(2, y - 16)
    y2 = min(canvas.shape[0] - 2, y + 5)
    sub = canvas[y1:y2, x:x2]
    if sub.size > 0:
        dark = np.zeros_like(sub)
        cv2.addWeighted(dark, 0.62, sub, 0.38, 0, sub)
    draw_unicode_text(canvas, text, (x + 4, y - 2), scale, color, 1)


def draw_image_geometry_overlay(
    canvas: np.ndarray,
    geometry: dict[str, Any],
    *,
    show_debug_overlay: bool = False,
) -> np.ndarray:
    """Render minimal, clean traffic monitoring overlay by default (single Stop-line only),
    and full Road ROI / Approach Corridor / Signal arrows ONLY in Admin Debug mode.
    """
    if canvas is None or canvas.size == 0 or not isinstance(geometry, dict):
        return canvas

    # Default user/monitoring mode: ONLY draw a single crisp, thin Stop-line (no polygons or arrows).
    if not show_debug_overlay:
        sl = geometry.get("stop_line") or {}
        ep = sl.get("endpoints")
        if isinstance(ep, (list, tuple)) and len(ep) == 4:
            x1, y1, x2, y2 = [int(v) for v in ep]
            cv2.line(canvas, (x1, y1), (x2, y2), (0, 140, 255), 3, cv2.LINE_AA)
        return canvas

    overlay = canvas.copy()

    # Admin Debug mode: full diagnostic geometry layers
    road = geometry.get("road_roi") or {}
    r_poly = road.get("polygon") or []
    if len(r_poly) >= 3:
        pts = np.asarray(r_poly, dtype=np.int32)
        cv2.fillPoly(overlay, [pts], (90, 120, 40))
        cv2.addWeighted(overlay, 0.12, canvas, 0.88, 0, canvas)
        cv2.polylines(canvas, [pts], True, (180, 220, 40), 2, cv2.LINE_AA)
        app_id = geometry.get("approach_id") or "APPROACH-1"
        _draw_geo_pill(canvas, f"{app_id} Road ROI [{road.get('status', 'ESTIMATED')}]", (int(pts[0][0]) + 4, int(pts[0][1]) - 4), (180, 240, 80))

    drawn_lanes = geometry.get("lanes") or []
    for ln in drawn_lanes:
        l_poly = ln.get("polygon") or []
        if len(l_poly) < 3:
            continue
        pts = np.asarray(l_poly, dtype=np.int32)
        col = (220, 190, 40)
        tint = canvas.copy()
        cv2.fillPoly(tint, [pts], col)
        cv2.addWeighted(tint, 0.10, canvas, 0.90, 0, canvas)
        cv2.polylines(canvas, [pts], True, col, 2, cv2.LINE_AA)
        cx = int(np.mean(pts[:, 0]))
        cy = int(pts[0][1]) + 22
        _draw_geo_pill(canvas, f"{ln.get('label', ln.get('lane_id'))} [{ln.get('status', 'ESTIMATED')}]", (max(8, cx - 85), cy), col, 0.44)

    mr = geometry.get("monitoring_region") or {}
    mr_poly = mr.get("polygon") or []
    if len(mr_poly) >= 3:
        pts = np.asarray(mr_poly, dtype=np.int32)
        cv2.polylines(canvas, [pts], True, (255, 0, 220), 3, cv2.LINE_AA)
        up_b = (mr.get("boundaries") or {}).get("upstream_boundary")
        if isinstance(up_b, (list, tuple)) and len(up_b) == 2:
            cv2.line(canvas, (int(up_b[0][0]), int(up_b[0][1])), (int(up_b[1][0]), int(up_b[1][1])), (255, 255, 0), 2, cv2.LINE_AA)
        lane_st = geometry.get("lane_geometry_status", "UNKNOWN")
        _draw_geo_pill(canvas, f"Monitoring Region [4 boundaries · {mr.get('status', 'CANDIDATE')}] · Lanes: {lane_st}", (int(pts[0][0]) + 6, int(pts[0][1]) + 20), (255, 130, 250), 0.44)
    else:
        ec = geometry.get("enforcement_corridor") or {}
        ec_poly = ec.get("polygon") or []
        if len(ec_poly) >= 3:
            pts = np.asarray(ec_poly, dtype=np.int32)
            cv2.polylines(canvas, [pts], True, (255, 0, 220), 3, cv2.LINE_AA)
            lane_st = geometry.get("lane_geometry_status", "UNKNOWN")
            _draw_geo_pill(canvas, f"Approach Corridor [{ec.get('status', 'CANDIDATE')}] · Lanes: {lane_st}", (int(pts[0][0]) + 6, int(pts[0][1]) + 20), (255, 130, 250), 0.44)

    sl = geometry.get("stop_line") or {}
    ep = sl.get("endpoints")
    if isinstance(ep, (list, tuple)) and len(ep) == 4:
        x1, y1, x2, y2 = [int(v) for v in ep]
        cv2.line(canvas, (x1, y1), (x2, y2), (0, 140, 255), 4, cv2.LINE_AA)
        src_lbl = sl.get("source", "unknown")
        _draw_geo_pill(canvas, f"Stop-line [{sl.get('status', 'CANDIDATE')} · {src_lbl}]", (max(10, x1 + 4), max(22, min(y1, y2) - 8)), (0, 195, 255), 0.46)

    for assoc in geometry.get("signal_associations") or []:
        sb = assoc.get("signal_bbox")
        tp = assoc.get("target_point")
        if not sb or not tp or len(sb) != 4 or len(tp) != 2:
            continue
        sx = int(round(0.5 * (sb[0] + sb[2])))
        sy = int(round(sb[3]))
        tx, ty = int(tp[0]), int(tp[1])
        st = assoc.get("signal_state", "unknown")
        col = (0, 220, 0) if st == "green" else ((0, 0, 255) if st == "red" else (0, 215, 255))
        cv2.arrowedLine(canvas, (sx, sy), (tx, ty), col, 2, cv2.LINE_AA, tipLength=0.06)

    return canvas


def process_image(
    image_path: Path,
    output_path: Path,
    conf_a: float,
    conf_b: float,
    imgsz_a: int,
    imgsz_b: int,
    *,
    show_debug_overlay: bool = False,
) -> dict[str, Any]:
    image = cv2.imread(str(image_path))
    if image is None:
        raise ValueError("Không thể đọc ảnh đầu vào.")

    ocr_results: list[dict[str, Any]] = []
    metadata: dict[str, Any] = {}
    image_geometry: dict[str, Any] = {}
    spatial_stage_counts: dict[str, int] = {}
    with INFERENCE_LOCK:
        loaded_models = load_models()
        img_detection_filter: DetectionFilter | None = None
        try:
            ra = loaded_models.vehicle_detector.predict(source=image, imgsz=imgsz_a, conf=conf_a, verbose=False, device=loaded_models.device)[0]
            raw_veh_dets = [
                d for d in normalize_result_boxes(ra, model_type="vehicle_detector", class_aliases=VEHICLE_CLASS_ALIASES)
                if d.class_name in VEHICLE_CLASSES
            ]
            rb = loaded_models.signal_detector.predict(source=image, imgsz=imgsz_b, conf=conf_b, verbose=False, device=loaded_models.device)[0]
            sig_dets = normalize_signal_detections(rb)
            image_geometry = estimate_image_geometry(
                image,
                raw_veh_dets,
                sig_dets,
                stop_line_detector=loaded_models.stop_line_detector,
                imgsz=imgsz_a,
            )
            scene_type = image_geometry.get("scene_type") or "INTERSECTION_SCENE"
            road_poly = (image_geometry.get("road_roi") or {}).get("polygon") or []
            lanes = image_geometry.get("lanes") or []
            mon_poly = (image_geometry.get("monitoring_region") or {}).get("polygon") or []
            ec_poly = (image_geometry.get("enforcement_corridor") or {}).get("polygon") or []
            active_mon_poly = mon_poly if len(mon_poly) >= 3 else (ec_poly if len(ec_poly) >= 3 else road_poly)
            is_closeup = (scene_type == "CLOSEUP_VEHICLE_PHOTO") or (len(active_mon_poly) < 3)

            def _pt_in_poly(pt: tuple[float, float], poly: list[list[int]]) -> bool:
                if len(poly) < 3:
                    return False
                return cv2.pointPolygonTest(np.asarray(poly, dtype=np.int32), pt, False) >= 0

            if is_closeup:
                in_road = list(raw_veh_dets)
                in_lanes = []
                in_monitoring = list(raw_veh_dets)
                in_corridor = []
            else:
                in_road = [d for d in raw_veh_dets if _pt_in_poly((0.5 * (d.bbox[0] + d.bbox[2]), d.bbox[3]), road_poly)]
                in_lanes = [d for d in in_road if any(_pt_in_poly((0.5 * (d.bbox[0] + d.bbox[2]), d.bbox[3]), ln.get("polygon") or []) for ln in lanes)]
                in_monitoring = [d for d in raw_veh_dets if _pt_in_poly((0.5 * (d.bbox[0] + d.bbox[2]), d.bbox[3]), active_mon_poly)]
                in_corridor = [d for d in in_road if _pt_in_poly((0.5 * (d.bbox[0] + d.bbox[2]), d.bbox[3]), ec_poly)]
            vehicle_filtering_trace = []
            for idx_v, d in enumerate(raw_veh_dets):
                cp = (round(0.5 * (d.bbox[0] + d.bbox[2]), 1), round(float(d.bbox[3]), 1))
                if is_closeup:
                    v_in_road, v_in_mon, v_in_corr, matched_lane = True, True, False, None
                    decision = "kept_closeup_vehicle"
                    exclusion_reason = None
                else:
                    v_in_road = _pt_in_poly(cp, road_poly)
                    matched_lane = next((ln.get("lane_id") for ln in lanes if _pt_in_poly(cp, ln.get("polygon") or [])), None) if v_in_road else None
                    v_in_mon = _pt_in_poly(cp, active_mon_poly)
                    v_in_corr = _pt_in_poly(cp, ec_poly) if v_in_road else False
                    if v_in_mon:
                        decision = "kept_monitoring_region"
                        exclusion_reason = None
                    elif v_in_road:
                        decision = "filtered_upstream_far"
                        exclusion_reason = "outside_monitoring_region_upstream"
                    else:
                        decision = "filtered_outside_road_roi"
                        exclusion_reason = "outside_approach_road_roi"
                vehicle_filtering_trace.append({
                    "vehicle_index": idx_v,
                    "class_name": d.class_name,
                    "confidence": round(float(d.confidence), 3),
                    "bbox": [round(float(v), 1) for v in d.bbox],
                    "contact_point": list(cp),
                    "approach_member": v_in_road,
                    "in_road_roi": v_in_road,
                    "in_monitoring_region": v_in_mon,
                    "tracking_eligible": v_in_mon,
                    "display_eligible": v_in_mon,
                    "event_eligible": v_in_mon and not is_closeup,
                    "lane_id": matched_lane,
                    "in_enforcement_corridor": v_in_corr,
                    "decision": decision,
                    "exclusion_reason": exclusion_reason,
                })
            spatial_stage_counts = {
                "yolo_a_raw": len(raw_veh_dets),
                "in_road_roi": len(in_road),
                "in_monitoring_region": len(in_monitoring),
                "in_monitored_lanes": len(in_lanes),
                "in_enforcement_corridor": len(in_corridor),
                "display_output": len(in_monitoring),
                "filtered_out_outside_road": len(raw_veh_dets) - len(in_road),
                "filtered_out_upstream_far": sum(1 for item in vehicle_filtering_trace if item["decision"] == "filtered_upstream_far"),
            }
            image_geometry["spatial_stage_counts"] = spatial_stage_counts
            image_geometry["vehicle_filtering_trace"] = vehicle_filtering_trace
            if not is_closeup and len(active_mon_poly) >= 3:
                flat_mon = tuple(int(coord) for pt in active_mon_poly for coord in pt)
                img_detection_filter = DetectionFilter(
                    lane_roi=flat_mon,
                    corridor_rois=(flat_mon,),
                    enable_perspective_filter=False,
                )
        except Exception as exc:
            image_geometry = {"geometry_status": "UNKNOWN", "is_violation_ready": False, "error": str(exc)}

        output, _ = process_traffic_frame(
            image,
            conf_a,
            conf_b,
            imgsz_a,
            imgsz_b,
            source_id=image_path.name,
            ocr_results=ocr_results,
            use_tracking=False,
            run_ocr=bool(is_closeup),
            frame_metadata=metadata,
            detection_filter=img_detection_filter,
            show_debug_overlay=show_debug_overlay,
        )
        if image_geometry.get("road_roi"):
            draw_image_geometry_overlay(output, image_geometry, show_debug_overlay=show_debug_overlay)
    # Task 32 §II: Direction-aware static image assessment (NEVER VIOLATION_CONFIRMED without temporal crossing!)
    sl_ep = (image_geometry.get("stop_line") or {}).get("endpoints")
    mr_obj = image_geometry.get("monitoring_region") or {}
    sig_assocs = image_geometry.get("signal_associations") or []
    sig_states_detected = {str(s.get("signal_state") or "unknown").lower() for s in sig_assocs}
    sig_state_img = str(metadata.get("signal_state") or "unknown").lower()
    if sig_state_img in {"red", "green", "yellow"}:
        sig_states_detected.add(sig_state_img)
    inferred_img_dir = "up" if (sl_ep and 0.5 * (float(sl_ep[1]) + float(sl_ep[3])) > image.shape[0] * 0.65) else "down"
    suspect_vehicles: list[dict[str, Any]] = []
    image_assessment_note = ""

    if not sl_ep or not mr_obj.get("polygon"):
        image_assessment_status = "NEEDS_GEOMETRY_REVIEW"
        image_assessment_note = "Thiếu vạch dừng hoặc vùng giám sát giao lộ hợp lệ."
    else:
        sl_y_val = 0.5 * (float(sl_ep[1]) + float(sl_ep[3]))
        kept_trace = [t for t in (image_geometry.get("vehicle_filtering_trace") or []) if t.get("in_monitoring_region")]
        for t in kept_trace:
            cp_y = float((t.get("contact_point") or [0.0, 0.0])[1])
            past_line = (cp_y < sl_y_val - 8.0) if inferred_img_dir == "up" else (cp_y > sl_y_val + 8.0)
            if past_line:
                suspect_vehicles.append(t)
        has_red = "red" in sig_states_detected
        has_green = "green" in sig_states_detected
        if not sig_states_detected - {"unknown"}:
            image_assessment_status = "UNDETERMINED"
            image_assessment_note = "Chưa nhận diện được trạng thái đèn tín hiệu rõ ràng."
        elif not suspect_vehicles:
            image_assessment_status = "NO_VIOLATION_EVIDENCE"
            image_assessment_note = "Các phương tiện trong vùng giám sát đều đang ở trước vạch dừng."
        elif has_red and not has_green:
            image_assessment_status = "POSSIBLE_RED_LIGHT_VIOLATION"
            image_assessment_note = "Phát hiện phương tiện nằm sau vạch dừng khi đèn ĐỎ (nghi vấn từ ảnh đơn lẻ, không phải VIOLATION_CONFIRMED)."
        elif has_red and has_green:
            image_assessment_status = "NEEDS_GEOMETRY_REVIEW"
            image_assessment_note = "Phương tiện nằm sau vạch dừng khi đồng thời có đèn ĐỎ và đèn XANH; cần xác minh liên kết làn/hướng (signal-to-movement) trước khi kết luận."
        else:
            image_assessment_status = "NO_VIOLATION_EVIDENCE"
            image_assessment_note = "Trạng thái đèn không phải ĐỎ."

        if image_assessment_status == "POSSIBLE_RED_LIGHT_VIOLATION":
            for sv in suspect_vehicles:
                bb = sv.get("bbox")
                if bb and len(bb) == 4:
                    sx1, sy1, sx2, sy2 = [int(round(v)) for v in bb]
                    cv2.rectangle(output, (max(0, sx1 - 4), max(0, sy1 - 4)), (min(image.shape[1] - 1, sx2 + 4), min(image.shape[0] - 1, sy2 + 4)), (0, 100, 255), 3)
                    draw_unicode_text(output, "NGHI VẤN VƯỢT ĐÈN ĐỎ", (max(6, sx1 - 4), max(22, sy1 - 28)), 0.52, (0, 120, 255), 2)

    write_evidence_image(output_path, output)
    clean_results = [_public_recognition_row(row) for row in ocr_results]
    return {
        "width": image.shape[1],
        "height": image.shape[0],
        "fps": "N/A",
        "image_assessment_status": image_assessment_status,
        "image_assessment_note": image_assessment_note,
        "inferred_direction": inferred_img_dir,
        "suspect_vehicle_count": len(suspect_vehicles),
        "ocr_gating_status": "CLOSEUP_PLATE_LOOKUP" if is_closeup else "GATED_OFF_REQUIRES_VIOLATION_CONFIRMED",
        "ocr_results": clean_results,
        "recognition_results": clean_results,
        "geometry": image_geometry,
        "spatial_stage_counts": spatial_stage_counts,
        "frame_metadata": metadata,
        "violation_events": [],
        "temporal_evidence": False,
        "models": model_runtime_info(),
    }


def format_source_timestamp(seconds: float) -> str:
    total_milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(total_milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, milliseconds = divmod(remainder, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{milliseconds:03d}"


def inspect_video_file(video_path: Path) -> dict[str, Any]:
    cap = cv2.VideoCapture(str(video_path))
    try:
        if not cap.isOpened():
            return {"readable": False, "frames": 0, "width": 0, "height": 0, "fps": 0.0}
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        readable, first_frame = cap.read()
        return {
            "readable": bool(readable and first_frame is not None and first_frame.size),
            "frames": frames,
            "width": width,
            "height": height,
            "fps": round(fps, 3),
        }
    finally:
        cap.release()


def validate_media_file(file_path: Path, declared_mime: str | None = None) -> dict[str, Any]:
    """Validate extension, declared MIME and actual OpenCV decoding before queueing."""

    suffix = file_path.suffix.lower()
    if suffix not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
        raise ValueError("Định dạng tệp không được hỗ trợ.")

    declared = (declared_mime or "").lower().strip()
    if declared and declared not in {"application/octet-stream", "binary/octet-stream"}:
        expected_prefix = "image/" if suffix in IMAGE_EXTENSIONS else "video/"
        if not declared.startswith(expected_prefix):
            raise ValueError("MIME không phù hợp với phần mở rộng tệp.")

    if suffix in IMAGE_EXTENSIONS:
        image = cv2.imread(str(file_path), cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            raise ValueError("Tệp ảnh không thể giải mã bằng OpenCV.")
        height, width = image.shape[:2]
        if width * height > MAX_MEDIA_PIXELS:
            raise ValueError("Ảnh vượt quá giới hạn độ phân giải cho CPU.")
        return {"kind": "image", "width": width, "height": height, "frames": 1, "fps": 0.0}

    info = inspect_video_file(file_path)
    if not info["readable"] or info["frames"] <= 0:
        raise ValueError("Tệp video không thể giải mã bằng OpenCV.")
    if info["width"] * info["height"] > MAX_MEDIA_PIXELS:
        raise ValueError("Video vượt quá giới hạn độ phân giải cho CPU.")
    source_fps = float(info.get("fps") or 0.0)
    fps = source_fps if 0.0 < source_fps < float("inf") else 25.0
    duration = float(info["frames"]) / fps
    if duration > MAX_VIDEO_SECONDS:
        raise ValueError(f"Video vượt quá thời lượng tối đa {MAX_VIDEO_SECONDS} giây.")
    return {"kind": "video", **info, "duration_seconds": round(duration, 3)}


STALE_JOB_TIMEOUT_SECONDS = int(os.environ.get("TRAFFIC_AI_STALE_JOB_SECONDS", "600"))


def _prune_stale_active_jobs_locked(now: float | None = None) -> int:
    """Release stale queued/processing jobs whose worker stopped updating past timeout."""
    ts_now = time.monotonic() if now is None else now
    released = 0
    for jid, job in list(JOB_STATUS.items()):
        if job.get("status") not in {"queued", "processing"}:
            continue
        last_touch = job.get("_updated_monotonic")
        if last_touch is not None and (ts_now - float(last_touch)) > STALE_JOB_TIMEOUT_SECONDS:
            updated = dict(job)
            updated.update({
                "status": "error",
                "progress": 100,
                "message": "Tác vụ CPU quá thời gian chờ hoặc bị gián đoạn; đã tự động giải phóng tài nguyên.",
                "_updated_monotonic": ts_now,
            })
            JOB_STATUS[jid] = updated
            released += 1
    return released


def active_job_count() -> int:
    with JOB_STATUS_LOCK:
        _prune_stale_active_jobs_locked()
        return sum(1 for job in JOB_STATUS.values() if job.get("status") in {"queued", "processing"})


def _merge_video_recognition_row(
    aggregate: dict[int, dict[str, Any]],
    row: dict[str, Any],
    frame_index: int,
    source_timestamp_seconds: float,
    debug_dir: Path,
) -> None:
    track_id = row.get("track_id")
    if track_id is None:
        return
    track_id = int(track_id)
    crop_frame_index = row.get('ocr_source_frame_index')
    if crop_frame_index is None:
        crop_frame_index = frame_index
    crop_timestamp = row.get('ocr_source_timestamp_seconds')
    if crop_timestamp is None:
        crop_timestamp = source_timestamp_seconds
    current = aggregate.get(track_id)
    if current is None:
        current = {
            key: value
            for key, value in _public_recognition_row(row).items()
            if key not in {"frame_index", "source_timestamp_seconds"}
        }
        current.update(
            {
                "track_id": track_id,
                "frame_count": 0,
                "raw_ocr_samples": [],
                "best_frame_index": crop_frame_index,
                "best_source_timestamp_seconds": crop_timestamp,
            }
        )
        aggregate[track_id] = current
        crop = row.get("_plate_crop")
        if isinstance(crop, np.ndarray) and crop.size:
            debug_dir.mkdir(parents=True, exist_ok=True)
            crop_path = debug_dir / f"track_{track_id}_frame_{crop_frame_index}_plate.jpg"
            write_evidence_image(crop_path, crop)
            current["best_plate_crop_path"] = str(crop_path.relative_to(OUTPUT_DIR))
    current["frame_count"] = int(current.get("frame_count", 0)) + 1
    raw = str(row.get("raw_ocr") or "UNKNOWN")
    if raw not in {"UNKNOWN", "OCR_UNAVAILABLE"} and raw not in current["raw_ocr_samples"]:
        current["raw_ocr_samples"].append(raw)
        current["raw_ocr_samples"] = current["raw_ocr_samples"][-8:]

    old_score = (
        current.get("recognition_status") == "recognized_unverified",
        current.get("agreement_count", 0),
        current.get("ocr_confidence") or 0.0,
        current.get("plate_detection_confidence") or 0.0,
    )
    new_score = (
        row.get("recognition_status") == "recognized_unverified",
        row.get("agreement_count", 0),
        row.get("ocr_confidence") or 0.0,
        row.get("plate_detection_confidence") or 0.0,
    )
    if new_score <= old_score:
        return
    for key, value in _public_recognition_row(row).items():
        if key not in {"track_id", "frame_index", "source_timestamp_seconds"}:
            current[key] = value
    current["best_frame_index"] = crop_frame_index
    current["best_source_timestamp_seconds"] = crop_timestamp
    crop = row.get("_plate_crop")
    if isinstance(crop, np.ndarray) and crop.size:
        debug_dir.mkdir(parents=True, exist_ok=True)
        crop_path = debug_dir / f"track_{track_id}_frame_{crop_frame_index}_plate.jpg"
        write_evidence_image(crop_path, crop)
        current["best_plate_crop_path"] = str(crop_path.relative_to(OUTPUT_DIR))


def transcode_video_for_web(video_path: Path) -> dict[str, Any]:
    """Prefer H.264/yuv420p when FFmpeg is available and retain a verified fallback."""
    before = inspect_video_file(video_path)
    if not before["readable"] or before["frames"] <= 0:
        raise RuntimeError("Video đầu ra không giải mã được hoặc không có frame; chưa thể cung cấp kết quả.")

    cap = cv2.VideoCapture(str(video_path))
    codec_number = int(cap.get(cv2.CAP_PROP_FOURCC))
    codec = ''.join(chr((codec_number >> (8 * index)) & 255) for index in range(4)).lower()
    cap.release()
    if codec in {"h264", "avc1"}:
        return {**before, "path": str(video_path), "codec": codec, "transcoded": False, "web_ready": True}

    converted_path = video_path.with_name(f"{video_path.stem}_h264{video_path.suffix}")
    try:
        completed = subprocess.run(
            [
                FFMPEG_BIN,
                "-y",
                "-i",
                str(video_path),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-an",
                str(converted_path),
            ],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=300,
            check=False,
        ) if FFMPEG_BIN else None
        if completed is not None and completed.returncode == 0 and converted_path.exists() and converted_path.stat().st_size > 0:
            converted = inspect_video_file(converted_path)
            if converted["readable"] and converted["frames"] == before['frames'] and (converted['width'], converted['height']) == (before['width'], before['height']):
                last_replace_err: OSError | None = None
                for attempt in range(5):
                    try:
                        os.replace(converted_path, video_path)
                        last_replace_err = None
                        break
                    except PermissionError as exc:
                        last_replace_err = exc
                        time.sleep(0.15 * (attempt + 1))
                if last_replace_err is not None:
                    raise last_replace_err
                return {**converted, "path": str(video_path), "codec": "h264", "transcoded": True, "web_ready": True}
        if completed is not None:
            LOGGER.warning("FFmpeg conversion failed: %s", completed.stderr[-2000:])
    except (OSError, subprocess.SubprocessError) as exc:
        LOGGER.warning("FFmpeg conversion unavailable: %s", exc)
    finally:
        safe_delete_file(converted_path)

    # VP8/WebM is a browser-native alternative using the installed OpenCV;
    # do not make inference fail merely because an H.264 encoder is absent.
    webm_path = video_path.with_suffix('.webm')
    cap = cv2.VideoCapture(str(video_path))
    writer = cv2.VideoWriter(str(webm_path), cv2.VideoWriter_fourcc(*'VP80'), before['fps'], (before['width'], before['height']))
    frames = 0
    try:
        if writer.isOpened():
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                writer.write(frame)
                frames += 1
    finally:
        writer.release()
        cap.release()
    converted = inspect_video_file(webm_path)
    if frames == before['frames'] and converted['readable'] and converted['frames'] == before['frames']:
        return {**converted, "path": str(webm_path), "codec": "vp8", "transcoded": True, "web_ready": True, "container": "webm"}
    safe_delete_file(webm_path)

    return {
        **before,
        "path": str(video_path),
        "codec": "mp4v_or_native",
        "transcoded": False,
        "web_ready": False,
        "warning": "Không chuyển được H.264; video native vẫn có thể tải xuống nhưng cần kiểm tra codec trình duyệt.",
    }


def process_video(
    video_path: Path,
    output_path: Path,
    conf_a: float,
    conf_b: float,
    imgsz_a: int,
    imgsz_b: int,
    progress_callback: Any | None = None,
    *,
    session_id: str | None = None,
    persist_events: bool = False,
    camera_id: str = "CAM-01",
    source_mode: str = "camera",
    media_context_override: MediaAnalysisContext | None = None,
    show_debug_overlay: bool = False,
) -> dict[str, Any]:
    if source_mode not in {"camera", "upload"}:
        raise ValueError("source_mode phải là camera hoặc upload.")
    zone = get_camera_zone(camera_id) if source_mode == "camera" else None
    with INFERENCE_LOCK:
        loaded_models = load_models()
        vehicle_detector = loaded_models.vehicle_detector
        signal_detector = loaded_models.signal_detector
        stop_line_detector = loaded_models.stop_line_detector
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Không thể mở tệp video đầu vào.")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) if cap.get(cv2.CAP_PROP_FRAME_COUNT) > 0 else 0
    if width <= 0 or height <= 0:
        cap.release()
        raise RuntimeError("Kích thước video không hợp lệ.")

    media_context = None
    stop_line_overlay = None
    corridor_rois: tuple[tuple[int, ...], ...] = ()
    tracking_direction: str | None = None
    road_y_min_ratio: float | None = None
    signal_roi_confirmed = False
    geometry_source = "camera_zone_config"
    geometry_confirmed_by: str | None = None
    geometry_confirmed_at: str | None = None
    geometry_confirmation_state = "CAMERA_CONFIGURED"
    geometry_decision_payload: dict[str, Any] | None = None
    spatial_model_payload: dict[str, Any] | None = None
    active_spatial_model: UnifiedSpatialModel | None = None
    enable_perspective_filter = True
    try:
        if source_mode == "camera":
            stop_line, signal_roi = scale_camera_zone(zone, width, height)
            lane_roi = scale_camera_roi(zone.get("lane_roi"), zone, width, height)
            vehicle_detection_roi = scale_camera_roi(zone.get("vehicle_detection_roi"), zone, width, height)
            allowed_direction = zone.get("allowed_direction")
            corridor_rois = (lane_roi,) if lane_roi is not None else ()
            tracking_direction = allowed_direction
            camera_geometry_confirmed = bool(
                stop_line.enabled
                and signal_roi is not None
                and zone
                and zone.get("signal_roi")
                and lane_roi is not None
                and allowed_direction in {"up", "down", "left", "right"}
            )
            signal_roi_confirmed = bool(camera_geometry_confirmed and signal_roi is not None)
            if not signal_roi_confirmed:
                signal_roi = None
            camera_spatial_model = build_spatial_model_from_camera_zone(
                camera_id,
                zone,
                width,
                height,
                scaled_stop_line=stop_line,
                scaled_signal_roi=signal_roi,
                scaled_lane_roi=lane_roi,
                scaled_detection_roi=vehicle_detection_roi,
            )
            active_spatial_model = camera_spatial_model
            spatial_model_payload = camera_spatial_model.as_dict()
            geometry_decision_payload = {
                "decision_state": "ADMIN_CONFIRMED" if camera_geometry_confirmed else "NEEDS_CONFIRMATION",
                "geometry_confirmed": camera_geometry_confirmed,
                "confirmation_source": "camera_zone_config" if camera_geometry_confirmed else "unconfirmed",
                "is_violation_ready": camera_geometry_confirmed and camera_spatial_model.has_enforcement_ready_corridor,
                "signal_roi_confirmed": signal_roi_confirmed,
                "detection_roi_enforced": bool(vehicle_detection_roi is not None),
                "lane_roi_enforced": bool(lane_roi is not None),
                "stop_line_ready": bool(stop_line.enabled),
                "direction_ready": bool(allowed_direction in {"up", "down", "left", "right"}),
                "component_statuses": {
                    "vehicle_detection_roi": "confirmed" if vehicle_detection_roi is not None else "unknown",
                    "signal_roi": "confirmed" if signal_roi_confirmed else "unknown",
                    "lane_roi": "confirmed" if lane_roi is not None else "unknown",
                    "allowed_direction": "confirmed" if allowed_direction in {"up", "down", "left", "right"} else "unknown",
                    "stop_line": "confirmed" if stop_line.enabled else "unknown",
                },
                "blocking_reasons": [] if camera_geometry_confirmed else ["camera_zone_not_fully_confirmed"],
            }
        else:
            media_context = media_context_override or estimate_upload_context(
                video_path,
                vehicle_detector,
                conf=conf_a,
                imgsz=imgsz_a,
                signal_detector=signal_detector,
                stop_line_detector=stop_line_detector,
            )
            gate = evaluate_geometry_decision(media_context)
            upload_spatial_model = build_spatial_model_from_upload_context(media_context)
            active_spatial_model = upload_spatial_model
            spatial_model_payload = upload_spatial_model.as_dict()
            geometry_decision_payload = gate.as_dict()
            violation_ready = bool(gate.is_violation_ready and upload_spatial_model.has_enforcement_ready_corridor)
            geometry_confirmed = gate.geometry_confirmed
            line = media_context.stop_line if violation_ready else None
            stop_line = StopLineConfig(
                stop_line_ratio=((line[1] + line[3]) / 2) / height if line else DEFAULT_STOP_LINE_RATIO,
                stop_line_x1=line[0] if line else 0,
                stop_line_x2=line[2] if line else 0,
                stop_line_y1=line[1] if line else None,
                stop_line_y2=line[3] if line else None,
                direction=media_context.allowed_direction or "down",
                enabled=violation_ready,
            )
            # Never draw unconfirmed stop-line candidates onto standard result videos.
            stop_line_overlay = None
            persist_events = bool(persist_events and violation_ready)
            # Task 12C: Consume signal_roi_confirmed strictly from the single-source GeometryDecision gate.
            signal_roi_confirmed = gate.signal_roi_confirmed
            signal_roi = media_context.signal_roi if signal_roi_confirmed else None
            geometry_source = media_context.geometry_source or "auto_geometry"
            geometry_confirmed_by = media_context.confirmed_by
            geometry_confirmed_at = media_context.confirmed_at
            geometry_confirmation_state = gate.decision_state
            # Task 12C: Never enforce unconfirmed vehicle_detection_roi, lane_roi, corridors,
            # road_y_min_ratio, or perspective drop rules as hard exclusion filters on unconfirmed
            # uploads (prevents dropping valid vehicles in Public Analysis while keeping ViolationEngine disabled).
            if geometry_confirmed and gate.detection_roi_enforced and gate.lane_roi_enforced:
                vehicle_detection_roi = media_context.vehicle_detection_roi
                lane_roi = media_context.lane_roi
                allowed_direction = media_context.allowed_direction
                road_y_min_ratio = media_context.road_y_min_ratio
                enable_perspective_filter = True
                if media_context.target_corridors:
                    corridor_rois = tuple(
                        tuple(int(v) for v in corridor["polygon_px"])
                        for corridor in media_context.target_corridors
                        if corridor.get("polygon_px")
                    )
                    tracking_direction = allowed_direction or str(media_context.target_corridors[0].get("direction") or "") or None
                elif lane_roi is not None:
                    corridor_rois = (lane_roi,)
                    tracking_direction = allowed_direction
            else:
                vehicle_detection_roi = None
                lane_roi = None
                allowed_direction = None
                corridor_rois = ()
                tracking_direction = None
                road_y_min_ratio = None
                enable_perspective_filter = False
        detection_filter = DetectionFilter(
            lane_roi=lane_roi,
            corridor_rois=corridor_rois,
            detection_roi=vehicle_detection_roi,
            road_y_min_ratio=road_y_min_ratio,
            enable_perspective_filter=enable_perspective_filter,
        )
        vehicle_tracker = PreTrackByteTracker(frame_rate=fps)
        vehicle_zone_filter = VehicleZoneFilter(
            lane_roi,
            allowed_direction,
            corridor_rois=corridor_rois,
            tracking_direction=tracking_direction,
        )
    except Exception:
        cap.release()
        raise

    writer = None
    for fourcc_name in ("avc1", "mp4v", "MJPG"):
        fourcc = cv2.VideoWriter_fourcc(*fourcc_name)
        writer = cv2.VideoWriter(str(output_path), fourcc, fps, (width, height))
        if writer.isOpened():
            break
        writer.release()
        writer = None

    if writer is None:
        cap.release()
        raise RuntimeError("Không tạo được video đầu ra. Kiểm tra codec và môi trường VideoWriter.")

    processed_frames = 0
    start_time = time.perf_counter()
    track_history: dict[int, dict[str, Any]] = {}
    session_id = session_id or uuid.uuid4().hex
    violation_engine = ViolationEngine(stop_line)
    signal_smoother = SignalStateSmoother(window_size=5, minimum_votes=2, max_hold_frames=4)
    crossing_gates = CrossingGateRegistry.from_spatial_model(active_spatial_model, (height, width))
    gate_suppressed_total: list[dict[str, Any]] = []
    excluded_events_total: list[dict[str, Any]] = []
    signal_interval_tracker = SignalIntervalTracker()
    track_recognition: dict[int, dict[str, Any]] = {}
    unassigned_plate_results: list[dict[str, Any]] = []
    ocr_cache: dict[Any, dict[str, Any]] = {}
    timings: dict[str, float] = {}
    track_ledger = VehicleTrackLedger(fps=fps)
    track_crop_buffer = TrackCropBuffer()
    stop_line_coords = (
        [
            int(stop_line.stop_line_x1),
            int(stop_line.stop_line_y1 if stop_line.stop_line_y1 is not None else stop_line.y_for_height(height)),
            int(stop_line.stop_line_x2),
            int(stop_line.stop_line_y2 if stop_line.stop_line_y2 is not None else stop_line.y_for_height(height)),
        ]
        if stop_line.enabled
        else None
    )
    max_active_tracks = 0
    lane_filter_totals: dict[str, int] = {}
    detection_filter_totals: dict[str, int] = {}
    raw_vehicle_detections_total = 0
    detection_counts = {'vehicle': 0, 'signal': 0, 'plate': 0}
    signal_counts: dict[str, int] = {}
    public_events: list[dict[str, Any]] = []
    event_records = 0
    latest_metadata: dict[str, Any] = {}
    debug_recognition_dir = OUTPUT_DIR / "recognition_debug" / session_id
    evidence_dir = OUTPUT_DIR / "evidence" / session_id
    if persist_events:
        evidence_dir.mkdir(parents=True, exist_ok=True)

    try:
        with INFERENCE_LOCK:
            reset_tracking_state(vehicle_detector)
            vehicle_tracker.reset()
            while True:
                decode_started = time.perf_counter()
                ret, frame = cap.read()
                timings['decode_seconds'] = timings.get('decode_seconds', 0.0) + time.perf_counter() - decode_started
                if not ret:
                    break

                source_timestamp_seconds = processed_frames / fps if fps > 0 else 0.0
                frame_ocr_results: list[dict[str, Any]] = []
                # Phase 4B: Never run continuous full-frame YOLO-C + Tesseract OCR on non-violating vehicles.
                # Plate detection and Tesseract OCR run ONLY when ViolationEngine confirms a violating track.
                latest_metadata = {}
                processed, events = process_traffic_frame(
                    frame,
                    conf_a,
                    conf_b,
                    imgsz_a,
                    imgsz_b,
                    track_history=track_history,
                    frame_index=processed_frames,
                    source_id=session_id,
                    timestamp_seconds=source_timestamp_seconds,
                    stop_line_config=stop_line,
                    stop_line_overlay=stop_line_overlay,
                    show_debug_overlay=show_debug_overlay,
                    signal_roi=signal_roi,
                    signal_roi_confirmed=signal_roi_confirmed,
                    vehicle_detection_roi=vehicle_detection_roi,
                    detection_filter=detection_filter,
                    vehicle_tracker=vehicle_tracker,
                    vehicle_zone_filter=vehicle_zone_filter,
                    spatial_model=active_spatial_model,
                    track_ledger=track_ledger,
                    track_crop_buffer=track_crop_buffer,
                    violation_engine=violation_engine,
                    signal_smoother=signal_smoother,
                    crossing_gates=crossing_gates,
                    ocr_results=frame_ocr_results,
                    use_tracking=True,
                    analysis_mode=not persist_events,
                    run_ocr=False,
                    ocr_cache=ocr_cache,
                    frame_metadata=latest_metadata,
                    timings=timings,
                )
                signal = latest_metadata.get('signal_state', 'unknown')
                _rt_meta = latest_metadata.get('spatial_runtime') or {}
                gate_suppressed_total.extend(_rt_meta.get('gate_suppressed_events') or [])
                excluded_events_total.extend(_rt_meta.get('excluded_events') or [])
                signal_interval_tracker.update(signal, source_timestamp_seconds)
                signal_counts[signal] = signal_counts.get(signal, 0) + 1
                raw_vehicle_detections_total += int(latest_metadata.get('raw_vehicle_detections_before_roi', 0))
                for role in detection_counts:
                    detection_counts[role] += latest_metadata.get(role + '_detections', 0)
                tracking_stats = latest_metadata.get("tracking_stats") or {}
                max_active_tracks = max(max_active_tracks, int(tracking_stats.get("active_track_ids", 0)))
                for status, count in latest_metadata.get("lane_filter_counts", {}).items():
                    lane_filter_totals[status] = lane_filter_totals.get(status, 0) + int(count)
                for reason, count in latest_metadata.get("detection_filter_counts", {}).items():
                    detection_filter_totals[reason] = detection_filter_totals.get(reason, 0) + int(count)
                if frame_ocr_results:
                    for item in frame_ocr_results:
                        item["frame_index"] = processed_frames
                        item["source_timestamp_seconds"] = source_timestamp_seconds
                        if item.get("track_id") is not None:
                            _merge_video_recognition_row(
                                track_recognition,
                                item,
                                processed_frames,
                                source_timestamp_seconds,
                                debug_recognition_dir,
                            )
                        elif item.get("detection_status") == "plate_detected_unassigned":
                            clean = _public_recognition_row(item)
                            key = tuple(round(float(value), -1) for value in (item.get("plate_bbox") or []))
                            if not any(tuple(round(float(value), -1) for value in (existing.get("plate_bbox") or [])) == key for existing in unassigned_plate_results):
                                unassigned_plate_results.append(clean)
                    unassigned_plate_results = unassigned_plate_results[-20:]
                for event in events:
                    public_ev = {key: value for key, value in event.items() if key not in {'plate_crop', 'best_vehicle_crop'}}
                    public_ev.setdefault("event_type", "RED_LIGHT_VIOLATION")
                    public_ev.setdefault("reason", "Vượt đèn đỏ")
                    public_ev.setdefault("violation_video_path", output_path.name)
                    ocr_d_ev = event.get("ocr_details") or {}
                    public_ev.setdefault("ocr_confidence", ocr_d_ev.get("ocr_confidence"))
                    public_ev.setdefault("ocr_validation_status", ocr_d_ev.get("validation_status"))
                    public_ev.setdefault("raw_ocr", ocr_d_ev.get("raw_ocr", "UNKNOWN"))
                    public_events.append(public_ev)
                    track_id = int(event.get("track_id") or 0)
                    best_v_crop = event.get("best_vehicle_crop")
                    vehicle_crop = (
                        best_v_crop
                        if isinstance(best_v_crop, np.ndarray) and best_v_crop.size
                        else frame[
                            max(0, int(event["y1"])):min(frame.shape[0], int(event["y2"])),
                            max(0, int(event["x1"])):min(frame.shape[1], int(event["x2"])),
                        ]
                    )
                    if not vehicle_crop.size:
                        if persist_events:
                            raise RuntimeError('Không có crop phương tiện cho sự kiện; chưa lưu hồ sơ.')
                        continue
                    plate_crop = event.get("plate_crop")
                    evidence_dir.mkdir(parents=True, exist_ok=True)
                    staged = VIOLATION_RECORD_SERVICE.stage_evidence_bundle(
                        session_id=session_id,
                        camera_id=camera_id,
                        track_id=track_id,
                        journey_id=str(event["vehicle_journey_id"]) if event.get("vehicle_journey_id") is not None else None,
                        frame_index=processed_frames,
                        evidence_frame=processed,
                        vehicle_crop=vehicle_crop,
                        plate_crop=plate_crop if isinstance(plate_crop, np.ndarray) and plate_crop.size else None,
                    )
                    # Save clean unannotated original frame alongside annotated evidence frame (Section VII).
                    original_frame_rel: str | None = None
                    try:
                        orig_path = evidence_dir / f"original_frame_{processed_frames:06d}_track_{track_id}.jpg"
                        if cv2.imwrite(str(orig_path), frame):
                            original_frame_rel = str(orig_path.relative_to(OUTPUT_DIR)).replace("\\", "/")
                    except Exception:
                        original_frame_rel = None
                    ocr_details = event.get("ocr_details") or {}
                    best_crop_meta = event.get("best_crop_meta") or {}
                    matched_corridor_id = event.get("corridor_id")
                    if matched_corridor_id is None and media_context is not None and media_context.target_corridors:
                        anchor_pt = (
                            float((int(event["x1"]) + int(event["x2"])) / 2.0),
                            float(int(event["y2"])),
                        )
                        for corr in media_context.target_corridors:
                            poly = corr.get("polygon_px")
                            cid = corr.get("corridor_id")
                            if poly and cid and len(poly) >= 6:
                                pts = np.asarray(list(zip(poly[::2], poly[1::2])), dtype=np.float32)
                                if cv2.pointPolygonTest(pts, anchor_pt, False) >= 0:
                                    matched_corridor_id = str(cid)
                                    break
                    public_ev.update({
                        "evidence_path": staged.evidence_rel,
                        "original_frame_path": original_frame_rel,
                        "vehicle_crop_path": staged.vehicle_crop_rel,
                        "plate_crop_path": staged.plate_crop_rel,
                        "violation_video_path": output_path.name,
                        "corridor_id": matched_corridor_id,
                    })
                    if not persist_events:
                        public_ev.setdefault("violation_id", f"PUB-{session_id[:6].upper()}-{len(public_events)}")
                        continue
                    saved = record_violation(
                        {
                            "plate": event.get("plate") or "UNKNOWN",
                            "vehicle_type": event.get("vehicle_type") or "car",
                            "camera_id": camera_id,
                            "location": (zone or {}).get("location") or "",
                            "violation_time": datetime.now(timezone.utc).isoformat(),
                            "reason": "Vượt đèn đỏ",
                            "light_state": event.get("signal_state") or "red",
                            "confidence": float(event.get("confidence") or 0.0),
                            "source_path": str(video_path),
                            "result_path": str(output_path),
                            "status": "pending",
                            "session_id": session_id,
                            "frame_index": event.get("confirmation_frame_index", processed_frames),
                            "source_timestamp_seconds": event.get("source_timestamp_seconds", source_timestamp_seconds),
                            "crossing_timestamp_seconds": event.get("crossing_timestamp_seconds"),
                            "confirmation_timestamp_seconds": event.get("confirmation_timestamp_seconds", source_timestamp_seconds),
                            "crossing_frame_index": event.get("crossing_frame_index"),
                            "confirmation_frame_index": event.get("confirmation_frame_index", processed_frames),
                            "track_id": track_id,
                            "vehicle_journey_id": event.get("vehicle_journey_id"),
                            "evidence_path": staged.evidence_rel,
                            "vehicle_crop_path": staged.vehicle_crop_rel,
                            "plate_crop_path": staged.plate_crop_rel,
                            "raw_metadata": {
                                "track_id": track_id,
                                "vehicle_journey_id": event.get("vehicle_journey_id"),
                                "frame_index": processed_frames,
                                "stop_line_coords": stop_line_coords,
                                "post_line_violation_region": event.get("post_line_violation_region"),
                                "original_frame_path": original_frame_rel,
                                "evidence_completeness": {
                                    "original_frame": bool(original_frame_rel),
                                    "annotated_frame": bool(staged.evidence_rel),
                                    "vehicle_crop": bool(staged.vehicle_crop_rel),
                                    "plate_crop": bool(staged.plate_crop_rel),
                                    "plate_crop_reason": None if staged.plate_crop_rel else "yolo_c_no_plate_detected_across_track_window",
                                },
                                "plate_bbox": event.get("plate_bbox"),
                                "source_timestamp_seconds": event.get("source_timestamp_seconds", source_timestamp_seconds),
                                "crossing_timestamp": event.get("crossing_timestamp_seconds"),
                                "crossing_timestamp_seconds": event.get("crossing_timestamp_seconds"),
                                "crossing_interpolated": bool(event.get("crossing_interpolated", False)),
                                "crossing_gap_frames": int(event.get("crossing_gap_frames", 1)),
                                "crossing_timestamp_basis": event.get("crossing_timestamp_basis"),
                                "confirmation_timestamp_seconds": event.get("confirmation_timestamp_seconds", source_timestamp_seconds),
                                "crossing_frame_index": event.get("crossing_frame_index"),
                                "confirmation_frame_index": event.get("confirmation_frame_index", processed_frames),
                                "signal_state_at_crossing": event.get("crossing_signal_state", event.get("signal_state")),
                                "crossing_signal_state": event.get("crossing_signal_state", event.get("signal_state")),
                                "signal_state": event.get("signal_state"),
                                "plate_confidence": event.get("plate_confidence"),
                                "ocr_confidence": ocr_details.get("ocr_confidence"),
                                "raw_ocr": ocr_details.get("raw_ocr", "UNKNOWN"),
                                "ocr_validation_status": ocr_details.get("validation_status"),
                                "ocr_reason": ocr_details.get("ocr_reason"),
                                "ocr_details": ocr_details,
                                "corridor_id": matched_corridor_id,
                                "stop_line_id": event.get("stop_line_id"),
                                "signal_cluster_id": event.get("signal_cluster_id"),
                                "geometry_source": geometry_source,
                                "geometry_confirmed_by": geometry_confirmed_by,
                                "geometry_confirmed_at": geometry_confirmed_at,
                                "geometry_confirmation_state": geometry_confirmation_state,
                                "best_crop_frame_index": best_crop_meta.get("best_crop_frame_index"),
                                "best_crop_score": best_crop_meta.get("best_crop_score"),
                                "bbox": [event.get("x1"), event.get("y1"), event.get("x2"), event.get("y2")],
                                "time_basis": "relative_video_timestamp",
                                "capture_datetime": None,
                                "recorded_at": datetime.now(timezone.utc).isoformat(),
                            },
                        },
                        staged_bundle=staged,
                    )
                    if not saved.get("duplicate"):
                        event_records += 1
                    # Task 14E Section VI: Expose real violation_id & evidence/crop paths on violation_events
                    # so the Violation-Only Result UI displays real vehicle/plate/original/annotated evidence.
                    public_ev.update({
                        "id": saved.get("id"),
                        "violation_id": saved.get("id"),
                        "evidence_path": staged.evidence_rel,
                        "original_frame_path": original_frame_rel,
                        "vehicle_crop_path": staged.vehicle_crop_rel,
                        "plate_crop_path": staged.plate_crop_rel,
                        "violation_video_path": output_path.name,
                        "corridor_id": matched_corridor_id,
                    })
                write_started = time.perf_counter()
                writer.write(processed)
                timings['video_write_seconds'] = timings.get('video_write_seconds', 0.0) + time.perf_counter() - write_started
                processed_frames += 1

                if progress_callback is not None:
                    if total_frames > 0:
                        percent = min(95, int((processed_frames / total_frames) * 100))
                    else:
                        percent = min(95, int(processed_frames * 2))
                    progress_callback(percent, processed_frames, total_frames)
    finally:
        cap.release()
        writer.release()
        with INFERENCE_LOCK:
            reset_tracking_state(vehicle_detector)

    signal_intervals = signal_interval_tracker.close(
        processed_frames / fps if fps > 0 else 0.0
    )

    if processed_frames == 0 or (total_frames and processed_frames != total_frames):
        raise RuntimeError(f"Video xử lý không đầy đủ: {processed_frames}/{total_frames} frame.")
    if progress_callback is not None:
        progress_callback(96, processed_frames, total_frames)
    transcode_started = time.perf_counter()
    output_video = transcode_video_for_web(output_path)
    transcode_seconds = time.perf_counter() - transcode_started
    elapsed = time.perf_counter() - start_time
    processing_fps = processed_frames / elapsed if elapsed > 0 else 0.0
    if progress_callback is not None:
        progress_callback(100, processed_frames, total_frames)

    recognition_results = list(track_recognition.values()) + unassigned_plate_results
    return {
        "width": width,
        "height": height,
        "fps": round(fps, 2),
        "source_frame_count": total_frames,
        "decoded_frame_count": processed_frames,
        "source_duration_seconds": round(total_frames / fps, 3) if fps > 0 and total_frames > 0 else 0.0,
        "inference_frame_count": processed_frames,
        "tracking_frame_count": processed_frames,
        "output_frame_count": processed_frames,
        "total_frames": processed_frames,
        "processing_fps": round(processing_fps, 2),
        "total_seconds": round(elapsed, 3),
        "transcode_seconds": round(transcode_seconds, 3),
        "session_id": session_id,
        "source_mode": source_mode,
        "media_analysis_context": media_context.as_dict() if media_context is not None else None,
        "geometry_decision": geometry_decision_payload,
        "spatial_model": spatial_model_payload,
        "vehicle_detection_roi": list(vehicle_detection_roi) if vehicle_detection_roi else None,
        "persisted_events": persist_events,
        "persisted_event_count": event_records,
        "violation_events": public_events,
        "crossing_gate": {
            "gates": [
                {"corridor_id": g.corridor_id, "stop_line_id": g.stop_line_id, "direction": g.direction,
                 "stop_line": [round(g.p1[0]), round(g.p1[1]), round(g.p2[0]), round(g.p2[1])],
                 "pre_depth_px": round(g.pre_depth), "post_depth_px": round(g.post_depth),
                 "rejections": list(g.rejections)}
                for g in crossing_gates.gates.values()
            ],
            "candidates": [
                {
                    **c.as_dict(),
                    "before_frame_index": c.crossing_frame_index - 1,
                    **(g.post_crossing_observations.get(c.track_id) or {}),
                }
                for g in crossing_gates.gates.values()
                for c in g.candidates.values()
            ],
            "suppressed_by_gate": gate_suppressed_total,
            "excluded_non_motor": excluded_events_total,
        },
        "geometry_review": {
            "decision_state": getattr(media_context, "decision_state", None) if media_context is not None else None,
            "enforcement_active": bool(crossing_gates),
            "needs_confirmation": bool(media_context is not None and not crossing_gates and source_mode == "upload"),
        },
        "detection_counts": detection_counts,
        "signal_intervals": signal_intervals,
        "tracking_counts": {
            "vehicle_detections_total": detection_counts["vehicle"],
            "unique_track_ids": len(track_ledger.seen_track_ids),
            "candidate_track_entities": track_ledger.next_entity_id - 1,
            "estimated_unique_vehicles": sum(count >= 2 for count in track_ledger.entity_observation_counts.values()),
            "unconfirmed_short_track_entities": sum(count < 2 for count in track_ledger.entity_observation_counts.values()),
            "max_active_track_ids": max_active_tracks,
            "reappeared_track_ids": track_ledger.track_id_reappearances,
            "possible_id_reuse_after_gap": track_ledger.long_gap_reappearances,
            "id_switch_merges": track_ledger.id_switch_merges,
            "track_lifetimes": {
                str(track_id): dict(values)
                for track_id, values in sorted(track_ledger.track_lifetimes.items())
            },
        },
        "lane_direction_filter": {
            "configured": vehicle_zone_filter.configured,
            "lane_roi": list(lane_roi) if lane_roi else None,
            "corridor_rois": [list(roi) for roi in corridor_rois],
            "allowed_direction": vehicle_zone_filter.allowed_direction,
            "tracking_direction": vehicle_zone_filter.tracking_direction,
            "needs_calibration": not vehicle_zone_filter.configured,
            "detection_status_counts": lane_filter_totals,
        },
        "detection_filter": {
            "raw_vehicle_detections_total": raw_vehicle_detections_total,
            "rejected_counts": detection_filter_totals,
            "warning": detection_filter.warning,
        },
        "signal_state_counts": signal_counts,
        "last_frame_metadata": latest_metadata,
        "timings": {key: round(value, 4) for key, value in timings.items()},
        "models": model_runtime_info(),
        "stop_line_configured": stop_line.enabled,
        "signal_roi": signal_roi,
        "ocr_results": recognition_results,
        "recognition_results": recognition_results,
        "output_video": output_video,
    }


def scale_camera_zone(zone: dict[str, Any], width: int, height: int) -> tuple[StopLineConfig, tuple[int, int, int, int] | None]:
    scale_x = width / int(zone.get('reference_width') or width)
    scale_y = height / int(zone.get('reference_height') or height)
    line = StopLineConfig(
        stop_line_ratio=float(zone.get('stop_line_ratio', DEFAULT_STOP_LINE_RATIO)),
        stop_line_x1=int(float(zone.get('stop_line_x1', 0)) * scale_x),
        stop_line_x2=int(float(zone.get('stop_line_x2', 0)) * scale_x),
        stop_line_y1=int(float(zone['stop_line_y1']) * scale_y) if zone.get('stop_line_y1') is not None else None,
        stop_line_y2=int(float(zone['stop_line_y2']) * scale_y) if zone.get('stop_line_y2') is not None else None,
        direction=str(zone.get('allowed_direction') or zone.get('direction') or 'down'),
        enabled=bool(zone.get('stop_line_configured')),
    )
    roi = zone.get('signal_roi')
    signal_roi = tuple(int(float(value) * scale) for value, scale in zip(roi, (scale_x, scale_y, scale_x, scale_y))) if roi and len(roi) == 4 else None
    return line, signal_roi


def scale_camera_roi(
    roi: list[int] | tuple[int, ...] | None,
    zone: dict[str, Any],
    width: int,
    height: int,
) -> tuple[int, ...] | None:
    if not roi or len(roi) < 4 or len(roi) % 2:
        return None
    scale_x = width / int(zone.get("reference_width") or width)
    scale_y = height / int(zone.get("reference_height") or height)
    scaled = tuple(int(float(value) * (scale_x if index % 2 == 0 else scale_y)) for index, value in enumerate(roi))
    if len(scaled) == 4 and (scaled[0] >= scaled[2] or scaled[1] >= scaled[3]):
        return None
    return scaled


def safe_delete_file(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def safe_output_path(relative_path: str | None) -> Path | None:
    if not relative_path:
        return None
    cleaned = str(relative_path).strip().replace("\\", "/")
    if not cleaned or cleaned.startswith("/"):
        return None
    parts = [part for part in cleaned.split("/") if part and part != "."]
    if not parts or any(part == ".." or ":" in part for part in parts):
        return None
    root = OUTPUT_DIR.resolve()
    candidate = root.joinpath(*parts).resolve()
    allowed_roots = [root]
    if parts[0] == "evidence":
        ev_link = OUTPUT_DIR / "evidence"
        if ev_link.is_symlink() or ev_link.is_dir():
            allowed_roots.append(ev_link.resolve())
    if not any(candidate == allowed or allowed in candidate.parents for allowed in allowed_roots):
        return None
    return candidate


def _set_job_status(job_id: str, payload: dict[str, Any]) -> None:
    """Update JOB_STATUS under lock while preserving ownership and file bindings."""
    with JOB_STATUS_LOCK:
        existing = JOB_STATUS.get(job_id) or {}
        updated = dict(payload)
        for key in ("owner_scope", "source_filename", "result_filename"):
            if key not in updated and key in existing:
                updated[key] = existing[key]
        updated["_updated_monotonic"] = time.monotonic()
        JOB_STATUS[job_id] = updated


def _remember_public_session_job(job_id: str) -> None:
    raw = session.get("public_job_ids")
    jobs = [str(item) for item in raw if isinstance(item, str)] if isinstance(raw, list) else []
    jobs = [item for item in jobs if item != job_id]
    jobs.append(job_id)
    session["public_job_ids"] = jobs[-MAX_PUBLIC_SESSION_JOBS:]
    session.modified = True


def _is_safe_public_basename(filename: str | None) -> str | None:
    if not filename or not isinstance(filename, str):
        return None
    if "/" in filename or "\\" in filename or "\x00" in filename:
        return None
    if filename in {".", ".."} or Path(filename).name != filename:
        return None
    return filename


def _public_session_owns_job(job_id: str, job: dict[str, Any] | None) -> bool:
    if not job or job.get("owner_scope") != "public":
        return False
    allowed = session.get("public_job_ids")
    return isinstance(allowed, list) and job_id in allowed


def _public_session_owns_file(filename: str, field: str) -> str | None:
    safe_name = _is_safe_public_basename(filename)
    if not safe_name:
        return None
    allowed = session.get("public_job_ids")
    if not isinstance(allowed, list) or not allowed:
        return None
    with JOB_STATUS_LOCK:
        for owned_id in allowed:
            job = JOB_STATUS.get(str(owned_id))
            if not job or job.get("owner_scope") != "public":
                continue
            if job.get(field) == safe_name:
                return safe_name
    return None


def _public_recognition_summary_row(row: dict[str, Any]) -> dict[str, Any]:
    format_valid = row.get("validation_status") == "format_valid" and row.get("normalized_ocr") not in {None, "", "UNKNOWN"}
    plate = str(row.get("normalized_ocr")) if format_valid else "UNKNOWN"
    return {
        "vehicle_type": row.get("vehicle_type") or "unknown",
        "plate": plate,
        "normalized_ocr": plate,
        "validation_status": row.get("validation_status") or "unverified",
        "detection_status": row.get("detection_status") or "unknown",
        "plate_detection_confidence": row.get("plate_detection_confidence"),
    }


def _build_geometry_review_bundle(context: MediaAnalysisContext) -> dict[str, Any]:
    """Build the 10-component Geometry Review payload for upload jobs (Task 14G Section III)."""
    sm = build_spatial_model_from_upload_context(context)
    w, h = int(context.width), int(context.height)
    road_poly = list(sm.road_roi.geometry) if sm.road_roi is not None else None

    # Signal clusters & default signal ROI (confirmed or best valid candidate)
    sig_clusters: list[dict[str, Any]] = []
    for item in (context.signal_clusters or ()):
        roi = item.get("roi_px")
        if roi and len(roi) == 4 and str(item.get("geometry_status") or "") != "rejected":
            sig_clusters.append({
                "signal_cluster_id": item.get("signal_cluster_id"),
                "roi_px": [int(v) for v in roi],
                "confidence": float(item.get("confidence") or 0.0),
                "status": item.get("geometry_status") or "candidate",
                "associated_corridor_ids": list(item.get("associated_corridor_ids") or []),
            })
    active_sig_roi = (
        [int(v) for v in context.signal_roi]
        if context.signal_roi is not None
        else (sig_clusters[0]["roi_px"] if sig_clusters else None)
    )

    # Approaches & lane boundaries
    approaches: list[dict[str, Any]] = []
    for b in sm.corridor_bindings:
        approaches.append({
            "corridor_id": b.corridor_id,
            "corridor_role": b.corridor_role,
            "direction": b.allowed_direction,
            "polygon_px": [int(v) for v in b.corridor_polygon] if b.corridor_polygon else None,
            "signal_roi": [int(v) for v in b.signal_roi] if b.signal_roi else active_sig_roi,
            "signal_association_status": b.signal_association_status,
            "stop_line": [int(v) for v in b.stop_line_endpoints] if b.stop_line_endpoints else None,
            "post_line_violation_region": [int(v) for v in b.post_line_violation_region] if b.post_line_violation_region else None,
            "enforcement_ready": bool(b.enforcement_ready),
        })
    active_lane_roi = (
        [int(v) for v in context.lane_roi]
        if context.lane_roi is not None
        else (approaches[0]["polygon_px"] if approaches and approaches[0].get("polygon_px") else road_poly)
    )
    active_dir = context.allowed_direction or (
        approaches[0]["direction"] if approaches and approaches[0].get("direction") in {"up", "down", "left", "right"} else "up"
    )

    # Stop-line candidate (confirmed or non-crosswalk candidate — NEVER fabricated!)
    sl_confirmed = bool(context.stop_line is not None and (context.geometry_status or {}).get("stop_line") in {"confirmed", "validated"})
    sl_candidate = (
        [int(v) for v in context.stop_line]
        if context.stop_line is not None
        else ([int(v) for v in sm.candidate_stop_line] if sm.candidate_stop_line is not None else None)
    )

    # Crosswalks (for visual warning & server-side rejection)
    crosswalks: list[list[int]] = []
    for cw in (context.pedestrian_crossing_clusters or ()):
        coords = cw.get("coordinates") or cw.get("bbox")
        if coords and len(coords) == 4:
            if max(float(v) for v in coords) <= 1.05:
                crosswalks.append([int(round(coords[0] * w)), int(round(coords[1] * h)), int(round(coords[2] * w)), int(round(coords[3] * h))])
            else:
                crosswalks.append([int(round(v)) for v in coords])

    post_line_region = None
    if approaches and approaches[0].get("post_line_violation_region"):
        post_line_region = approaches[0]["post_line_violation_region"]
    elif sm.candidate_post_line_region is not None:
        post_line_region = [int(v) for v in sm.candidate_post_line_region]

    # Task 14H Blocker A: Per-component 12-item provenance & auto-validation model.
    # Never conflates auto_validated with manually_confirmed; never forces unresolved parts.
    ev_frames = [int(f) for f in (context.evidence_frames or ())][:24]
    raw_statuses = dict(context.geometry_status or {})
    raw_confs = dict(context.geometry_confidence or {})
    is_manual_confirmed = bool(
        context.geometry_source in {"admin_upload_confirmation", "user_upload_confirmation"}
        and context.is_violation_ready
    )
    sampled_n = max(1, int(context.sampled_frames or 0))
    moving_tracks_n = sum(1 for tr in (context.vehicle_trajectories or ()) if tr.get("direction") in {"up", "down", "left", "right"})
    primary_corr_id = approaches[0]["corridor_id"] if approaches else None
    top_sig = sig_clusters[0] if sig_clusters else None
    sig_auto_ok = bool(
        top_sig is not None
        and float(top_sig.get("confidence", 0.0)) >= 0.65
        and int(context.signal_samples or 0) >= max(4, round(sampled_n * 0.25))
    )
    road_auto_ok = bool(road_poly is not None and int(context.vehicle_samples or 0) >= 8 and context.road_y_min_ratio is not None)
    topo_val = str(context.road_topology or "unknown")
    topo_auto_ok = bool(
        (topo_val in {"two_way", "multi_approach"} and moving_tracks_n >= 4)
        or (topo_val == "one_way" and moving_tracks_n >= 5)
    )
    lane_auto_ok = bool(raw_statuses.get("lane_roi") == "validated" and context.lane_roi is not None)
    dir_auto_ok = bool(raw_statuses.get("allowed_direction") == "validated" and context.allowed_direction in {"up", "down", "left", "right"})
    sl_auto_ok = bool(raw_statuses.get("stop_line") == "validated" and context.stop_line is not None and not is_manual_confirmed)
    sig_assoc_auto_ok = bool(
        approaches
        and approaches[0].get("signal_association_status") == "linked"
        and sig_auto_ok
    )

    def _comp(status: str, conf: float, source: str, reason: str, assoc_id: str | None = None) -> dict[str, Any]:
        return {
            "status": status,
            "confidence": round(float(conf), 3),
            "source": source,
            "evidence_frames": ev_frames,
            "validation_reason": reason,
            "association_id": assoc_id,
        }

    src_man = str(context.geometry_source or "user_upload_confirmation")
    components: dict[str, dict[str, Any]] = {
        "road_roi": _comp(
            "auto_validated" if road_auto_ok else ("estimated" if road_poly else "unknown"),
            raw_confs.get("vehicle_detection_roi", 0.85 if road_auto_ok else 0.0),
            "auto_geometry",
            "perspective_road_surface_supported_by_vehicle_footpoints" if road_auto_ok else "insufficient_road_surface_support",
            "road_roi_01" if road_poly else None,
        ),
        "road_topology": _comp(
            "auto_validated" if topo_auto_ok else ("estimated" if topo_val != "unknown" else "unknown"),
            0.85 if topo_auto_ok else (0.50 if topo_val != "unknown" else 0.0),
            "auto_geometry",
            f"trajectory_topology_{topo_val}_moving_tracks_{moving_tracks_n}",
            topo_val,
        ),
        "approach": _comp(
            "manually_confirmed" if is_manual_confirmed else ("auto_validated" if lane_auto_ok else ("candidate" if approaches else "needs_confirmation")),
            1.0 if is_manual_confirmed else float(raw_confs.get("lane_roi", 0.0)),
            src_man if is_manual_confirmed else "auto_geometry",
            "user_confirmed_approach" if is_manual_confirmed else ("validated_primary_corridor" if lane_auto_ok else "approach_corridor_requires_confirmation"),
            primary_corr_id,
        ),
        "lane_boundaries": _comp(
            "manually_confirmed" if is_manual_confirmed else ("auto_validated" if lane_auto_ok else ("candidate" if active_lane_roi else "needs_confirmation")),
            1.0 if is_manual_confirmed else float(raw_confs.get("lane_roi", 0.0)),
            src_man if is_manual_confirmed else "auto_geometry",
            "user_confirmed_lane_roi" if is_manual_confirmed else ("validated_lane_polygon" if lane_auto_ok else "lane_boundaries_unconfirmed"),
            primary_corr_id,
        ),
        "allowed_direction": _comp(
            "manually_confirmed" if is_manual_confirmed else ("auto_validated" if dir_auto_ok else ("candidate" if active_dir else "needs_confirmation")),
            1.0 if is_manual_confirmed else float(raw_confs.get("allowed_direction", 0.0)),
            src_man if is_manual_confirmed else "auto_geometry",
            "user_confirmed_direction" if is_manual_confirmed else ("validated_trajectory_direction" if dir_auto_ok else "direction_needs_confirmation"),
            primary_corr_id,
        ),
        "signal_cluster": _comp(
            "manually_confirmed" if (is_manual_confirmed and not sig_auto_ok) else ("auto_validated" if sig_auto_ok else ("candidate" if top_sig else "needs_confirmation")),
            float(top_sig["confidence"]) if top_sig else (1.0 if is_manual_confirmed else 0.0),
            "yoloB" if top_sig else (src_man if is_manual_confirmed else "auto_geometry"),
            "stable_multiframe_yoloB_signal_cluster" if sig_auto_ok else ("user_confirmed_signal" if is_manual_confirmed else "signal_cluster_insufficient_support"),
            str(top_sig.get("signal_cluster_id")) if top_sig else None,
        ),
        "signal_roi": _comp(
            "manually_confirmed" if (is_manual_confirmed and not sig_auto_ok) else ("auto_validated" if sig_auto_ok else ("candidate" if active_sig_roi else "needs_confirmation")),
            float(top_sig["confidence"]) if top_sig else (1.0 if is_manual_confirmed else 0.0),
            "yoloB" if sig_auto_ok else (src_man if is_manual_confirmed else "auto_geometry"),
            "auto_validated_from_high_conf_signal_cluster" if sig_auto_ok else ("user_confirmed_signal_roi" if is_manual_confirmed else "signal_roi_needs_confirmation"),
            str(top_sig.get("signal_cluster_id")) if top_sig else None,
        ),
        "signal_to_approach": _comp(
            "manually_confirmed" if is_manual_confirmed else ("auto_validated" if sig_assoc_auto_ok else "needs_confirmation"),
            1.0 if is_manual_confirmed else (float(top_sig["confidence"]) if sig_assoc_auto_ok and top_sig else 0.0),
            src_man if is_manual_confirmed else "auto_geometry",
            "user_confirmed_signal_corridor_binding" if is_manual_confirmed else ("linked_signal_to_primary_corridor" if sig_assoc_auto_ok else "signal_to_approach_unlinked"),
            primary_corr_id,
        ),
        "stop_line": _comp(
            "manually_confirmed" if is_manual_confirmed else ("auto_validated" if sl_auto_ok else ("candidate" if sl_candidate else "needs_confirmation")),
            1.0 if is_manual_confirmed else float(raw_confs.get("stop_line", 0.0)),
            src_man if is_manual_confirmed else str((context.geometry_methods or {}).get("stop_line") or "auto_geometry"),
            "user_confirmed_stop_line" if is_manual_confirmed else ("validated_stop_line_segment" if sl_auto_ok else ("stop_line_candidate_needs_review" if sl_candidate else "stop_line_faded_or_occluded_needs_confirmation")),
            primary_corr_id,
        ),
        "crosswalk": _comp(
            "auto_validated" if sampled_n >= 8 else "unknown",
            0.90 if crosswalks else (0.80 if sampled_n >= 8 else 0.0),
            "auto_geometry",
            f"detected_{len(crosswalks)}_crosswalk_clusters_excluded_from_stopline" if crosswalks else "no_conflicting_crosswalk_detected",
            "road_roi_01",
        ),
        "post_line_violation_region": _comp(
            "manually_confirmed" if is_manual_confirmed else ("auto_validated" if (sl_auto_ok and lane_auto_ok and dir_auto_ok) else ("candidate" if post_line_region else "needs_confirmation")),
            1.0 if is_manual_confirmed else (0.85 if (sl_auto_ok and lane_auto_ok and dir_auto_ok) else 0.0),
            src_man if is_manual_confirmed else "auto_geometry",
            "derived_from_confirmed_stop_line_and_lane" if (is_manual_confirmed or (sl_auto_ok and lane_auto_ok and dir_auto_ok)) else "awaiting_confirmed_stop_line",
            primary_corr_id,
        ),
        "corridor_enforcement_binding": _comp(
            "manually_confirmed" if is_manual_confirmed else ("auto_validated" if context.is_violation_ready else "needs_confirmation"),
            1.0 if (is_manual_confirmed or context.is_violation_ready) else 0.0,
            src_man if is_manual_confirmed else "auto_geometry",
            "all_enforcement_components_confirmed" if (is_manual_confirmed or context.is_violation_ready) else "waiting_on_unresolved_enforcement_components",
            primary_corr_id,
        ),
    }
    auto_validated_components = [k for k, v in components.items() if v["status"] == "auto_validated"]
    manually_confirmed_components = [k for k, v in components.items() if v["status"] == "manually_confirmed"]
    unresolved_components = [
        k for k, v in components.items()
        if v["status"] not in {"auto_validated", "manually_confirmed"}
    ]

    return {
        "width": w,
        "height": h,
        "decision_state": context.decision_state,
        "is_violation_ready": bool(context.is_violation_ready),
        "enforcement_active": bool(context.is_violation_ready),
        "needs_confirmation": not bool(context.is_violation_ready),
        "road_topology": context.road_topology,
        "road_roi": road_poly,
        "approaches": approaches,
        "lane_roi": active_lane_roi,
        "allowed_direction": active_dir,
        "signal_roi": active_sig_roi,
        "signal_clusters": sig_clusters,
        "stop_line_candidate": sl_candidate,
        "stop_line_confirmed": sl_confirmed,
        "crosswalks": crosswalks,
        "post_line_violation_region": post_line_region,
        "component_statuses": dict(context.geometry_status or {}),
        "components": components,
        "auto_validated_components": auto_validated_components,
        "manually_confirmed_components": manually_confirmed_components,
        "unresolved_components": unresolved_components,
        "limitations": list(context.limitations or ()),
    }


def _stop_line_overlaps_crosswalk(
    stop_line: tuple[int, int, int, int] | list[int],
    context: MediaAnalysisContext,
) -> bool:
    """Reject a user-submitted stop-line that lies squarely inside a detected pedestrian crosswalk."""
    x1, y1, x2, y2 = (float(v) for v in stop_line)
    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    w, h = max(1, int(context.width)), max(1, int(context.height))
    for cw in (context.pedestrian_crossing_clusters or ()):
        coords = cw.get("coordinates") or cw.get("bbox")
        if not coords or len(coords) != 4:
            continue
        if max(float(v) for v in coords) <= 1.05:
            cx1, cy1, cx2, cy2 = coords[0] * w, coords[1] * h, coords[2] * w, coords[3] * h
        else:
            cx1, cy1, cx2, cy2 = (float(v) for v in coords)
        if cx1 <= mx <= cx2 and cy1 + 4.0 <= my <= cy2 - 4.0:
            return True
    return False


def _cleanup_job_reprocess_artifacts(job_id: str, *, clear_db: bool) -> int:
    """Remove prior evidence files & DB rows for this upload job before reprocessing from frame 0."""
    ev_dir = OUTPUT_DIR / "evidence" / job_id
    if ev_dir.exists():
        shutil.rmtree(ev_dir, ignore_errors=True)
    deleted_rows = 0
    if clear_db:
        with get_db_connection() as conn:
            cur = conn.execute("DELETE FROM violations WHERE session_id = ?", (job_id,))
            deleted_rows = int(cur.rowcount or 0)
            conn.commit()
    return deleted_rows


def _public_job_payload(job: dict[str, Any]) -> dict[str, Any]:
    """Return a strict whitelist of fields safe for public analysis UI."""
    payload: dict[str, Any] = {
        "status": job.get("status"),
        "workflow_state": job.get("workflow_state"),
        "progress": job.get("progress", 0),
        "message": job.get("message", ""),
        "mode": "analysis",
        "reprocess_count": int(job.get("reprocess_count", 0)),
    }
    for key in ("processed_frames", "total_frames", "web_ready"):
        if key in job:
            payload[key] = job[key]
    if isinstance(job.get("geometry_review"), dict):
        payload["geometry_review"] = dict(job["geometry_review"])
    if isinstance(job.get("geometry_confirmation"), dict):
        payload["geometry_confirmation"] = dict(job["geometry_confirmation"])
    source_name = _is_safe_public_basename(job.get("source_filename"))
    if source_name and job.get("source_url"):
        payload["source_url"] = f"/uploads/{source_name}"
    result_name = _is_safe_public_basename(job.get("result_filename"))
    if result_name and job.get("result_url"):
        payload["result_url"] = f"/results/{result_name}"
        if job.get("download_url"):
            payload["download_url"] = f"/results/{result_name}?download=1"
    raw_stats = job.get("stats")
    if isinstance(raw_stats, dict):
        stats_out: dict[str, Any] = {}
        for key in ("width", "height", "fps", "total_frames", "temporal_evidence", "stop_line_configured"):
            if key in raw_stats:
                stats_out[key] = raw_stats[key]
        if isinstance(raw_stats.get("detection_counts"), dict):
            dc = raw_stats["detection_counts"]
            stats_out["detection_counts"] = {
                k: dc.get(k) for k in ("vehicle", "signal", "plate") if k in dc
            }
        if isinstance(raw_stats.get("signal_state_counts"), dict):
            stats_out["signal_state_counts"] = dict(raw_stats["signal_state_counts"])
        if isinstance(raw_stats.get("models"), dict):
            stats_out["models"] = {"mode": raw_stats["models"].get("mode")}
        if isinstance(raw_stats.get("output_video"), dict):
            ov = raw_stats["output_video"]
            stats_out["output_video"] = {
                k: ov[k] for k in ("web_ready", "warning") if k in ov
            }
        if isinstance(raw_stats.get("geometry_review"), dict):
            gr = raw_stats["geometry_review"]
            stats_out["geometry_review"] = {
                "decision_state": gr.get("decision_state"),
                "enforcement_active": bool(gr.get("enforcement_active", False)),
                "needs_confirmation": bool(gr.get("needs_confirmation", False)),
            }
        if isinstance(raw_stats.get("media_analysis_context"), dict):
            mc = raw_stats["media_analysis_context"]
            stats_out["media_analysis_context"] = {
                "decision_state": mc.get("decision_state"),
                "is_violation_ready": bool(mc.get("is_violation_ready", False)),
                "limitations": list(mc.get("limitations") or []),
            }
        if isinstance(raw_stats.get("violation_events"), list):
            stats_out["violation_events"] = [
                {
                    "id": ev.get("id"),
                    "violation_id": ev.get("violation_id"),
                    "event_type": ev.get("event_type", "RED_LIGHT_VIOLATION"),
                    "reason": ev.get("reason", "Vượt đèn đỏ"),
                    "track_id": ev.get("track_id"),
                    "corridor_id": ev.get("corridor_id"),
                    "vehicle_type": ev.get("vehicle_type"),
                    "plate": ev.get("plate") or "UNKNOWN",
                    "raw_ocr": ev.get("raw_ocr") or "UNKNOWN",
                    "ocr_confidence": ev.get("ocr_confidence"),
                    "signal_state": ev.get("signal_state"),
                    "crossing_signal_state": ev.get("crossing_signal_state"),
                    "frame_index": ev.get("frame_index"),
                    "crossing_frame_index": ev.get("crossing_frame_index"),
                    "source_timestamp_seconds": ev.get("source_timestamp_seconds"),
                    "crossing_timestamp_seconds": ev.get("crossing_timestamp_seconds"),
                    "evidence_path": ev.get("evidence_path"),
                    "original_frame_path": ev.get("original_frame_path"),
                    "vehicle_crop_path": ev.get("vehicle_crop_path"),
                    "plate_crop_path": ev.get("plate_crop_path"),
                    "violation_video_path": ev.get("violation_video_path"),
                }
                for ev in raw_stats["violation_events"]
                if isinstance(ev, dict)
            ]
        raw_rec = raw_stats.get("recognition_results") or raw_stats.get("ocr_results") or []
        if isinstance(raw_rec, list):
            stats_out["recognition_results"] = [
                _public_recognition_summary_row(item)
                for item in raw_rec
                if isinstance(item, dict)
            ]
        payload["stats"] = stats_out
    return payload


def process_uploaded_file(
    job_id: str,
    file_path: Path,
    conf_a: float,
    conf_b: float,
    imgsz_a: int,
    imgsz_b: int,
    mode: str = "analysis",
    camera_id: str = 'CAM-01',
    owner_scope: str = "admin",
    show_debug_overlay: bool = False,
) -> None:
    geometry_artifacts: dict[str, Any] | None = None
    effective_mode = "analysis" if owner_scope != "admin" else mode
    effective_camera_id = PUBLIC_UPLOAD_CAMERA_ID if owner_scope != "admin" else camera_id
    with JOB_STATUS_LOCK:
        job_debug_flag = bool((JOB_STATUS.get(job_id) or {}).get("show_debug_overlay", False))
    effective_show_debug = bool(show_debug_overlay or job_debug_flag) if owner_scope == "admin" else False
    allow_persist = owner_scope == "admin" and effective_mode == "monitoring"
    try:
        _set_job_status(job_id, {
            "status": "processing",
            "phase": "preliminary",
            "progress": 5,
            "message": "Đang phân tích sơ bộ hình học; chưa tạo hồ sơ vi phạm...",
            "owner_scope": owner_scope,
            "source_filename": file_path.name,
            "mode": effective_mode,
        })

        if file_path.suffix.lower() in VIDEO_EXTENSIONS:
            with INFERENCE_LOCK:
                loaded_models = load_models()
                context = estimate_upload_context(
                    file_path,
                    loaded_models.vehicle_detector,
                    conf=conf_a,
                    imgsz=imgsz_a,
                    signal_detector=loaded_models.signal_detector,
                    stop_line_detector=loaded_models.stop_line_detector,
                )
            UPLOAD_JOB_CONTEXTS[job_id] = context
            UPLOAD_JOB_RUNTIME[job_id] = {
                "file_path": file_path, "conf_a": conf_a, "conf_b": conf_b,
                "imgsz_a": imgsz_a, "imgsz_b": imgsz_b, "mode": effective_mode, "camera_id": effective_camera_id,
                "owner_scope": owner_scope,
            }
            try:
                geometry_artifacts = write_geometry_artifacts(
                    file_path,
                    context,
                    OUTPUT_DIR / "geometry" / job_id,
                )
            except Exception as artifact_error:  # noqa: BLE001
                LOGGER.warning("Could not write geometry artifacts for upload %s: %s", job_id, artifact_error)
                geometry_artifacts = {"status": "error", "error": str(artifact_error)}
            if context.decision_state == "INSUFFICIENT_DATA":
                limitations = "; ".join(context.limitations) if context.limitations else "Không đủ bằng chứng hình học."
                LOGGER.warning("Upload %s rejected for violation persistence: %s", job_id, limitations)

            # Phase 4B / Task 14G State Machine:
            # - Public / analysis uploads complete preliminary preview (status="done", persist_events=False)
            #   with workflow_state="geometry_review_required" when geometry is unconfirmed (NEVER "completed").
            # - Admin monitoring uploads with unconfirmed geometry MUST pause in "needs_confirmation"
            #   (workflow_state="awaiting_geometry_confirmation") without running ViolationEngine or writing DB.
            geometry_review_bundle = _build_geometry_review_bundle(context)
            if allow_persist and not context.is_violation_ready:
                _set_job_status(job_id, {
                    "status": "needs_confirmation",
                    "workflow_state": "awaiting_geometry_confirmation",
                    "phase": "preliminary",
                    "progress": 100,
                    "message": "AutoGeometry chưa đủ điều kiện chắc chắn cho chế độ giám sát; chờ Admin xác nhận hình học của video upload.",
                    "source_url": f"/uploads/{file_path.name}",
                    "source_filename": file_path.name,
                    "owner_scope": owner_scope,
                    "mode": effective_mode,
                    "requires_admin_confirmation": True,
                    "geometry_review": geometry_review_bundle,
                    "media_analysis_context": context.as_dict(),
                    "geometry_artifacts": geometry_artifacts,
                })
                return

        output_name = f"{file_path.stem}_result{file_path.suffix if file_path.suffix.lower() in IMAGE_EXTENSIONS else '.mp4'}"
        if file_path.suffix.lower() in IMAGE_EXTENSIONS:
            output_name = f"{file_path.stem}_result.png"
        elif file_path.suffix.lower() in VIDEO_EXTENSIONS:
            output_name = f"{file_path.stem}_result.mp4"

        output_path = OUTPUT_DIR / output_name
        safe_delete_file(output_path)

        if file_path.suffix.lower() in IMAGE_EXTENSIONS:
            result = process_image(file_path, output_path, conf_a, conf_b, imgsz_a, imgsz_b)
            _set_job_status(job_id, {
                "status": "done",
                "progress": 100,
                "message": "Xử lý ảnh hoàn tất.",
                "source_url": f"/uploads/{file_path.name}",
                "result_url": f"/results/{output_path.name}",
                "source_filename": file_path.name,
                "result_filename": output_path.name,
                "owner_scope": owner_scope,
                "mode": effective_mode,
                "stats": result,
            })
        elif file_path.suffix.lower() in VIDEO_EXTENSIONS:
            def update_progress(percent: int, frames: int, total: int) -> None:
                _set_job_status(job_id, {
                    "status": "processing",
                    "progress": percent,
                    "message": "Đã xử lý frame; đang chuẩn bị codec để phát trên web..." if percent >= 96 else f"Đang xử lý video: {frames}/{total if total > 0 else frames} frame",
                    "processed_frames": frames,
                    "total_frames": total,
                    "source_url": f"/uploads/{file_path.name}",
                    "source_filename": file_path.name,
                    "owner_scope": owner_scope,
                    "mode": effective_mode,
                })

            result = process_video(
                file_path,
                output_path,
                conf_a,
                conf_b,
                imgsz_a,
                imgsz_b,
                progress_callback=update_progress,
                session_id=job_id,
                # Task 36: Manual AI analysis uploads NEVER auto-persist into official violation DB.
                # Only configured live traffic camera streams persist official violation records.
                persist_events=False,
                camera_id=effective_camera_id,
                source_mode="upload",
                media_context_override=context,
                show_debug_overlay=effective_show_debug,
            )
            result["geometry_artifacts"] = geometry_artifacts
            video_warning = (result.get("output_video") or {}).get("warning")
            final_path = Path(result["output_video"]["path"])
            _set_job_status(job_id, {
                "status": "done",
                "workflow_state": "completed" if context.is_violation_ready else "geometry_review_required",
                "progress": 100,
                "message": (
                    "Xử lý video hoàn tất."
                    if context.is_violation_ready
                    else "Đã phân tích sơ bộ; cần xác nhận hình học (vạch dừng / làn / đèn) để chạy lại xét vi phạm vượt đèn đỏ."
                ) + (f" {video_warning}" if video_warning else ""),
                "source_url": f"/uploads/{file_path.name}",
                "result_url": f"/results/{final_path.name}",
                "download_url": f"/results/{final_path.name}?download=1",
                "source_filename": file_path.name,
                "result_filename": final_path.name,
                "owner_scope": owner_scope,
                "web_ready": bool(result["output_video"]["web_ready"]),
                "geometry_review": geometry_review_bundle,
                "stats": result,
                "mode": effective_mode,
            })
        else:
            _set_job_status(job_id, {"status": "error", "progress": 100, "message": "Định dạng tệp không được hỗ trợ.", "owner_scope": owner_scope, "source_filename": file_path.name, "mode": effective_mode})
    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("Upload job %s failed", job_id)
        _set_job_status(job_id, {"status": "error", "progress": 100, "message": str(exc), "owner_scope": owner_scope, "source_filename": file_path.name, "mode": effective_mode})


def run_uploaded_job(*args: Any, **kwargs: Any) -> None:
    # A queued job stays queued while another job owns the shared models.
    with INFERENCE_LOCK:
        process_uploaded_file(*args, **kwargs)


@app.route("/uploads/<path:filename>")
def serve_upload(filename: str):
    if admin_is_authenticated():
        return send_from_directory(str(UPLOAD_DIR), filename)
    owned_name = _public_session_owns_file(filename, "source_filename")
    if not owned_name:
        return jsonify({"error": "Không có quyền truy cập tệp tải lên này."}), 403
    root = UPLOAD_DIR.resolve()
    candidate = (root / owned_name).resolve()
    if candidate.parent != root or not candidate.is_file():
        return jsonify({"error": "Không có quyền truy cập tệp tải lên này."}), 403
    return send_from_directory(str(root), owned_name)

@app.route("/results/<path:filename>")
def serve_result(filename: str):
    if admin_is_authenticated():
        suffix = Path(filename).suffix.lower()
        mimetype = {".mp4": "video/mp4", ".webm": "video/webm"}.get(suffix)
        return send_from_directory(str(OUTPUT_DIR), filename, mimetype=mimetype, conditional=True, as_attachment=request.args.get('download') == '1')
    owned_name = _public_session_owns_file(filename, "result_filename")
    if owned_name:
        root = OUTPUT_DIR.resolve()
        candidate = (root / owned_name).resolve()
        if candidate.parent != root or not candidate.is_file():
            return jsonify({"error": "Tệp bằng chứng là dữ liệu nội bộ; bạn chỉ được xem kết quả phân tích của chính phiên mình."}), 403
        suffix = Path(owned_name).suffix.lower()
        mimetype = {".mp4": "video/mp4", ".webm": "video/webm"}.get(suffix)
        return send_from_directory(str(root), owned_name, mimetype=mimetype, conditional=True, as_attachment=request.args.get('download') == '1')
    # Task 14G: Allow public session to view evidence crops belonging strictly to its own upload job_id.
    norm_rel = filename.replace("\\", "/").lstrip("/")
    parts = norm_rel.split("/")
    if len(parts) == 3 and parts[0] == "evidence":
        ev_job_id = parts[1]
        with JOB_STATUS_LOCK:
            ev_job = JOB_STATUS.get(ev_job_id)
        if _public_session_owns_job(ev_job_id, ev_job):
            ev_root = (OUTPUT_DIR / "evidence" / ev_job_id).resolve()
            candidate = (OUTPUT_DIR / norm_rel).resolve()
            if candidate.parent == ev_root and candidate.is_file() and candidate.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                return send_from_directory(str(ev_root), candidate.name)
    return jsonify({"error": "Tệp bằng chứng là dữ liệu nội bộ; bạn chỉ được xem kết quả phân tích của chính phiên mình."}), 403


@app.errorhandler(RequestEntityTooLarge)
def upload_too_large(error: RequestEntityTooLarge):
    return jsonify({"error": f"Tệp vượt quá giới hạn tải lên {MAX_UPLOAD_MB} MB."}), 413


@app.errorhandler(404)
def handle_not_found_error(error: Any):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Không tìm thấy tài nguyên hoặc hồ sơ yêu cầu.", "code": 404}), 404
    return error


@app.errorhandler(405)
def handle_method_not_allowed_error(error: Any):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Phương thức HTTP không được hỗ trợ cho endpoint này.", "code": 405}), 405
    return error


@app.errorhandler(500)
def handle_internal_server_error(error: Any):
    if request.path.startswith("/api/"):
        trace_id = uuid.uuid4().hex[:10]
        original = getattr(error, "original_exception", error)
        LOGGER.exception("Unhandled API 500 [%s] on %s", trace_id, request.path)
        if isinstance(original, OSError) and getattr(original, "errno", None) == errno.ENOSPC:
            return jsonify({
                "error": "Không đủ dung lượng đĩa tạm để xử lý tệp tải lên (ENOSPC).",
                "code": 507,
                "trace_id": trace_id,
            }), 507
        return jsonify({"error": "Lỗi hệ thống nội bộ khi xử lý yêu cầu.", "code": 500, "trace_id": trace_id}), 500
    return error


@app.route("/api/login", methods=["POST"])
def staff_login():
    credentials = request.get_json(silent=True) or request.form
    employee_code = str(credentials.get("employeeCode", "") or credentials.get("username", "")).strip()
    password = str(credentials.get("password", "") or "")

    if verify_admin_credentials(employee_code, password):
        session.clear()
        session["admin_username"] = employee_code
        session["employee_code"] = employee_code
        session["role"] = "admin"
        mark_admin_login(employee_code)
        if request.is_json:
            return jsonify({"ok": True, "redirect": url_for("admin_dashboard")})
        return redirect(url_for("admin_dashboard"))

    session.clear()
    if request.is_json:
        return jsonify({"error": "Sai tài khoản hoặc mật khẩu Admin."}), 401
    return redirect(url_for("index", admin_login="required", auth_error="1"))


@app.route("/api/auth/status", methods=["GET"])
def auth_status_api():
    is_admin = admin_is_authenticated()
    resp = jsonify({
        "authenticated": is_admin,
        "username": str(session.get("employee_code") or session.get("admin_username") or "") if is_admin else "",
        "role": "admin" if is_admin else "guest",
    })
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/logout")
def staff_logout():
    session.clear()
    response = redirect(url_for("index"))
    response.headers["Cache-Control"] = "no-store"
    return response


def staff_is_authenticated() -> bool:
    return admin_is_authenticated()


def _public_upload_client_key() -> str:
    cf_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
    if cf_ip:
        return cf_ip[:64]
    return str(request.remote_addr or "unknown")[:64]


def _check_public_upload_rate_limit() -> tuple[bool, int]:
    """Sliding-window rate limiter for unauthenticated /api/upload requests."""
    limit = max(1, int(os.environ.get("TRAFFIC_AI_PUBLIC_UPLOAD_RATE_LIMIT", "5")))
    window = max(1.0, float(os.environ.get("TRAFFIC_AI_PUBLIC_UPLOAD_RATE_WINDOW_SECONDS", "60")))
    now = time.monotonic()
    cutoff = now - window
    client_key = _public_upload_client_key()
    with PUBLIC_UPLOAD_RATE_LOCK:
        bucket = [ts for ts in PUBLIC_UPLOAD_RATE_BUCKETS.get(client_key, []) if ts > cutoff]
        if len(bucket) >= limit:
            retry_after = max(1, int(math.ceil(bucket[0] + window - now)))
            PUBLIC_UPLOAD_RATE_BUCKETS[client_key] = bucket
            return False, retry_after
        bucket.append(now)
        PUBLIC_UPLOAD_RATE_BUCKETS[client_key] = bucket
        if len(PUBLIC_UPLOAD_RATE_BUCKETS) > 1024:
            stale_keys = [k for k, vals in PUBLIC_UPLOAD_RATE_BUCKETS.items() if not vals or vals[-1] <= cutoff]
            for k in stale_keys:
                PUBLIC_UPLOAD_RATE_BUCKETS.pop(k, None)
    return True, 0


@app.route("/api/upload", methods=["POST"])
def upload_file():
    is_admin = admin_is_authenticated()
    mode = str(request.form.get("mode", "analysis") or "analysis").strip().lower()
    if mode not in {"analysis", "monitoring"}:
        return jsonify({"error": "Chế độ xử lý không hợp lệ."}), 400
    if mode == "monitoring" and not is_admin:
        return jsonify({"error": "Cần xác thực cán bộ để chạy chế độ giám sát nghiệp vụ."}), 403
    if not is_admin:
        allowed, retry_after = _check_public_upload_rate_limit()
        if not allowed:
            resp = jsonify({
                "error": f"Bạn gửi yêu cầu tải lên quá nhanh. Vui lòng thử lại sau {retry_after} giây.",
                "retry_after_seconds": retry_after,
            })
            resp.headers["Retry-After"] = str(retry_after)
            return resp, 429
    if LIVE_CAMERA_STREAM is not None:
        return jsonify({"error": "Đang giám sát camera trực tiếp; dừng nguồn camera trước khi chạy upload để không trộn ByteTrack."}), 409
    uploaded = request.files.get("source_file")
    if uploaded is None or uploaded.filename == "":
        return jsonify({"error": "Vui lòng chọn tệp ảnh hoặc video để xử lý."}), 400

    safe_name = f"{uuid.uuid4().hex}_{Path(uploaded.filename).name}"
    source_path = UPLOAD_DIR / safe_name
    uploaded.save(source_path)

    try:
        conf_a = float(request.form.get("conf_a", "0.35"))
        conf_b = float(request.form.get("conf_b", "0.25"))
        imgsz_a = int(request.form.get("imgsz_a", "640"))
        imgsz_b = int(request.form.get("imgsz_b", "640"))
        if is_admin:
            camera_id = request.form.get('camera_id', 'CAM-01').strip()
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', camera_id):
                raise ValueError('Camera/source không hợp lệ.')
        else:
            # Never trust client-supplied camera_id, mode, or persist_events for guests.
            mode = "analysis"
            camera_id = PUBLIC_UPLOAD_CAMERA_ID
        if not 0.05 <= conf_a <= 0.95 or not 0.05 <= conf_b <= 0.95:
            raise ValueError("Confidence phải nằm trong khoảng 0.05 đến 0.95.")
        if imgsz_a not in {640, 960, 1280} or imgsz_b not in {640, 960, 1280}:
            raise ValueError("imgsz phải là 640, 960 hoặc 1280.")
    except (TypeError, ValueError) as exc:
        safe_delete_file(source_path)
        return jsonify({"error": str(exc) or "Thông số xử lý không hợp lệ."}), 400

    try:
        media_info = validate_media_file(source_path, uploaded.mimetype)
    except ValueError as exc:
        safe_delete_file(source_path)
        return jsonify({"error": str(exc)}), 400

    owner_scope = "admin" if is_admin else "public"
    show_debug_overlay = is_admin and str(request.form.get("show_debug_overlay", "")).strip().lower() in {"1", "true", "on", "yes"}
    job_id = uuid.uuid4().hex
    with JOB_STATUS_LOCK:
        _prune_stale_active_jobs_locked()
        # Task 32C: Only count genuinely active CPU jobs ('queued' / 'processing').
        # Idle 'needs_confirmation' / 'ready_to_confirm' jobs hold zero CPU workers and must NEVER block new uploads!
        if sum(1 for job in JOB_STATUS.values() if job.get("status") in {"queued", "processing"}) >= MAX_ACTIVE_JOBS:
            safe_delete_file(source_path)
            return jsonify({"error": "Hệ thống đang xử lý đủ số tác vụ CPU cho phép; vui lòng thử lại sau."}), 429
        JOB_STATUS[job_id] = {
            "status": "queued",
            "progress": 0,
            "message": "Đã nhận tệp, đang chờ xử lý...",
            "media": media_info,
            "mode": mode,
            "owner_scope": owner_scope,
            "source_filename": source_path.name,
            "show_debug_overlay": show_debug_overlay,
            "_updated_monotonic": time.monotonic(),
        }
    if not is_admin:
        _remember_public_session_job(job_id)

    thread = threading.Thread(
        target=run_uploaded_job,
        args=(job_id, source_path, conf_a, conf_b, imgsz_a, imgsz_b, mode, camera_id, owner_scope),
        daemon=True,
    )
    try:
        thread.start()
    except RuntimeError as exc:
        LOGGER.exception('Cannot start upload job %s', job_id)
        _set_job_status(job_id, {'status': 'error', 'progress': 100, 'message': str(exc), 'owner_scope': owner_scope, 'source_filename': source_path.name, 'mode': mode})
        return jsonify({'error': 'Không khởi động được tác vụ xử lý. Vui lòng thử lại.', 'job_id': job_id}), 503

    return jsonify({"job_id": job_id, "status": "queued", "mode": mode})


@app.route("/api/plate-ocr-test", methods=["POST"])
def plate_ocr_test():
    forbidden = require_admin_api()
    if forbidden:
        return forbidden
    uploaded = request.files.get("plate_test_image")
    if uploaded is None or uploaded.filename == "":
        return jsonify({"error": "Vui lòng chọn ảnh biển số để thử OCR."}), 400

    source_path = UPLOAD_DIR / f"ocr_test_{uuid.uuid4().hex}_{Path(uploaded.filename).name}"
    uploaded.save(source_path)
    try:
        image = cv2.imread(str(source_path))
        if image is None:
            return jsonify({"status": "error", "error": "Không đọc được ảnh đầu vào."}), 400

        with INFERENCE_LOCK:
            loaded_models = load_models()
            plate_detector = loaded_models.plate_detector
            device = loaded_models.device
            result_b = plate_detector.predict(source=image, imgsz=640, conf=0.22, verbose=False, device=device)[0]
        best_box = None
        best_conf = 0.0
        for box in getattr(result_b, "boxes", []):
            conf = float(box.conf[0]) if len(box.conf) else 0.0
            if conf > best_conf:
                best_conf = conf
                best_box = box

        if best_box is None:
            return jsonify({"status": "no_plate_detected", "raw_ocr": "UNKNOWN", "normalized_ocr": "UNKNOWN", "message": "Không phát hiện được biển số trong ảnh."})

        x1, y1, x2, y2 = map(int, best_box.xyxy[0].tolist())
        plate_crop = image[max(0, y1):min(image.shape[0], y2), max(0, x1):min(image.shape[1], x2)]
        if plate_crop.size == 0:
            return jsonify({"status": "error", "raw_ocr": "UNKNOWN", "normalized_ocr": "UNKNOWN", "message": "Không lấy được vùng biển số hợp lệ."})

        ocr_details = ocr_plate_details(plate_crop)
        raw_ocr = ocr_details["raw_ocr"]
        normalized = ocr_details["normalized_ocr"]
        return jsonify({
            "status": "format_valid" if ocr_details["validation_status"] == "format_valid" else "unverified",
            "raw_ocr": raw_ocr,
            "normalized_ocr": normalized,
            "detection_confidence": round(best_conf, 3),
            "ocr_confidence": ocr_details["ocr_confidence"],
            "validation_status": ocr_details["validation_status"],
            "plate_classification": ocr_details.get("plate_classification"),
            "plate_reason_code": ocr_details.get("plate_reason_code"),
            "province_code": ocr_details.get("province_code"),
            "context_warnings": ocr_details.get("context_warnings", []),
            "agreement_count": ocr_details.get("agreement_count", 0),
            "message": "OCR thử nghiệm biển số" if raw_ocr not in ("UNKNOWN", "OCR_UNAVAILABLE") else "OCR chưa xác minh được",
        })
    finally:
        safe_delete_file(source_path)


@app.route("/api/jobs/<job_id>")
def job_status(job_id: str):
    is_admin = admin_is_authenticated()
    with JOB_STATUS_LOCK:
        job = JOB_STATUS.get(job_id)
        snapshot = dict(job) if job is not None else None
    if is_admin:
        if snapshot is None:
            return jsonify({"error": "Job không tồn tại."}), 404
        admin_payload = {
            k: v for k, v in snapshot.items()
            if k not in {"owner_scope", "source_filename", "result_filename"}
        }
        response = jsonify(admin_payload)
        response.headers['Cache-Control'] = 'no-store'
        return response
    if not _public_session_owns_job(job_id, snapshot):
        return jsonify({"error": "Không có quyền truy cập trạng thái tác vụ này."}), 403
    response = jsonify(_public_job_payload(snapshot))
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.route("/api/jobs/<job_id>/confirm-geometry", methods=["POST"])
@app.route("/api/jobs/<job_id>/geometry/confirm", methods=["POST"])
def confirm_upload_geometry(job_id: str):
    is_admin = admin_is_authenticated()
    with JOB_STATUS_LOCK:
        job = JOB_STATUS.get(job_id)
        runtime = UPLOAD_JOB_RUNTIME.get(job_id)
        context = UPLOAD_JOB_CONTEXTS.get(job_id)
        if not is_admin:
            if not _public_session_owns_job(job_id, job):
                return jsonify({"error": "Không có quyền xác nhận hình học cho tác vụ này."}), 403
        if job is None or runtime is None or context is None:
            return jsonify({"error": "Không tìm thấy upload job hoặc job đã hết hạn."}), 404
        allowed_confirm_states = {"needs_confirmation", "ready_to_confirm", "done"}
        if job.get("status") not in allowed_confirm_states:
            return jsonify({"error": "Job không ở trạng thái cho phép xác nhận hình học."}), 409
        if runtime["mode"] == "monitoring" and not is_admin:
            return jsonify({"error": "Cần đăng nhập Admin để xác nhận chế độ giám sát nghiệp vụ."}), 403
        payload_json = request.get_json(silent=True) or {}
        if not isinstance(payload_json, dict):
            return jsonify({"error": "Payload hình học không hợp lệ."}), 400
        # Default vehicle_detection_roi and direction_vector when omitted by Geometry Review UI.
        if "vehicle_detection_roi" not in payload_json:
            payload_json = {**payload_json, "vehicle_detection_roi": [0, 0, context.width, context.height]}
        if not payload_json.get("direction_vector") and isinstance(payload_json.get("stop_line"), (list, tuple)) and len(payload_json["stop_line"]) == 4 and str(payload_json.get("allowed_direction") or "").lower() in {"up", "down", "left", "right"}:
            sl_raw = payload_json["stop_line"]
            try:
                mx = int((float(sl_raw[0]) + float(sl_raw[2])) // 2)
                my = int((float(sl_raw[1]) + float(sl_raw[3])) // 2)
                adir = str(payload_json["allowed_direction"]).lower()
                d_offsets = {"up": (0, 60, 0, -90), "down": (0, -60, 0, 90), "left": (60, 0, -90, 0), "right": (-60, 0, 90, 0)}
                ox1, oy1, ox2, oy2 = d_offsets[adir]
                payload_json = {
                    **payload_json,
                    "direction_vector": [
                        max(0, min(context.width - 1, mx + ox1)),
                        max(0, min(context.height - 1, my + oy1)),
                        max(0, min(context.width - 1, mx + ox2)),
                        max(0, min(context.height - 1, my + oy2)),
                    ],
                }
            except (TypeError, ValueError):
                pass
        try:
            geometry = validate_confirmed_geometry(payload_json, context.width, context.height)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        if geometry.get("stop_line") and _stop_line_overlaps_crosswalk(geometry["stop_line"], context):
            return jsonify({"error": "Đoạn vạch dừng đang nằm trùng lên vạch người đi bộ (crosswalk). Vui lòng đặt vạch dừng phía trước crosswalk."}), 400
        actor = str(session.get("admin_username") or session.get("employee_code") or "admin") if is_admin else "upload_user"
        geom_source = "admin_upload_confirmation" if is_admin else "user_upload_confirmation"
        confirmed_at = datetime.now(timezone.utc).isoformat()
        confirmed = confirm_media_context(
            context,
            geometry,
            confirmed_by=actor,
            confirmed_at=confirmed_at,
            geometry_source=geom_source,
        )
        if not confirmed.is_violation_ready:
            return jsonify({"error": "Cấu hình chưa đủ điều kiện an toàn để phân tích vi phạm."}), 400
        UPLOAD_JOB_CONTEXTS[job_id] = confirmed
        reprocess_num = int(job.get("reprocess_count", 0)) + 1
        confirmed_review = _build_geometry_review_bundle(confirmed)
        confirmation_record = {
            "decision_state": confirmed.decision_state,
            "confirmed_by": confirmed.confirmed_by,
            "confirmed_at": confirmed.confirmed_at,
            "geometry_source": confirmed.geometry_source,
            "reprocess_count": reprocess_num,
            "approved_geometry": {
                "vehicle_detection_roi": list(confirmed.vehicle_detection_roi) if confirmed.vehicle_detection_roi else None,
                "signal_roi": list(confirmed.signal_roi) if confirmed.signal_roi else None,
                "lane_roi": list(confirmed.lane_roi) if confirmed.lane_roi else None,
                "stop_line": list(confirmed.stop_line) if confirmed.stop_line else None,
                "allowed_direction": confirmed.allowed_direction,
                "direction_vector": list(confirmed.direction_vector) if confirmed.direction_vector else None,
            },
        }
        job.update({
            "status": "queued",
            "workflow_state": "ready_for_enforcement",
            "phase": "official",
            "progress": 0,
            "reprocess_count": reprocess_num,
            "message": "Đã xác nhận hình học; bắt đầu chạy lại toàn bộ video từ frame đầu.",
            "requires_admin_confirmation": False,
            "geometry_confirmation": confirmation_record,
            "geometry_review": confirmed_review,
            "media_analysis_context": confirmed.as_dict(),
        })

    def run_confirmed() -> None:
        allow_db_persist = bool(is_admin and runtime["mode"] == "monitoring" and confirmed.is_violation_ready)
        with INFERENCE_LOCK:
            try:
                _cleanup_job_reprocess_artifacts(job_id, clear_db=allow_db_persist)
                output_path = OUTPUT_DIR / f"{runtime['file_path'].stem}_{job_id[:8]}_r{reprocess_num}_confirmed.mp4"
                result = process_video(
                    runtime["file_path"], output_path, runtime["conf_a"], runtime["conf_b"],
                    runtime["imgsz_a"], runtime["imgsz_b"], session_id=job_id,
                    persist_events=allow_db_persist,
                    camera_id=runtime["camera_id"],
                    source_mode="upload", media_context_override=confirmed,
                    progress_callback=lambda percent, frames, total: _set_job_status(job_id, {
                        **(JOB_STATUS.get(job_id) or {}),
                        "status": "processing", "workflow_state": "processing", "phase": "official", "progress": percent,
                        "processed_frames": frames, "total_frames": total,
                        "message": f"Đang xử lý lại từ đầu video (lần #{reprocess_num}): {frames}/{total or frames} frame",
                    }),
                )
                final_path = Path(result["output_video"]["path"])
                _set_job_status(job_id, {
                    **(JOB_STATUS.get(job_id) or {}),
                    "status": "done", "workflow_state": "completed", "phase": "official", "progress": 100,
                    "reprocess_count": reprocess_num,
                    "message": "Phân tích vi phạm vượt đèn đỏ hoàn tất.",
                    "source_url": f"/uploads/{runtime['file_path'].name}",
                    "result_url": f"/results/{final_path.name}",
                    "download_url": f"/results/{final_path.name}?download=1",
                    "result_filename": final_path.name,
                    "web_ready": bool(result["output_video"]["web_ready"]),
                    "geometry_confirmation": confirmation_record,
                    "geometry_review": confirmed_review,
                    "media_analysis_context": confirmed.as_dict(),
                    "stats": result,
                })
            except Exception as exc:  # noqa: BLE001
                LOGGER.exception("Confirmed upload job %s failed", job_id)
                _set_job_status(job_id, {
                    **(JOB_STATUS.get(job_id) or {}),
                    "status": "error", "workflow_state": "failed", "phase": "official", "progress": 100, "message": str(exc),
                })

    threading.Thread(target=run_confirmed, daemon=True).start()
    return jsonify({
        "ok": True,
        "job_id": job_id,
        "status": "queued",
        "workflow_state": "ready_for_enforcement",
        "reprocess_count": reprocess_num,
        "decision_state": confirmed.decision_state,
        "geometry_confirmation": confirmation_record,
    })


@app.route("/api/jobs/<job_id>/cancel-geometry", methods=["POST"])
def cancel_upload_geometry(job_id: str):
    forbidden = require_admin_api()
    if forbidden:
        return forbidden
    with JOB_STATUS_LOCK:
        job = JOB_STATUS.get(job_id)
        runtime = UPLOAD_JOB_RUNTIME.get(job_id)
        if job is None or runtime is None or job.get("status") not in {"needs_confirmation", "ready_to_confirm"}:
            return jsonify({"error": "Job không còn ở trạng thái chờ xác nhận."}), 409
        preview_path = runtime.get("preview_path")
        if preview_path:
            safe_delete_file(preview_path)
        UPLOAD_JOB_CONTEXTS.pop(job_id, None)
        UPLOAD_JOB_RUNTIME.pop(job_id, None)
        job.update({"status": "cancelled", "phase": "preliminary", "progress": 100,
                    "message": "Đã hủy trước phân tích chính thức; không tạo hồ sơ vi phạm."})
    return jsonify({"ok": True, "status": "cancelled"})


def _public_lookup_projection(item: dict[str, Any]) -> dict[str, Any]:
    """Return only public-safe lookup fields, stripping internal AI/system metadata."""
    return {
        "id": item.get("id"),
        "plate": item.get("plate"),
        "vehicle_type": item.get("vehicle_type"),
        "location": item.get("location"),
        "violation_time": item.get("violation_time"),
        "source_timestamp_seconds": item.get("source_timestamp_seconds"),
        "reason": item.get("reason"),
        "light_state": item.get("light_state"),
        "status": item.get("status"),
        "test_only": bool(item.get("test_only")),
        "demo_event_code": item.get("demo_event_code"),
        "demo_illustration_url": item.get("demo_illustration_url"),
        "metadata": (
            {"demo_illustration_url": item.get("demo_illustration_url")}
            if item.get("demo_illustration_url")
            else {}
        ),
        "evidence_path": None,
        "source_path": None,
    }


@app.route("/api/violations/search")
def violation_search():
    plate = request.args.get("plate", "").strip()
    vehicle_type = request.args.get("vehicle_type", "all").strip().lower()
    is_admin = admin_is_authenticated()
    if not plate:
        return jsonify({
            "violations": [],
            "real": [],
            "simulated": [],
            "message": "Vui lòng nhập biển kiểm soát để tra cứu.",
        })
    raw_violations = get_violations_for_plate(plate, vehicle_type, include_admin_fields=is_admin)
    violations = raw_violations if is_admin else [_public_lookup_projection(item) for item in raw_violations]
    return jsonify({
        "violations": violations,
        "real": [item for item in violations if not item["test_only"]],
        "simulated": [item for item in violations if item["test_only"]],
    })


@app.route("/api/violations", methods=["GET", "POST"])
def violations_api():
    if request.method == "POST":
        if not staff_is_authenticated():
            return jsonify({"error": "Không có quyền ghi hồ sơ nghiệp vụ."}), 403
        payload = request.get_json(silent=True) or {}
        try:
            result = record_violation(payload)
        except PermissionError as exc:
            return jsonify({"error": str(exc)}), 403
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True, "violation": result}), 201
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được truy xuất danh sách hồ sơ vi phạm."}), 403
    return jsonify({"violations": get_latest_violations(limit=20, include_admin_fields=True)})


@app.route("/api/camera-zones", methods=["GET", "POST"])
def camera_zones_collection_api():
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xem hoặc quản lý danh sách cấu hình camera."}), 403
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Payload cấu hình camera không hợp lệ."}), 400
        camera_id = payload.get("camera_id")
        try:
            zone = create_camera_zone(str(camera_id or ""), payload)
            return jsonify({"ok": True, "zone": zone}), 201
        except FileExistsError as exc:
            return jsonify({"error": str(exc)}), 409
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            return jsonify({"error": f"Cấu hình vùng không hợp lệ: {exc}"}), 400
    cameras = list_camera_zones()
    return jsonify({"cameras": cameras, "count": len(cameras)})


@app.route("/api/camera-zones/<camera_id>", methods=["GET", "POST", "PUT", "DELETE"])
def camera_zone_api(camera_id: str):
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xem hoặc thay đổi cấu hình camera."}), 403
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Payload cấu hình camera không hợp lệ."}), 400
        try:
            return jsonify({"ok": True, "zone": save_camera_zone(camera_id, payload)})
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            return jsonify({"error": f"Cấu hình vùng không hợp lệ: {exc}"}), 400
    if request.method == "PUT":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Payload cấu hình camera không hợp lệ."}), 400
        try:
            return jsonify({"ok": True, "zone": update_camera_zone(camera_id, payload)})
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            return jsonify({"error": f"Cấu hình vùng không hợp lệ: {exc}"}), 400
    if request.method == "DELETE":
        try:
            delete_camera_zone(camera_id)
            return jsonify({"ok": True, "camera_id": camera_id})
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
    try:
        zone = get_camera_zone(camera_id, require_exists=True)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify({"zone": zone})


@app.route("/api/live-camera/reload", methods=["POST"])
def reload_live_camera_config():
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được reload cấu hình camera."}), 403
    payload = request.get_json(silent=True) or {}
    try:
        camera_id = validate_camera_id(payload.get("camera_id") or "CAM-01")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not camera_zone_exists(camera_id):
        return jsonify({"error": f"Camera '{camera_id}' không tồn tại."}), 404
    result = LIVE_CAMERA_RUNTIME_MANAGER.reload_camera(camera_id, zone_loader=get_camera_zone)
    status_code = 200 if result.get("ok") else 400
    return jsonify(result), status_code


def _build_live_camera_zone_summary(camera_id: str) -> dict[str, Any]:
    zone = get_camera_zone(camera_id)
    stop_line_ok = bool(zone.get("stop_line_configured"))
    signal_ok = bool(zone.get("signal_roi"))
    lane_ok = bool(zone.get("lane_roi"))
    dir_ok = bool(zone.get("allowed_direction"))
    configured = bool(stop_line_ok and signal_ok and lane_ok and dir_ok)
    missing: list[str] = []
    if not stop_line_ok:
        missing.append("vạch dừng (Stop-line)")
    if not signal_ok:
        missing.append("vùng đèn tín hiệu (Signal ROI)")
    if not lane_ok:
        missing.append("vùng làn giám sát (Lane ROI)")
    if not dir_ok:
        missing.append("hướng lưu thông")
    warning = (
        None
        if configured
        else (
            f"Camera {camera_id} chưa cấu hình đủ vùng giám sát và vạch dừng "
            f"(thiếu: {', '.join(missing)}). Hệ thống chỉ hiển thị hình ảnh trực tiếp "
            "và sẽ không tự tạo hồ sơ vi phạm cho đến khi Admin hiệu chỉnh đầy đủ."
        )
    )
    return {
        "camera_id": camera_id,
        "location": str(zone.get("location") or ""),
        "configured": configured,
        "stop_line_configured": stop_line_ok,
        "signal_roi_configured": signal_ok,
        "lane_roi_configured": lane_ok,
        "direction_configured": dir_ok,
        "missing_items": missing,
        "warning": warning,
    }


def _parse_live_camera_source(payload: dict[str, Any]) -> tuple[int | str, str]:
    raw_source = payload.get("source")
    source_value = str(raw_source if raw_source is not None else "webcam").strip()
    lowered = source_value.lower()
    raw_index = payload.get("device_index")
    custom_label = str(payload.get("device_label") or "").strip()[:120]

    if lowered == "webcam" or lowered.startswith("webcam:"):
        idx_candidate: Any = raw_index
        if lowered.startswith("webcam:"):
            suffix = source_value.split(":", 1)[1].strip()
            if suffix != "":
                idx_candidate = suffix
        if idx_candidate is None or idx_candidate == "":
            idx = 0
        else:
            if isinstance(idx_candidate, bool):
                raise ValueError("Chỉ số thiết bị webcam không hợp lệ.")
            try:
                idx = int(idx_candidate)
            except (TypeError, ValueError) as exc:
                raise ValueError("Chỉ số thiết bị webcam phải là số nguyên từ 0 đến 15.") from exc
            if idx < 0 or idx > 15:
                raise ValueError("Chỉ số thiết bị webcam phải nằm trong khoảng 0 đến 15.")
        label = custom_label or f"Webcam #{idx}"
        return idx, label

    if lowered.startswith(("rtsp://", "rtsps://")):
        return source_value, custom_label or "IP Camera RTSP"

    raise ValueError("Nguồn phải là webcam (hoặc webcam:<index>) hoặc URL RTSP của camera được phép sử dụng.")


@app.route("/api/live-camera/devices", methods=["GET"])
def list_live_camera_devices():
    if not staff_is_authenticated():
        return jsonify({"error": "Cần phiên Admin để quét thiết bị camera."}), 403
    active_index: int | None = None
    active_label: str | None = None
    active_resolution: tuple[int, int] | None = None
    with LIVE_CAMERA_LOCK:
        stream = LIVE_CAMERA_STREAM
        if stream is not None and isinstance(stream.source, int) and not stream.is_stopped_or_failed():
            st = stream.status()
            active_index = int(stream.source)
            active_label = str(st.get("device_label") or stream.device_label)
            res = st.get("resolution")
            if isinstance(res, list) and len(res) == 2:
                active_resolution = (int(res[0]), int(res[1]))
    devices = enumerate_webcam_devices(
        max_index=5,
        ffmpeg_bin=FFMPEG_BIN,
        active_index=active_index,
        active_label=active_label,
        active_resolution=active_resolution,
    )
    recommended = next((d["index"] for d in devices if d.get("recommended")), None)
    resp = jsonify({
        "devices": devices,
        "count": len(devices),
        "recommended_index": recommended,
        "active_device_index": active_index,
    })
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/live-camera/start", methods=["POST"])
def start_live_camera():
    global LIVE_CAMERA_STREAM
    if not staff_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được bắt đầu giám sát camera."}), 403
    payload = request.get_json(silent=True) or {}
    camera_id = str(payload.get("camera_id") or "CAM-01").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", camera_id):
        return jsonify({"error": "Mã camera không hợp lệ."}), 400
    try:
        source, device_label = _parse_live_camera_source(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    with JOB_STATUS_LOCK:
        busy_job = any(item.get("status") in {"queued", "processing"} for item in JOB_STATUS.values())
    if busy_job:
        return jsonify({"error": "Đang có tác vụ upload dùng model/tracker. Hãy đợi tác vụ kết thúc trước khi bật camera."}), 409
    with LIVE_CAMERA_LOCK:
        if (
            LIVE_CAMERA_STREAM is not None
            and not LIVE_CAMERA_STREAM.is_stopped_or_failed()
            and LIVE_CAMERA_STREAM.camera_id == camera_id
            and LIVE_CAMERA_STREAM.source == source
        ):
            status_payload = LIVE_CAMERA_STREAM.status()
            status_payload["runtime_config"] = LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status(camera_id)
            status_payload["zone_summary"] = _build_live_camera_zone_summary(camera_id)
            return jsonify({"ok": True, "already_running": True, "status": status_payload})

        if LIVE_CAMERA_STREAM is not None:
            prev_is_webcam = isinstance(LIVE_CAMERA_STREAM.source, int)
            LIVE_CAMERA_RUNTIME_MANAGER.clear_camera(LIVE_CAMERA_STREAM.camera_id)
            LIVE_CAMERA_STREAMS.pop(LIVE_CAMERA_STREAM.camera_id, None)
            LIVE_CAMERA_STREAM.stop()
            LIVE_CAMERA_STREAM = None
            if prev_is_webcam:
                time.sleep(0.15)
        with INFERENCE_LOCK:
            vehicle_detector = load_models().vehicle_detector
            reset_tracking_state(vehicle_detector)
        LIVE_CAMERA_RUNTIME_MANAGER.clear_camera(camera_id)
        stream = LiveCameraStream(
            source,
            camera_id,
            _live_camera_processor(camera_id),
            device_label=device_label,
        )
        LIVE_CAMERA_STREAM = stream
        LIVE_CAMERA_STREAMS[camera_id] = stream
        stream.start()
        ready = stream.wait_until_ready(timeout=5.0)
        status_payload = stream.status()
        status_payload["runtime_config"] = LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status(camera_id)
        status_payload["zone_summary"] = _build_live_camera_zone_summary(camera_id)
        if not ready or status_payload.get("frames_captured", 0) == 0 or status_payload.get("status") == "error":
            err_msg = status_payload.get("error_message") or (
                f"Không thể mở thiết bị {device_label}. Kiểm tra kết nối, quyền truy cập hoặc ứng dụng khác đang sử dụng camera."
            )
            err_code = status_payload.get("error_code") or "camera_start_failed"
            LIVE_CAMERA_STREAMS.pop(camera_id, None)
            LIVE_CAMERA_RUNTIME_MANAGER.clear_camera(camera_id)
            stream.stop()
            if LIVE_CAMERA_STREAM is stream:
                LIVE_CAMERA_STREAM = None
            status_payload["status"] = "error"
            status_payload["ui_state"] = "error"
            status_payload["error_code"] = err_code
            status_payload["error_message"] = err_msg
            return jsonify({"ok": False, "error": err_msg, "error_code": err_code, "status": status_payload}), 503
        return jsonify({"ok": True, "status": status_payload})


@app.route("/api/live-camera/stop", methods=["POST"])
def stop_live_camera():
    global LIVE_CAMERA_STREAM
    if not staff_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được dừng giám sát camera."}), 403
    camera_id = "CAM-01"
    with LIVE_CAMERA_LOCK:
        stream = LIVE_CAMERA_STREAM
        LIVE_CAMERA_STREAM = None
        if stream is not None:
            camera_id = stream.camera_id
            LIVE_CAMERA_STREAMS.pop(stream.camera_id, None)
            LIVE_CAMERA_RUNTIME_MANAGER.clear_camera(stream.camera_id)
            stream.stop()
        _LIVE_GATE_CACHE.clear()
        if MODEL_A_PATH.exists():
            with INFERENCE_LOCK:
                reset_tracking_state(load_models().vehicle_detector)
    stopped_payload = (
        stream.status()
        if stream is not None
        else {
            "camera_id": camera_id,
            "status": "stopped",
            "ui_state": "disconnected",
            "frames_captured": 0,
            "frames_processed": 0,
        }
    )
    stopped_payload["zone_summary"] = _build_live_camera_zone_summary(camera_id)
    return jsonify({"ok": True, "status": stopped_payload})


@app.route("/api/live-camera/status")
def live_camera_status():
    if not staff_is_authenticated():
        return jsonify({"error": "Cần phiên Admin để xem trạng thái camera."}), 403
    req_camera_id = str(request.args.get("camera_id") or "").strip()
    with LIVE_CAMERA_LOCK:
        stream = LIVE_CAMERA_STREAM
    if stream is not None:
        status_payload = stream.status()
        cam_id = stream.camera_id
        status_payload["runtime_config"] = LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status(cam_id)
        status_payload["zone_summary"] = _build_live_camera_zone_summary(cam_id)
    else:
        cam_id = req_camera_id if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", req_camera_id) else "CAM-01"
        status_payload = {
            "camera_id": cam_id,
            "status": "stopped",
            "ui_state": "disconnected",
            "device_index": None,
            "device_label": None,
            "source_type": None,
            "backend": None,
            "resolution": None,
            "error_code": None,
            "error_message": None,
            "frames_captured": 0,
            "frames_processed": 0,
            "source_fps": 0.0,
            "processing_fps": 0.0,
            "display_latency_ms": None,
            "reconnects": 0,
            "runtime_config": LIVE_CAMERA_RUNTIME_MANAGER.get_camera_runtime_status(cam_id),
            "zone_summary": _build_live_camera_zone_summary(cam_id),
        }
    resp = jsonify({"status": status_payload})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/live-camera/stream")
def live_camera_mjpeg():
    if not staff_is_authenticated():
        return jsonify({"error": "Cần phiên Admin để xem video trực tiếp."}), 403
    with LIVE_CAMERA_LOCK:
        bound_stream = LIVE_CAMERA_STREAM
    if bound_stream is None or bound_stream.is_stopped_or_failed():
        return jsonify({"error": "Chưa có luồng camera trực tiếp đang hoạt động."}), 404

    def generate():
        last_seq = -1
        while True:
            if LIVE_CAMERA_STREAM is not bound_stream or bound_stream.is_stopped_or_failed():
                break
            seq, frame = bound_stream.latest_jpeg_with_seq()
            if frame is not None and seq != last_seq:
                last_seq = seq
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Cache-Control: no-cache\r\n"
                    b"\r\n" + frame + b"\r\n"
                )
            time.sleep(0.03)

    resp = Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


@app.route("/api/admin/overview")
def admin_overview_api():
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xem thông tin quản trị."}), 403
    return jsonify({"overview": get_admin_overview(), "violations": get_admin_violations(100, include_demo=False)})


@app.route("/api/admin/violations", methods=["GET"])
def admin_list_violations_api():
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được truy xuất danh sách hồ sơ vi phạm."}), 403
    try:
        limit = int(request.args.get("limit", "100"))
        offset = int(request.args.get("offset", "0"))
    except ValueError:
        return jsonify({"error": "limit và offset phải là số nguyên."}), 400
    include_demo = request.args.get("include_demo", "1").strip().lower() not in {"0", "false", "no"}
    include_evidence_check = request.args.get("include_evidence_check", "0").strip().lower() in {"1", "true", "yes"}
    try:
        items = VIOLATION_RECORD_SERVICE.query_admin_violations(
            plate=request.args.get("plate"),
            camera_id=request.args.get("camera_id"),
            status=request.args.get("status"),
            start_time=request.args.get("start_time"),
            end_time=request.args.get("end_time"),
            include_demo=include_demo,
            include_evidence_check=include_evidence_check,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"violations": items, "count": len(items)})


@app.route("/api/admin/violations/<int:violation_id>", methods=["GET"])
def admin_get_violation_api(violation_id: int):
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xem chi tiết hồ sơ vi phạm."}), 403
    item = VIOLATION_RECORD_SERVICE.get_violation_by_id(violation_id, include_evidence_check=True)
    if item is None:
        return jsonify({"error": "Không tìm thấy hồ sơ."}), 404
    return jsonify({"violation": item})


@app.route("/api/admin/violations/<int:violation_id>/evidence", methods=["GET"])
def admin_get_violation_evidence_api(violation_id: int):
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xem bằng chứng hồ sơ vi phạm."}), 403
    evidence = VIOLATION_RECORD_SERVICE.get_violation_evidence(violation_id)
    if evidence is None:
        return jsonify({"error": "Không tìm thấy hồ sơ."}), 404
    return jsonify({"evidence": evidence})


def _load_pdf_font(size: int, bold: bool = False):
    if ImageFont is None:
        return None
    candidates = (
        ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
        if bold
        else ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _resolve_evidence_file_path(raw_path: Any) -> Path | None:
    if not raw_path or not isinstance(raw_path, str):
        return None
    cleaned = raw_path.strip().replace("\\", "/")
    if not cleaned:
        return None
    p = Path(cleaned)
    if p.is_file():
        return p
    parts = [part for part in cleaned.lstrip("/").split("/") if part and part != "."]
    if not parts or any(part == ".." or ":" in part for part in parts):
        return None
    for base in (BASE_DIR, OUTPUT_DIR, UPLOAD_DIR):
        root = base.resolve()
        cand = root.joinpath(*parts).resolve()
        allowed_roots = [root]
        if parts[0] == "evidence" and base == OUTPUT_DIR:
            ev_link = OUTPUT_DIR / "evidence"
            if ev_link.is_symlink() or ev_link.is_dir():
                allowed_roots.append(ev_link.resolve())
        if any(cand == ar or ar in cand.parents for ar in allowed_roots) and cand.is_file():
            return cand
    return None


def _render_violation_report_pdf(violation: dict[str, Any]) -> bytes:
    """Render a real A4 Unicode Vietnamese PDF violation record with embedded evidence images."""
    import io

    if Image is None or ImageDraw is None:
        raise RuntimeError("Pillow không khả dụng để xuất PDF.")

    page_w, page_h = 1240, 1754  # A4 at 150 DPI
    page = Image.new("RGB", (page_w, page_h), (255, 255, 255))
    draw = ImageDraw.Draw(page)
    font_title = _load_pdf_font(30, bold=True)
    font_sub = _load_pdf_font(18, bold=True)
    font_body = _load_pdf_font(17, bold=False)
    font_small = _load_pdf_font(14, bold=False)

    # Header band
    draw.rectangle([(0, 0), (page_w, 130)], fill=(20, 43, 80))
    draw.text((50, 28), "BIÊN BẢN GHI NHẬN VI PHẠM VƯỢT ĐÈN ĐỎ (DỰ THẢO)", fill=(255, 255, 255), font=font_title)
    draw.text((50, 76), "Hệ thống giám sát & nhận dạng phương tiện vượt đèn đỏ (AI Traffic System)", fill=(228, 189, 103), font=font_body)

    # Mandatory disclaimer box
    draw.rectangle([(50, 150), (page_w - 50, 215)], fill=(255, 245, 218), outline=(203, 152, 47), width=2)
    draw.text(
        (68, 172),
        "LƯU Ý: Đây là bản ghi nhận / dự thảo phục vụ xác minh nghiệp vụ, không thay thế biên bản xử phạt chính thức.",
        fill=(140, 36, 44),
        font=font_sub,
    )

    meta = violation.get("metadata") if isinstance(violation.get("metadata"), dict) else {}
    ev_code = violation.get("demo_event_code") or f"EVT-{violation.get('id', '—')}"
    ts_cross = violation.get("crossing_timestamp_seconds") or violation.get("source_timestamp_seconds")
    ts_cross_str = f"{float(ts_cross):.3f}s" if ts_cross is not None else "—"
    plate_val = str(violation.get("plate") or "UNKNOWN").strip() or "UNKNOWN"
    sig_state = str(violation.get("signal_state_at_crossing") or violation.get("light_state") or "RED").upper()
    v_status = str(violation.get("verification_status") or violation.get("status") or "pending")

    rows = [
        ("Mã sự kiện:", str(ev_code), "Trạng thái xác minh:", v_status),
        ("Thời gian ghi nhận:", str(violation.get("violation_time") or "—"), "Timestamp crossing:", ts_cross_str),
        ("Camera / Nguồn:", str(violation.get("camera_id") or meta.get("camera_id") or "—"), "Trạng thái đèn:", sig_state),
        ("Địa điểm:", str(violation.get("location") or "Chưa cập nhật"), "Loại phương tiện:", str(violation.get("vehicle_type") or "—")),
        ("Hành vi ghi nhận:", str(violation.get("reason") or "Vượt đèn đỏ"), "Biển số nhận diện:", plate_val),
    ]

    y = 240
    draw.text((50, y), "I. THÔNG TIN SỰ KIỆN VI PHẠM", fill=(20, 43, 80), font=font_sub)
    y += 34
    for l1, v1, l2, v2 in rows:
        draw.rectangle([(50, y), (page_w - 50, y + 44)], outline=(220, 228, 238), width=1)
        draw.text((64, y + 11), f"{l1} {v1}", fill=(24, 38, 57), font=font_body)
        draw.text((640, y + 11), f"{l2} {v2}", fill=(24, 38, 57), font=font_body)
        y += 44

    y += 28
    draw.text((50, y), "II. BẰNG CHỨNG HÌNH ẢNH GHI NHẬN", fill=(20, 43, 80), font=font_sub)
    y += 36

    orig_path = violation.get("original_frame_path") or meta.get("original_frame_path")
    evidence_cards = [
        ("1. Ảnh toàn cảnh gốc (Original Frame)", orig_path),
        ("2. Ảnh đã chú thích (Annotated Frame)", violation.get("evidence_path")),
        ("3. Ảnh crop phương tiện (Vehicle Crop)", violation.get("vehicle_crop_path")),
        ("4. Ảnh crop biển số (Plate Crop)", violation.get("plate_crop_path")),
    ]
    box_w, box_h = 550, 430
    positions = [(50, y), (640, y), (50, y + box_h + 24), (640, y + box_h + 24)]
    for (label, raw_p), (bx, by) in zip(evidence_cards, positions):
        draw.rectangle([(bx, by), (bx + box_w, by + box_h)], fill=(248, 250, 252), outline=(200, 212, 226), width=2)
        draw.text((bx + 14, by + 10), label, fill=(20, 43, 80), font=font_small)
        resolved = _resolve_evidence_file_path(raw_p)
        if resolved is not None:
            try:
                with Image.open(resolved) as src_img:
                    rgb = src_img.convert("RGB")
                    rgb.thumbnail((box_w - 24, box_h - 52))
                    px = bx + (box_w - rgb.width) // 2
                    py = by + 38 + ((box_h - 48) - rgb.height) // 2
                    page.paste(rgb, (px, py))
            except Exception:
                draw.text((bx + 20, by + box_h // 2), "Không đọc được tệp ảnh bằng chứng", fill=(156, 36, 44), font=font_small)
        else:
            draw.text((bx + 20, by + box_h // 2), "Chưa có tệp ảnh bằng chứng", fill=(100, 116, 139), font=font_small)

    # Footer
    footer_y = page_h - 70
    draw.line([(50, footer_y - 12), (page_w - 50, footer_y - 12)], fill=(200, 212, 226), width=1)
    draw.text(
        (50, footer_y),
        f"Xuất tự động lúc {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} — Bản dự thảo xác minh, không thay thế quyết định/biên bản xử phạt hành chính.",
        fill=(98, 113, 136),
        font=font_small,
    )

    buf = io.BytesIO()
    page.save(buf, format="PDF", resolution=150.0)
    return buf.getvalue()


@app.route("/api/admin/violations/<int:violation_id>/report.pdf", methods=["GET"])
def admin_violation_report_pdf_api(violation_id: int):
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xuất biên bản PDF."}), 403
    item = VIOLATION_RECORD_SERVICE.get_violation_by_id(violation_id, include_evidence_check=True)
    if item is None:
        return jsonify({"error": "Không tìm thấy hồ sơ."}), 404
    pdf_bytes = _render_violation_report_pdf(item)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="bien_ban_vi_pham_{violation_id}.pdf"'},
    )


@app.route("/api/admin/violations/reconcile", methods=["POST"])
def admin_reconcile_violations_api():
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được đối soát hồ sơ và bằng chứng."}), 403
    payload = request.get_json(silent=True) or {}
    cleanup_tmp = bool(payload.get("cleanup_tmp_files", True))
    summary = VIOLATION_RECORD_SERVICE.reconcile_evidence(cleanup_tmp_files=cleanup_tmp)
    return jsonify({"ok": True, "reconciliation": summary})


@app.route("/api/admin/violations/<int:violation_id>/review", methods=["POST"])
def admin_review_violation(violation_id: int):
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xác minh hồ sơ."}), 403
    payload = request.get_json(silent=True) or {}
    status = str(payload.get("status") or "").strip().lower()
    try:
        updated = VIOLATION_RECORD_SERVICE.update_violation_status(violation_id, status)
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "status": updated["status"], "updated_at": updated["updated_at"]})


@app.route("/api/admin/violations/<int:violation_id>", methods=["DELETE"])
def admin_delete_violation(violation_id: int):
    if not admin_is_authenticated():
        return jsonify({"error": "Chỉ Admin mới được xóa hồ sơ."}), 403
    try:
        result = VIOLATION_RECORD_SERVICE.delete_violation(violation_id)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify({"ok": True, "deleted_files": result["deleted_files"]})


@app.route("/admin")
def admin_dashboard():
    if "admin_username" in session and not admin_is_authenticated():
        session.clear()
        return jsonify({"error": "Phiên đăng nhập không có quyền truy cập Admin."}), 403
    if not admin_is_authenticated():
        return redirect(url_for("index", admin_login="required"))
    return index()


@app.route("/favicon.ico")
def favicon_no_content():
    return ("", 204)


@app.route("/", methods=["GET", "POST"])
def index():
    staff_authenticated = admin_is_authenticated()
    employee_code = session.get("employee_code", "") if staff_authenticated else ""
    admin_view = request.path == "/admin" and staff_authenticated
    auth_error = bool(request.args.get("auth_error") == "1" and not staff_authenticated)
    open_admin_login = bool(
        (request.args.get("admin_login") == "required" or auth_error)
        and not staff_authenticated
    )
    show_admin_login = not staff_authenticated

    source_url = request.args.get("source_url") or None
    result_url = request.args.get("result_url") or None
    stats = {}
    error = None

    if request.method == "POST":
        if not admin_is_authenticated():
            return jsonify({"error": "Chỉ Admin mới được upload và chạy phân tích."}), 403
        if LIVE_CAMERA_STREAM is not None:
            error = "Đang giám sát camera trực tiếp; dừng nguồn camera trước khi chạy upload để không trộn ByteTrack."
        uploaded = request.files.get("source_file")
        if error:
            pass
        elif uploaded is None or uploaded.filename == "":
            error = "Vui lòng chọn tệp ảnh hoặc video để xử lý."
        else:
            safe_name = f"{uuid.uuid4().hex}_{Path(uploaded.filename).name}"
            source_path = UPLOAD_DIR / safe_name
            uploaded.save(source_path)
            try:
                conf_a = float(request.form.get("conf_a", "0.35"))
                conf_b = float(request.form.get("conf_b", "0.25"))
                imgsz_a = int(request.form.get("imgsz_a", "640"))
                imgsz_b = int(request.form.get("imgsz_b", "640"))
                mode = request.form.get("mode", "analysis")
                if mode == "monitoring" and not staff_is_authenticated():
                    raise PermissionError("Cần xác thực cán bộ để chạy chế độ giám sát nghiệp vụ.")
                ext = source_path.suffix.lower()
                validate_media_file(source_path, uploaded.mimetype)

                if ext in IMAGE_EXTENSIONS:
                    result_name = f"{source_path.stem}_result.png"
                    result_path = OUTPUT_DIR / result_name
                    stats = process_image(source_path, result_path, conf_a, conf_b, imgsz_a, imgsz_b)
                elif ext in VIDEO_EXTENSIONS:
                    result_name = f"{source_path.stem}_result.mp4"
                    result_path = OUTPUT_DIR / result_name
                    stats = process_video(
                        source_path,
                        result_path,
                        conf_a,
                        conf_b,
                        imgsz_a,
                        imgsz_b,
                        session_id=uuid.uuid4().hex,
                        persist_events=mode == "monitoring",
                        source_mode="upload",
                    )
                else:
                    raise ValueError("Định dạng tệp không được hỗ trợ. Chỉ chấp nhận ảnh hoặc video.")

                source_url = f"/uploads/{source_path.name}"
                result_url = f"/results/{result_path.name}"
            except Exception as exc:  # noqa: BLE001
                error = str(exc)

    return render_template(
        "index.html",
        source_url=source_url,
        result_url=result_url,
        stats=stats,
        error=error,
        gpu_status=get_gpu_status(),
        model_status={
            "a": MODEL_A_PATH.exists(),
            "b": MODEL_B_PATH.exists(),
            "c": MODEL_C_PATH.exists(),
            "d": bool(MODEL_D_PATH and MODEL_D_PATH.exists()),
            "core_ready": MODEL_CONFIG.three_models_ready,
            "optional_stop_line_ready": MODEL_CONFIG.stop_line_model_ready,
        },
        device_label=get_runtime_device(),
        staff_authenticated=staff_authenticated,
        employee_code=employee_code,
        admin_view=admin_view,
        show_admin_login=show_admin_login,
        open_admin_login=open_admin_login,
        auth_error=auth_error,
        camera_zone=get_camera_zone("CAM-01"),
    )


if __name__ == "__main__":
    if demo_mode_enabled():
        ensure_demo_profiles()
    app.run(host="0.0.0.0", port=5000, debug=False)
