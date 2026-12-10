import type { NextConfig } from "next";
import { buildId } from "./build-id.mjs";

const config: NextConfig = {
  // Use the installed compiler API for deterministic checks in restricted runners.
  experimental: { useTypeScriptCli: false },
  generateBuildId: async () => buildId(),
  basePath: "/app/workbench",
  output: "export",
  trailingSlash: true,
  poweredByHeader: false,
  devIndicators: false,
};
export default config;
