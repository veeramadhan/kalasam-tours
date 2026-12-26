import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { ApiError, createApi } from "./api-client";
import { apiUpstream } from "./api-upstream";

export async function serverApi() {
  const jar = await cookies();
  const cookie = jar.get("__Host-tradepilot_session") ?? jar.get("tradepilot_session");
  const upstream = apiUpstream();
  return createApi(
    upstream.origin,
    cookie ? `${cookie.name}=${encodeURIComponent(cookie.value)}` : undefined,
    upstream.headers,
  );
}

export async function paperAccount() {
  try {
    return await (await serverApi()).summary();
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) redirect("/login");
    return null;
  }
}
