/**
 * Docker builds export static HTML/JS to out/, served by nginx; nginx forwards
 * /api to the gateway. Vercel (or SOCIAL_INBOX_SERVER=1) builds the standalone
 * Next.js API route instead. Set NEXT_PUBLIC_API_URL for the gateway in local dev.
 */
const hosted = process.env.VERCEL === "1" || process.env.SOCIAL_INBOX_SERVER === "1";

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: hosted ? undefined : "export",
  trailingSlash: true,
  skipTrailingSlashRedirect: hosted,
  images: { unoptimized: true },
  reactStrictMode: true,
  env: { NEXT_PUBLIC_SOCIAL_INBOX_SERVER: hosted ? "true" : "false" },
  ...(hosted ? { experimental: { cpus: 2 } } : {}),
};
export default nextConfig;
