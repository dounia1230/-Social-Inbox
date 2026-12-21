/**
 * Static export: `npm run build` writes plain HTML/JS to out/, served by nginx
 * (frontend/Dockerfile). nginx forwards /api to the api-gateway, so the app and
 * the API share one origin (no CORS, and the real-time stream works).
 * In development (`npm run dev`), set NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
 */
/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  reactStrictMode: true,
};
export default nextConfig;
