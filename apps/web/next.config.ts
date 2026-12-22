import type { NextConfig } from "next";

const isDesktopExport = process.env.JOBN_DESKTOP_EXPORT === "1";

const nextConfig: NextConfig = isDesktopExport
  ? {
      output: "export",
      trailingSlash: true,
    }
  : {
      output: "standalone",
    };

export default nextConfig;
