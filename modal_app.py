"""Modal WSGI deployment adapter for the Traffic AI Flask backend.

Design guarantees:
- Does NOT modify AI pipeline, checkpoints, class mappings, violation logic, or DB schema.
- Packages ONLY runtime-required files (app.py, source/, templates/, static/, models/yoloA-C,
  optional models/yoloD, and verify_modal_env.py) — never the full repository.
- Pins max_containers=1 so single-writer SQLite and in-RAM JOB_STATUS remain consistent.
- Mounts a persistent Modal Volume at /mnt/traffic-ai-data with subdirectories:
    /mnt/traffic-ai-data/database/
    /mnt/traffic-ai-data/uploads/
    /mnt/traffic-ai-data/web_outputs/
    /mnt/traffic-ai-data/evidence/  (linked from web_outputs/evidence)
- Never overwrites an existing database and never commits the Volume mid-write.
- Never hardcodes secrets; reads TRAFFIC_AI_SECRET_KEY from a user-created Modal Secret.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import signal
import sqlite3
import sys
import threading
import time
from pathlib import Path

import modal

LOCAL_ROOT = Path(__file__).resolve().parent
MODAL_ENV = os.environ.get("TRAFFIC_AI_MODAL_ENV", "staging").strip().lower() or "staging"
APP_NAME = os.environ.get(
    "TRAFFIC_AI_MODAL_APP_NAME",
    f"giamsatgiaothong-backend-{MODAL_ENV}",
).strip()
VOLUME_NAME = os.environ.get(
    "TRAFFIC_AI_MODAL_VOLUME_NAME",
    f"traffic-ai-{MODAL_ENV}-data",
).strip()
SECRET_NAME = os.environ.get(
    "TRAFFIC_AI_MODAL_SECRET_NAME",
    "traffic-ai-secrets",
).strip()
MAX_INPUTS = max(1, int(os.environ.get("TRAFFIC_AI_MODAL_MAX_INPUTS", "1")))

MOUNT_PATH = "/mnt/traffic-ai-data"
DB_DIR = f"{MOUNT_PATH}/database"
UPLOAD_DIR = f"{MOUNT_PATH}/uploads"
OUTPUT_DIR = f"{MOUNT_PATH}/web_outputs"
EVIDENCE_DIR = f"{MOUNT_PATH}/evidence"
DB_FILE = f"{DB_DIR}/traffic_evidence.db"

app = modal.App(APP_NAME)

# Persistent Modal Volume (created explicitly beforehand via `modal volume create <name>`).
data_volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=False)

# User-created Modal Secret containing TRAFFIC_AI_SECRET_KEY (never created automatically by code).
app_secret = modal.Secret.from_name(SECRET_NAME)


def _build_image() -> modal.Image:
    """Build minimal Linux GPU image matching local Python 3.11 + Ultralytics 8.4.208 CBAM."""
    img = (
        modal.Image.debian_slim(python_version="3.11")
        .apt_install(
            "ffmpeg",
            "tesseract-ocr",
            "tesseract-ocr-eng",
            "fonts-dejavu-core",
            "libgl1",
            "libglib2.0-0",
            "libsm6",
            "libxext6",
            "libxrender1",
        )
        .pip_install_from_requirements(str(LOCAL_ROOT / "modal_requirements.txt"))
        .add_local_file(str(LOCAL_ROOT / "app.py"), remote_path="/app/app.py")
        .add_local_dir(
            str(LOCAL_ROOT / "source"),
            remote_path="/app/source",
            ignore=["__pycache__", "*.pyc"],
        )
        .add_local_dir(str(LOCAL_ROOT / "templates"), remote_path="/app/templates")
        .add_local_dir(str(LOCAL_ROOT / "static"), remote_path="/app/static")
        .add_local_file(
            str(LOCAL_ROOT / "scripts" / "verify_modal_env.py"),
            remote_path="/app/scripts/verify_modal_env.py",
        )
        .add_local_file(
            str(LOCAL_ROOT / "models" / "yoloA" / "best.pt"),
            remote_path="/app/models/yoloA/best.pt",
        )
        .add_local_file(
            str(LOCAL_ROOT / "models" / "yoloB" / "best.pt"),
            remote_path="/app/models/yoloB/best.pt",
        )
        .add_local_file(
            str(LOCAL_ROOT / "models" / "yoloC" / "best.pt"),
            remote_path="/app/models/yoloC/best.pt",
        )
    )

    # Optional YOLO-D stop-line segmentation model (never fails build/startup if absent).
    yolo_d_weights = LOCAL_ROOT / "models" / "yoloD" / "best.pt"
    yolo_d_arch = LOCAL_ROOT / "models" / "yoloD" / "yolo11n-seg-cbam.yaml"
    if yolo_d_weights.is_file():
        img = img.add_local_file(
            str(yolo_d_weights),
            remote_path="/app/models/yoloD/best.pt",
        )
    if yolo_d_arch.is_file():
        img = img.add_local_file(
            str(yolo_d_arch),
            remote_path="/app/models/yoloD/yolo11n-seg-cbam.yaml",
        )
    return img


image = _build_image()


def _prepare_storage_layout() -> None:
    """Ensure Modal Volume folders exist without overwriting any existing SQLite database."""
    for directory in (DB_DIR, UPLOAD_DIR, OUTPUT_DIR, EVIDENCE_DIR, "/tmp/traffic_ai_tmp"):
        Path(directory).mkdir(parents=True, exist_ok=True)

    # Link /mnt/traffic-ai-data/web_outputs/evidence -> /mnt/traffic-ai-data/evidence
    # so app.py's OUTPUT_DIR/evidence writes directly to the dedicated evidence directory.
    nested_evidence = Path(OUTPUT_DIR) / "evidence"
    if not nested_evidence.exists() and not nested_evidence.is_symlink():
        nested_evidence.symlink_to(EVIDENCE_DIR)


@app.function(
    image=image,
    gpu="T4",
    cpu=4.0,
    memory=16384,
    timeout=600,
    scaledown_window=300,
    max_containers=1,  # Strict single-writer guard for SQLite + in-RAM JOB_STATUS
    volumes={MOUNT_PATH: data_volume},
    secrets=[app_secret],
    env={
        "TRAFFIC_AI_DB_PATH": DB_FILE,
        "TRAFFIC_AI_UPLOAD_DIR": UPLOAD_DIR,
        "TRAFFIC_AI_OUTPUT_DIR": OUTPUT_DIR,
        "TRAFFIC_AI_TMP_DIR": "/tmp/traffic_ai_tmp",
        "TRAFFIC_AI_FONT": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "TRAFFIC_AI_COOKIE_SECURE": "1",
        "TRAFFIC_AI_COOKIE_SAMESITE": "Lax",
        "TRAFFIC_AI_CORS_ORIGINS": "https://giamsatgiaothong.pages.dev",
        "TRAFFIC_AI_MAX_UPLOAD_MB": "100",
        "TRAFFIC_AI_MODEL_MODE": "three_models",
        "PYTHONUNBUFFERED": "1",
    },
)
@modal.concurrent(max_inputs=MAX_INPUTS)
@modal.wsgi_app()
def flask_backend():
    """Serve the existing Flask Traffic AI app with ProxyFix, startup validation, and safe Volume commits."""
    logging.basicConfig(
        level=os.environ.get("TRAFFIC_AI_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    logger = logging.getLogger("modal_app")

    if "/app" not in sys.path:
        sys.path.insert(0, "/app")
    os.chdir("/app")

    # Reload Modal Volume ONCE on clean startup before opening SQLite (fail-fast on failure).
    try:
        data_volume.reload()
    except Exception as exc:  # noqa: BLE001
        logger.error("Modal Volume startup reload FAILED; aborting startup to prevent stale data: %s", exc)
        raise RuntimeError(f"Modal Volume startup reload failed ({VOLUME_NAME}): {exc}") from exc

    _prepare_storage_layout()

    # Fail-fast if the SQLite database has not been uploaded to the Modal Volume yet.
    # Never allow initialize_evidence_db() to silently create an empty replacement database.
    db_file_path = Path(DB_FILE)
    if not db_file_path.is_file() or db_file_path.stat().st_size == 0:
        msg = (
            f"Missing required SQLite database on Modal Volume at '{DB_FILE}'. "
            f"Refusing to create an empty database. Upload a verified backup first: "
            f"modal volume put {VOLUME_NAME} <backup.db> /database/traffic_evidence.db"
        )
        logger.error(msg)
        raise FileNotFoundError(msg)

    # Import Flask app ONLY after storage env vars, Volume reload, and DB presence are verified.
    import app as traffic_app
    from flask import jsonify, request
    from werkzeug.middleware.proxy_fix import ProxyFix

    flask_app = traffic_app.app
    if not isinstance(flask_app.wsgi_app, ProxyFix):
        flask_app.wsgi_app = ProxyFix(
            flask_app.wsgi_app,
            x_for=1,
            x_proto=1,
            x_host=1,
            x_prefix=1,
        )

    # Startup validation: DB schema + integrity + journal mode + preload single-instance models.
    traffic_app.initialize_evidence_db()
    with sqlite3.connect(DB_FILE, timeout=30.0) as con:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        journal_mode = str(con.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        if str(integrity).lower() != "ok":
            raise RuntimeError(f"SQLite integrity_check failed on Modal Volume: {integrity}")
        if journal_mode == "wal":
            logger.warning("SQLite journal_mode is WAL on Modal Volume; switching to DELETE for single-writer safety.")
            con.execute("PRAGMA journal_mode=DELETE")

    loaded = traffic_app.load_models()
    if not loaded.core_ready:
        raise RuntimeError("Core AI models (YOLO-A/B/C) failed to load on Modal.")

    logger.info(
        "Modal startup ready: env=%s max_inputs=%d core_ready=%s optional_stop_line_ready=%s device=%s db=%s",
        MODAL_ENV,
        MAX_INPUTS,
        loaded.core_ready,
        loaded.optional_stop_line_ready,
        loaded.device,
        DB_FILE,
    )

    commit_lock = threading.Lock()
    commit_needed = threading.Event()
    shutting_down = threading.Event()
    committed_job_states: dict[str, tuple[str, str]] = {}
    committed_jobs_lock = threading.Lock()
    mutating_methods = {"POST", "PUT", "PATCH", "DELETE"}
    async_job_suffixes = ("/api/upload", "/confirm-geometry", "/geometry/confirm")
    terminal_job_statuses = {"done", "needs_confirmation", "error", "cancelled"}

    def _snapshot_uncommitted_terminal_jobs() -> dict[str, tuple[str, str]]:
        """Return terminal jobs whose outputs/DB writes have not yet been durably committed."""
        pending: dict[str, tuple[str, str]] = {}
        with traffic_app.JOB_STATUS_LOCK:
            items = list(traffic_app.JOB_STATUS.items())
        with committed_jobs_lock:
            for jid, info in items:
                if not isinstance(info, dict):
                    continue
                status = str(info.get("status") or "")
                if status in terminal_job_statuses:
                    sig = (status, str(info.get("result_filename") or ""))
                    if committed_job_states.get(jid) != sig:
                        pending[jid] = sig
        return pending

    def _do_volume_commit(reason: str, pending_jobs: dict[str, tuple[str, str]] | None = None) -> None:
        """Commit Modal Volume strictly while holding INFERENCE_LOCK + commit_lock."""
        with commit_lock:
            with traffic_app.INFERENCE_LOCK:
                data_volume.commit()
        if pending_jobs:
            with committed_jobs_lock:
                committed_job_states.update(pending_jobs)
        logger.debug("Modal Volume committed safely (%s).", reason)

    def _volume_commit_worker() -> None:
        """Background committer: flushes deferred writes & completed jobs until shutdown."""
        while not shutting_down.is_set():
            commit_needed.wait(timeout=2.0)
            if shutting_down.is_set():
                break
            pending_jobs = _snapshot_uncommitted_terminal_jobs()
            if pending_jobs:
                commit_needed.set()
            if not commit_needed.is_set():
                continue
            # Clear BEFORE committing so any concurrent write arriving mid-commit triggers another pass.
            commit_needed.clear()
            try:
                _do_volume_commit("deferred/background", pending_jobs=pending_jobs)
            except Exception as exc:  # noqa: BLE001
                logger.error("Deferred Modal Volume commit failed (will retry): %s", exc)
                commit_needed.set()

    commit_worker = threading.Thread(
        target=_volume_commit_worker,
        name="modal-volume-committer",
        daemon=True,
    )
    commit_worker.start()

    def _graceful_shutdown(reason: str, max_wait_seconds: float = 20.0) -> None:
        """Stop accepting new write/upload work, wait for in-flight commit, and flush dirty data safely."""
        if shutting_down.is_set():
            return
        shutting_down.set()
        commit_needed.set()
        logger.info("Modal graceful shutdown started (%s); waiting up to %.1fs.", reason, max_wait_seconds)

        deadline = time.monotonic() + max_wait_seconds
        commit_worker.join(timeout=min(5.0, max_wait_seconds))

        pending_jobs = _snapshot_uncommitted_terminal_jobs()
        has_dirty = commit_needed.is_set() or bool(pending_jobs)
        if not has_dirty:
            logger.info("Modal graceful shutdown complete (%s): no dirty Volume data.", reason)
            return

        # Never commit while an inference/background thread still owns INFERENCE_LOCK.
        acquired_inference = False
        while time.monotonic() < deadline:
            if traffic_app.INFERENCE_LOCK.acquire(blocking=False):
                acquired_inference = True
                break
            time.sleep(0.25)

        if not acquired_inference:
            logger.error(
                "Modal graceful shutdown (%s): INFERENCE_LOCK still held after %.1fs; "
                "skipping final Volume commit to avoid committing mid-write DB/evidence.",
                reason,
                max_wait_seconds,
            )
            return

        try:
            with commit_lock:
                data_volume.commit()
            if pending_jobs:
                with committed_jobs_lock:
                    committed_job_states.update(pending_jobs)
            commit_needed.clear()
            logger.info("Modal graceful shutdown final Volume commit succeeded (%s).", reason)
        except Exception as exc:  # noqa: BLE001
            logger.error("Modal graceful shutdown final Volume commit FAILED (%s): %s", reason, exc)
        finally:
            traffic_app.INFERENCE_LOCK.release()

    atexit.register(_graceful_shutdown, "atexit")
    if hasattr(signal, "SIGTERM"):
        prev_sigterm = signal.getsignal(signal.SIGTERM)

        def _handle_sigterm(signum, frame):
            _graceful_shutdown("SIGTERM")
            if callable(prev_sigterm):
                prev_sigterm(signum, frame)
            elif prev_sigterm == signal.SIG_DFL:
                signal.signal(signum, signal.SIG_DFL)
                os.kill(os.getpid(), signum)

        try:
            signal.signal(signal.SIGTERM, _handle_sigterm)
        except ValueError:
            # signal.signal only works on main thread; atexit still guards shutdown.
            pass

    @flask_app.before_request
    def _reject_new_writes_during_shutdown():
        if shutting_down.is_set() and request.method in mutating_methods:
            return jsonify(
                {
                    "error": "Máy chủ đang tắt an toàn để bảo toàn dữ liệu, vui lòng thử lại sau giây lát.",
                    "code": "server_shutting_down",
                }
            ), 503
        return None

    if "modal_health_check" not in flask_app.view_functions:
        @flask_app.route("/api/health", methods=["GET"], endpoint="modal_health_check")
        def _modal_health():
            models_state = traffic_app.load_models()
            return jsonify(
                {
                    "ok": bool(models_state.core_ready) and not shutting_down.is_set(),
                    "environment": MODAL_ENV,
                    "max_inputs": MAX_INPUTS,
                    "shutting_down": shutting_down.is_set(),
                    "core_ready": models_state.core_ready,
                    "optional_stop_line_ready": models_state.optional_stop_line_ready,
                    "stop_line_status": models_state.stop_line_status,
                    "device": models_state.device,
                    "storage_ready": Path(DB_FILE).is_file(),
                }
            ), 200

    @flask_app.after_request
    def _commit_volume_after_write(response):
        # Durable-done gate: never report a job as "done" before its outputs/DB are committed to Volume.
        if (
            request.method == "GET"
            and request.path.startswith("/api/jobs/")
            and response.status_code == 200
            and response.is_json
        ):
            jid = request.path.removeprefix("/api/jobs/").strip("/")
            if jid and "/" not in jid:
                payload = response.get_json(silent=True)
                if isinstance(payload, dict) and payload.get("status") == "done":
                    sig = ("done", str(payload.get("result_filename") or ""))
                    with committed_jobs_lock:
                        already_committed = committed_job_states.get(jid) == sig
                    if not already_committed:
                        committed_now = False
                        if traffic_app.INFERENCE_LOCK.acquire(blocking=False):
                            try:
                                with commit_lock:
                                    data_volume.commit()
                                with committed_jobs_lock:
                                    committed_job_states[jid] = sig
                                committed_now = True
                            except Exception as exc:  # noqa: BLE001
                                logger.error(
                                    "Job %s durable Volume commit failed before reporting done: %s",
                                    jid,
                                    exc,
                                )
                                commit_needed.set()
                            finally:
                                traffic_app.INFERENCE_LOCK.release()
                        else:
                            commit_needed.set()
                        if not committed_now:
                            payload["status"] = "processing"
                            payload["progress"] = 99
                            payload["message"] = "Đang đồng bộ dữ liệu bền vững lên lưu trữ..."
                            response.set_data(json.dumps(payload, ensure_ascii=False))
                            return response

        if request.method in mutating_methods and 200 <= response.status_code < 400:
            is_async_launcher = any(request.path.endswith(suffix) for suffix in async_job_suffixes)
            if is_async_launcher:
                # Never block async upload/confirm HTTP response waiting for INFERENCE_LOCK.
                commit_needed.set()
            elif traffic_app.INFERENCE_LOCK.acquire(blocking=False):
                try:
                    with commit_lock:
                        data_volume.commit()
                    logger.debug("Modal Volume committed synchronously (%s %s).", request.method, request.path)
                except Exception as exc:  # noqa: BLE001
                    logger.error("Sync Modal Volume commit failed; scheduling retry: %s", exc)
                    commit_needed.set()
                finally:
                    traffic_app.INFERENCE_LOCK.release()
            else:
                # Inference thread currently owns INFERENCE_LOCK; defer commit safely without dropping.
                commit_needed.set()
        return response

    # Initial commit of newly created directory layout (safe before serving traffic).
    _do_volume_commit("startup")
    return flask_app
