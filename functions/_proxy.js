/**
 * Shared same-origin reverse proxy for Cloudflare Pages Functions.
 *
 * Routes `/api/*`, `/uploads/*`, and `/results/*` on `giamsatgiaothong.pages.dev`
 * to the configured Python AI Inference Backend (`env.BACKEND_ORIGIN`) without
 * hardcoding any tunnel URL, localhost address, or secret in frontend code.
 */

const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
]);

function normalizeBackendOrigin(raw) {
  const value = String(raw || "").trim().replace(/\/+$/, "");
  if (!value) return null;
  try {
    const parsed = new URL(value);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
      return null;
    }
    return parsed.origin;
  } catch {
    return null;
  }
}

export async function proxyToBackend(context) {
  const { request, env } = context;
  const backendOrigin = normalizeBackendOrigin(env && env.BACKEND_ORIGIN);

  if (!backendOrigin) {
    return new Response(
      JSON.stringify({
        error:
          "Chưa cấu hình biến môi trường BACKEND_ORIGIN trên Cloudflare Pages. " +
          "Vui lòng gắn địa chỉ URL máy chủ AI backend (Modal / Flask AI) vào biến BACKEND_ORIGIN trong Cloudflare Pages → Settings → Environment Variables.",
        code: "backend_origin_not_configured",
      }),
      {
        status: 503,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "no-store",
        },
      }
    );
  }

  const incomingUrl = new URL(request.url);
  const targetUrl = new URL(incomingUrl.pathname + incomingUrl.search, backendOrigin);

  const forwardHeaders = new Headers();
  for (const [key, value] of request.headers.entries()) {
    if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
      forwardHeaders.set(key, value);
    }
  }
  forwardHeaders.set("X-Forwarded-Host", incomingUrl.host);
  forwardHeaders.set("X-Forwarded-Proto", incomingUrl.protocol.replace(":", ""));

  const method = request.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD";

  try {
    const upstream = await fetch(targetUrl.toString(), {
      method,
      headers: forwardHeaders,
      body: hasBody ? request.body : undefined,
      redirect: "manual",
    });

    const responseHeaders = new Headers();
    for (const [key, value] of upstream.headers.entries()) {
      const lower = key.toLowerCase();
      if (HOP_BY_HOP_HEADERS.has(lower)) continue;
      if (lower === "set-cookie") continue;
      responseHeaders.set(key, value);
    }

    // Preserve multiple Set-Cookie headers cleanly for Flask session cookies
    if (typeof upstream.headers.getSetCookie === "function") {
      for (const cookie of upstream.headers.getSetCookie()) {
        responseHeaders.append("Set-Cookie", cookie);
      }
    } else {
      const singleCookie = upstream.headers.get("set-cookie");
      if (singleCookie) {
        responseHeaders.append("Set-Cookie", singleCookie);
      }
    }

    // Rewrite absolute Location redirects pointing at backendOrigin back to same-origin path
    const location = responseHeaders.get("Location");
    if (location && location.startsWith(backendOrigin)) {
      responseHeaders.set("Location", location.slice(backendOrigin.length) || "/");
    }

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    });
  } catch (err) {
    return new Response(
      JSON.stringify({
        error: "Không thể kết nối tới máy chủ AI backend. Vui lòng kiểm tra dịch vụ AI backend và cấu hình BACKEND_ORIGIN.",
        code: "backend_unreachable",
      }),
      {
        status: 502,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "no-store",
        },
      }
    );
  }
}
