const basePath = (process.env.NEXT_PUBLIC_BASE_PATH || "").replace(/\/+$/, "");
const config = {
  devIndicators: false,
  output: "standalone",
  ...(basePath ? { basePath } : {}),
} as const;
export default config;
