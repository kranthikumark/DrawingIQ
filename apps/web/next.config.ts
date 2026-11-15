import type { NextConfig } from "next";

// Hosted (Vercel): the browser calls /api/... on this site and Next forwards it to the backend at
// API_ORIGIN (e.g. the tunnel to the Mac). The session cookie is then first-party to this site.
// Local development: NEXT_PUBLIC_API_URL is unset and the browser calls http://localhost:8000.
const apiOrigin = process.env.API_ORIGIN?.replace(/\/$/, "");

const nextConfig: NextConfig = {
  // standalone output is for the Docker image; Vercel builds its own
  output: process.env.VERCEL ? undefined : "standalone",
  async rewrites() {
    return apiOrigin ? [{ source: "/api/:path*", destination: `${apiOrigin}/:path*` }] : [];
  },
};
export default nextConfig;
