import type { NextConfig } from "next";
import { buildId } from "./build-id.mjs";

const config: NextConfig = {
  generateBuildId: async () => buildId(),
  basePath: "/app/workbench",
  output: "export",
  trailingSlash: true,
  poweredByHeader: false,
  devIndicators: false,
};
export default config;
