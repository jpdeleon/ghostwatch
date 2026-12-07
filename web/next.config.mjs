/** @type {import('next').NextConfig} */
const nextConfig = {
  // Fully static export — no Node server, no backend at request time.
  // The Python pipeline bakes real data into public/data/*; Vercel serves out/.
  output: "export",
  // Project sites on GitHub Pages live under /<repo>; empty for Vercel / root hosts.
  basePath: process.env.NEXT_PUBLIC_BASE_PATH || "",
  images: {
    unoptimized: true,
  },
  trailingSlash: true,
};

export default nextConfig;
