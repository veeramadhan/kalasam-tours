import "server-only";

export function apiUpstream() {
  const configured = process.env.TRADEPILOT_API_ORIGIN;
  const hosted = process.env.VERCEL === "1";
  const origin = new URL(configured || (hosted ? "" : "http://127.0.0.1:8000"));
  if (
    origin.origin !== (configured || "http://127.0.0.1:8000") ||
    (origin.protocol !== "https:" &&
      (origin.protocol !== "http:" || hosted || !["127.0.0.1", "localhost", "[::1]"].includes(origin.hostname)))
  ) {
    throw new Error("Invalid API origin configuration.");
  }
  const bypass = process.env.TRADEPILOT_API_VERCEL_BYPASS;
  return {
    origin: origin.origin,
    headers: bypass ? { "x-vercel-protection-bypass": bypass } : undefined,
  };
}
