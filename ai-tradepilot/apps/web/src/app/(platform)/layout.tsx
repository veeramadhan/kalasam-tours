import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { PlatformShell } from "@/components/layout/PlatformShell";
import { ApiError } from "@/lib/api-client";
import { serverApi } from "@/lib/server-api";

export default async function PlatformLayout({ children }: { children: ReactNode }) {
  const api = serverApi();
  const [session, health] = await Promise.allSettled([
    api.then((client) => client.session()), api.then((client) => client.ready()),
  ]);
  if (session.status === "rejected") {
    if (session.reason instanceof ApiError && session.reason.status === 401) redirect("/login");
    return (
      <main className="login-page">
        <section className="card login-card">
          <h1 className="heading">Workspace unavailable</h1>
          <p className="section-intro">The API could not verify your session. Try again shortly.</p>
        </section>
      </main>
    );
  }

  return (
    <PlatformShell csrfToken={session.value.csrf_token} apiReady={health.status === "fulfilled"}>
      {children}
    </PlatformShell>
  );
}
