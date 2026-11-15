import { NextResponse, type NextRequest } from "next/server";

// Without a session cookie, every page goes to the sign-in page. The API checks the cookie itself;
// this only saves a round trip to a page that would be refused.
export function middleware(req: NextRequest) {
  if (req.cookies.has("diq_session")) return NextResponse.next();
  const url = req.nextUrl.clone();
  url.pathname = "/login";
  url.search = `?next=${encodeURIComponent(req.nextUrl.pathname + req.nextUrl.search)}`;
  return NextResponse.redirect(url);
}

export const config = {
  // not /api: those requests go to the backend, which checks the session itself
  matcher: ["/((?!login|api/|_next/|favicon|.*\\.(?:png|svg|ico|jpg|webp)$).*)"],
};
