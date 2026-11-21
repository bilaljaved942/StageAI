import { NextResponse, type NextRequest } from "next/server";

const API_URL = process.env.STAGEAI_API_URL ?? "http://127.0.0.1:8000";

export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;

  // /api/* -> the Python API. Done here (not only in next.config rewrites) so we can add a
  // header: free tunnels like ngrok show a "browser warning" page instead of the API
  // response when the request looks like it came from a browser, unless this header is set.
  if (pathname.startsWith("/api/")) {
    const headers = new Headers(request.headers);
    headers.set("ngrok-skip-browser-warning", "1");
    return NextResponse.rewrite(new URL(`${pathname}${search}`, API_URL), { request: { headers } });
  }

  // Quick check before rendering: pages that need an account redirect to /login when
  // there is no session cookie. The API still verifies the session on every request.
  if (!request.cookies.has("stageai_session")) {
    const url = new URL("/login", request.url);
    url.searchParams.set("next", pathname);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/api/:path*", "/new", "/rooms/:path*"],
};
