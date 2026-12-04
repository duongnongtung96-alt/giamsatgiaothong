"""Build static Cloudflare Pages frontend bundle from templates/index.html.

Zero-dependency standalone builder (does NOT import app.py, torch, ultralytics, or cv2)
so it runs cleanly both locally AND inside Cloudflare Pages' default build environment.

Outputs to `cloudflare_pages_dist/`:
- `index.html`        (public lookup, AI analysis, guide, admin login modal)
- `admin/index.html`  (admin dashboard, live camera, ROI editor — guarded via /api/auth/status)
- `config.js`         (centralized API config; defaults to same-origin Pages Functions proxy)
- `static/*`          (static assets such as demo-illustration.svg)
- `_headers`          (Cloudflare Pages security & cache headers)
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "templates" / "index.html"
DIST_DIR = ROOT / "cloudflare_pages_dist"

_URL_MAP = {
    "index": "/",
    "admin_dashboard": "/admin",
    "staff_login": "/api/login",
    "staff_logout": "/api/logout",
}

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


def _url_for(endpoint: str, **_kwargs: Any) -> str:
    if endpoint not in _URL_MAP:
        raise KeyError(f"Unknown template url_for endpoint: {endpoint!r}")
    return _URL_MAP[endpoint]


def _render_with_stdlib_fallback(template_text: str, ctx: dict[str, Any]) -> str:
    """Pure-stdlib Jinja2 subset renderer for templates/index.html when Jinja2 is unavailable."""
    token_re = re.compile(r"\{%\s*(if\s+[^%]+?|elif\s+[^%]+?|else|endif)\s*%\}")

    def eval_cond(expr: str) -> bool:
        parts = [p.strip() for p in expr.split(" and ")]
        for part in parts:
            if part.startswith("not "):
                if bool(ctx.get(part[4:].strip(), False)):
                    return False
            else:
                if not bool(ctx.get(part, False)):
                    return False
        return True

    def process_blocks(src: str) -> str:
        out: list[str] = []
        # stack entries: (parent_active, branch_active, any_branch_taken)
        stack: list[tuple[bool, bool, bool]] = []
        pos = 0
        for m in token_re.finditer(src):
            active = all(b for _, b, _ in stack)
            if active:
                out.append(src[pos : m.start()])
            pos = m.end()
            tag = m.group(1).strip()
            if tag.startswith("if "):
                cond = eval_cond(tag[3:])
                taken = active and cond
                stack.append((active, taken, taken))
            elif tag.startswith("elif "):
                parent_active, _, any_taken = stack.pop()
                cond = eval_cond(tag[5:])
                taken = parent_active and (not any_taken) and cond
                stack.append((parent_active, taken, any_taken or taken))
            elif tag == "else":
                parent_active, _, any_taken = stack.pop()
                taken = parent_active and (not any_taken)
                stack.append((parent_active, taken, True))
            elif tag == "endif":
                stack.pop()
        if all(b for _, b, _ in stack):
            out.append(src[pos:])
        return "".join(out)

    rendered = process_blocks(template_text)

    # Replace {{ ... }} expressions used in templates/index.html
    def replace_expr(match: re.Match[str]) -> str:
        expr = match.group(1).strip()
        m_url = re.fullmatch(r"url_for\(\s*['\"]([A-Za-z0-9_]+)['\"]\s*\)", expr)
        if m_url:
            return _url_for(m_url.group(1))
        m_tern = re.fullmatch(r"['\"]([^'\"]*)['\"]\s+if\s+([A-Za-z0-9_]+)\s+else\s+['\"]([^'\"]*)['\"]", expr)
        if m_tern:
            return m_tern.group(1) if ctx.get(m_tern.group(2)) else m_tern.group(3)
        if expr in ctx:
            return str(ctx[expr])
        raise RuntimeError(f"Unsupported Jinja expression in stdlib fallback: {{{{ {expr} }}}}")

    return re.sub(r"\{\{(.*?)\}\}", replace_expr, rendered)


def _render_template_standalone(template_text: str, ctx: dict[str, Any]) -> str:
    try:
        from jinja2 import Environment

        env = Environment(autoescape=True)
        env.globals["url_for"] = _url_for
        return env.from_string(template_text).render(**ctx)
    except ImportError:
        return _render_with_stdlib_fallback(template_text, ctx)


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
    template_text = TEMPLATE_PATH.read_text(encoding="utf-8")

    public_html = _render_template_standalone(
        template_text,
        {
            "staff_authenticated": False,
            "employee_code": "",
            "admin_view": False,
            "show_admin_login": True,
            "open_admin_login": False,
            "auth_error": False,
        },
    )
    admin_html = _render_template_standalone(
        template_text,
        {
            "staff_authenticated": True,
            "employee_code": "Admin",
            "admin_view": True,
            "show_admin_login": False,
            "open_admin_login": False,
            "auth_error": False,
        },
    )

    public_html = _inject_before_main_script(public_html, _PUBLIC_HYDRATE_SNIPPET)
    admin_html = _inject_before_main_script(admin_html, _ADMIN_GUARD_SNIPPET)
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

    (output_dir / "config.js").write_text(
        "// Centralized frontend runtime config for Cloudflare Pages.\n"
        "// Leave apiBaseUrl empty to use same-origin Pages Functions (/api/*, /uploads/*, /results/*).\n"
        "window.__TRAFFIC_AI_CONFIG__ = {\n"
        "  apiBaseUrl: \"\",\n"
        "  deploymentMode: \"cloudflare_pages\"\n"
        "};\n",
        encoding="utf-8",
    )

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
