import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  ...(process.platform !== "win32" || process.env.NEXT_OUTPUT_STANDALONE === "true"
    ? { output: "standalone" }
    : {}),
};

export default nextConfig;
