import type { NextConfig } from "next";

const backend = (process.env.CITEBASE_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

const config: NextConfig = {
  devIndicators: false,
  async rewrites() {
    return [
      { source: "/api/sessions", destination: `${backend}/sessions` },
      {
        source: "/api/sessions/:sessionId/questions",
        destination: `${backend}/sessions/:sessionId/questions`,
      },
    ];
  },
};

export default config;
