import { NextResponse, type NextRequest } from "next/server";

// Quick check before rendering: pages that need an account redirect to /login when
// there is no session cookie. The API still verifies the session on every request.
export function proxy(request: NextRequest) {
  if (!request.cookies.has("stageai_session")) {
    const url = new URL("/login", request.url);
    url.searchParams.set("next", request.nextUrl.pathname);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/new", "/rooms/:path*"],
};
