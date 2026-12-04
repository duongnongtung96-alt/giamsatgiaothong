"""Build static Cloudflare Pages frontend bundle from Flask templates/index.html.

Outputs to `cloudflare_pages_dist/`:
- `index.html`        (public lookup, AI analysis, guide, admin login modal)
- `admin/index.html`  (admin dashboard, live camera, ROI editor — guarded via /api/auth/status)
- `config.js`         (centralized API config; defaults to same-origin Pages Functions proxy)
- `static/*`          (static assets such as demo-illustration.svg)
- `_headers`          (Cloudflare Pages security & cache headers)

Zero changes to Flask SSR behavior, YOLO models, SQLite DB, or local Waitress runtime.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DIST_DIR = ROOT / "cloudflare_pages_dist"

_CONFIG_SCRIPT_TAG = '<script src="/config.js"></script>\n'

_PUBLIC_HYDRATE_SNIPPET = """<script>
(() => {
  const params = new URLSearchParams(window.location.search);
  if (params.get('admin_login') === 'required') {
    document.body.dataset.adminLogin = '1';
  }
  if (params.get('auth_error') === '1') {
    document.body.dataset.authError = '1';
    document.body.dataset.adminLogin = '1';
  }
  fetch('/api/auth/status', { credentials: 'same-origin', cache: 'no-store' })
    .then(r => (r.ok ? r.json() : null))
    .then(st => {
      if (!st || !st.authenticated) return;
      const tabs = document.querySelector('.nav-tabs');
      if (!tabs || document.getElementById('adminDashboardLink')) return;
      const spacer = document.createElement('span');
      spacer.className = 'nav-spacer';
      spacer.setAttribute('aria-hidden', 'true');
      const adminLink = document.createElement('a');
      adminLink.className = 'nav-link nav-admin';
      adminLink.id = 'adminDashboardLink';
      adminLink.href = '/admin';
      adminLink.textContent = 'Hồ sơ vi phạm (' + (st.username || 'Admin') + ')';
      const logoutLink = document.createElement('a');
      logoutLink.className = 'nav-link';
      logoutLink.id = 'navLogoutLink';
      logoutLink.href = '/api/logout';
      logoutLink.textContent = 'Đăng xuất';
      tabs.append(spacer, adminLink, logoutLink);
      const officerBtn = document.getElementById('officerLogin');
      if (officerBtn) officerBtn.hidden = true;
    })
    .catch(() => {});
})();
</script>
"""

_ADMIN_GUARD_SNIPPET = """<script>
(() => {
  fetch('/api/auth/status', { credentials: 'same-origin', cache: 'no-store' })
    .then(r => (r.ok ? r.json() : { authenticated: false }))
    .then(st => {
      if (!st || !st.authenticated) {
        window.location.replace('/?admin_login=required');
        return;
      }
      const note = document.querySelector('#admin .admin-session .mini-note');
      if (note && st.username) {
        note.textContent = 'Tài khoản: ' + st.username + ' · Quản lý & xác minh hồ sơ vi phạm';
      }
    })
    .catch(() => {
      window.location.replace('/?admin_login=required');
    });
})();
</script>
"""


def _inject_before_main_script(html: str, snippet: str) -> str:
    marker = "<script>\n(() => {"
    if marker not in html:
        marker = "<script>"
    idx = html.rfind(marker)
    if idx < 0:
        raise RuntimeError("Could not locate main <script> block in rendered HTML.")
    return html[:idx] + _CONFIG_SCRIPT_TAG + snippet + html[idx:]


def _assert_clean_static_html(html: str, label: str) -> None:
    for forbidden in ("{{", "{%", "127.0.0.1", "localhost", "trycloudflare.com"):
        if forbidden in html:
            raise RuntimeError(f"Static build check failed ({label}): found forbidden token {forbidden!r}")


def build_cloudflare_pages(output_dir: Path = DIST_DIR) -> dict[str, int]:
    # Isolate env so importing app never touches production DB or folders during static build
    with tempfile.TemporaryDirectory(prefix="cf_pages_build_") as td:
        td_path = Path(td)
        prev_env = {k: os.environ.get(k) for k in ("TRAFFIC_AI_DB_PATH", "TRAFFIC_AI_UPLOAD_DIR", "TRAFFIC_AI_OUTPUT_DIR")}
        os.environ["TRAFFIC_AI_DB_PATH"] = str(td_path / "build_noop.db")
        os.environ["TRAFFIC_AI_UPLOAD_DIR"] = str(td_path / "uploads")
        os.environ["TRAFFIC_AI_OUTPUT_DIR"] = str(td_path / "outputs")
        try:
            import app as traffic_app
            from flask import render_template

            common_ctx = dict(
                source_url=None,
                result_url=None,
                stats={},
                error=None,
                gpu_status={"available": False},
                model_status={"a": True, "b": True, "c": True, "d": True, "core_ready": True, "optional_stop_line_ready": True},
                device_label="backend",
                camera_zone={},
            )

            with traffic_app.app.test_request_context("/"):
                public_html = render_template(
                    "index.html",
                    staff_authenticated=False,
                    employee_code="",
                    admin_view=False,
                    show_admin_login=True,
                    open_admin_login=False,
                    auth_error=False,
                    **common_ctx,
                )

            with traffic_app.app.test_request_context("/admin"):
                admin_html = render_template(
                    "index.html",
                    staff_authenticated=True,
                    employee_code="Admin",
                    admin_view=True,
                    show_admin_login=False,
                    open_admin_login=False,
                    auth_error=False,
                    **common_ctx,
                )
        finally:
            for k, v in prev_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    public_html = _inject_before_main_script(public_html, _PUBLIC_HYDRATE_SNIPPET)
    admin_html = _inject_before_main_script(admin_html, _ADMIN_GUARD_SNIPPET)
    # Normalize any relative form action to /api/login
    public_html = re.sub(r'action="[^"]*/api/login"', 'action="/api/login"', public_html)
    admin_html = re.sub(r'action="[^"]*/api/login"', 'action="/api/login"', admin_html)

    _assert_clean_static_html(public_html, "index.html")
    _assert_clean_static_html(admin_html, "admin/index.html")

    if output_dir.exists():
        shutil.rmtree(output_dir)
    (output_dir / "admin").mkdir(parents=True, exist_ok=True)
    (output_dir / "static").mkdir(parents=True, exist_ok=True)

    (output_dir / "index.html").write_text(public_html, encoding="utf-8")
    (output_dir / "admin" / "index.html").write_text(admin_html, encoding="utf-8")

    # Centralized frontend API config (empty apiBaseUrl => same-origin Cloudflare Pages Functions proxy)
    (output_dir / "config.js").write_text(
        "// Centralized frontend runtime config for Cloudflare Pages.\n"
        "// Leave apiBaseUrl empty to use same-origin Pages Functions (/api/*, /uploads/*, /results/*).\n"
        "window.__TRAFFIC_AI_CONFIG__ = {\n"
        "  apiBaseUrl: \"\",\n"
        "  deploymentMode: \"cloudflare_pages\"\n"
        "};\n",
        encoding="utf-8",
    )

    # Security & caching headers for Cloudflare Pages
    (output_dir / "_headers").write_text(
        "/*\n"
        "  X-Content-Type-Options: nosniff\n"
        "  X-Frame-Options: SAMEORIGIN\n"
        "  Referrer-Policy: strict-origin-when-cross-origin\n\n"
        "/admin/*\n"
        "  Cache-Control: no-store\n\n"
        "/config.js\n"
        "  Cache-Control: no-cache\n",
        encoding="utf-8",
    )

    static_src = ROOT / "static"
    copied_static = 0
    if static_src.is_dir():
        for item in static_src.rglob("*"):
            if item.is_file():
                rel = item.relative_to(static_src)
                dest = output_dir / "static" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)
                copied_static += 1

    return {
        "index_bytes": (output_dir / "index.html").stat().st_size,
        "admin_bytes": (output_dir / "admin" / "index.html").stat().st_size,
        "static_files": copied_static,
    }


if __name__ == "__main__":
    summary = build_cloudflare_pages()
    print(f"Cloudflare Pages build OK -> {DIST_DIR}: {summary}")
