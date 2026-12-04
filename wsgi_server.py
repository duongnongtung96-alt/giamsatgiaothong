"""Production WSGI entrypoint for serving the Flask Traffic AI app via Waitress.

Architecture:
    Cloudflare -> Cloudflare Tunnel (cloudflared) -> Waitress (127.0.0.1:5000) -> Flask -> YOLO -> SQLite

Design notes:
- Single process with bounded thread pool (default 8 threads) so YOLO-A/B/C/D models,
  INFERENCE_LOCK, JOB_STATUS, and LIVE_CAMERA_STREAM stay single-instance and never duplicate.
- Wraps Flask's WSGI callable with ProxyFix so HTTPS/host headers forwarded by
  Cloudflare Tunnel are honored without modifying business logic in app.py.
- Does not expose 0.0.0.0 by default; binds strictly to loopback 127.0.0.1:5000.
"""

from __future__ import annotations

import logging
import os

from waitress import serve
from werkzeug.middleware.proxy_fix import ProxyFix

import app as traffic_app


def build_wsgi_app():
    """Return the Flask WSGI app wrapped with ProxyFix for reverse-proxy deployments."""
    flask_app = traffic_app.app
    if not isinstance(flask_app.wsgi_app, ProxyFix):
        flask_app.wsgi_app = ProxyFix(
            flask_app.wsgi_app,
            x_for=1,
            x_proto=1,
            x_host=1,
            x_prefix=1,
        )
    return flask_app


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("TRAFFIC_AI_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    logger = logging.getLogger("wsgi_server")

    host = os.environ.get("TRAFFIC_AI_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.environ.get("TRAFFIC_AI_PORT", "5000"))
    threads = max(4, int(os.environ.get("TRAFFIC_AI_THREADS", "8")))
    channel_timeout = max(30, int(os.environ.get("TRAFFIC_AI_CHANNEL_TIMEOUT", "120")))
    preload = os.environ.get("TRAFFIC_AI_PRELOAD_MODELS", "1").strip().lower() not in {"0", "false", "no"}

    if not os.environ.get("TRAFFIC_AI_SECRET_KEY"):
        logger.warning(
            "TRAFFIC_AI_SECRET_KEY chưa được đặt qua biến môi trường; phiên đăng nhập sẽ hết hạn khi khởi động lại server."
        )
    if not traffic_app.app.config.get("SESSION_COOKIE_SECURE"):
        logger.warning(
            "SESSION_COOKIE_SECURE=False (đặt TRAFFIC_AI_COOKIE_SECURE=1 khi chạy HTTPS qua Cloudflare Tunnel)."
        )

    traffic_app.initialize_evidence_db()
    if preload:
        loaded = traffic_app.load_models()
        logger.info(
            "Preloaded single-instance models: core_ready=%s stop_line_ready=%s device=%s",
            loaded.core_ready,
            loaded.optional_stop_line_ready,
            loaded.device,
        )

    wsgi_app = build_wsgi_app()
    max_body = int(traffic_app.app.config.get("MAX_CONTENT_LENGTH") or (512 * 1024 * 1024))
    logger.info(
        "Starting Waitress WSGI server on http://%s:%d (threads=%d, channel_timeout=%ds, db=%s)",
        host,
        port,
        threads,
        channel_timeout,
        traffic_app.DB_PATH,
    )
    serve(
        wsgi_app,
        host=host,
        port=port,
        threads=threads,
        channel_timeout=channel_timeout,
        max_request_body_size=max_body,
        cleanup_interval=30,
        ident="traffic-ai-wsgi",
    )


if __name__ == "__main__":
    main()
