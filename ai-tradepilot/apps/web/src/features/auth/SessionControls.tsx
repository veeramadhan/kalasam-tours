"use client";

import { useState } from "react";
import { ApiError, browserApi } from "@/lib/api-client";
import { useFeedback } from "@/components/ui/feedback";

export function SessionControls({ csrfToken }: { csrfToken: string }) {
  const [pending, setPending] = useState(false);
  const notify = useFeedback();

  async function signOut() {
    setPending(true);
    try {
      await browserApi.logout(csrfToken);
      window.location.replace("/login");
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        window.location.replace("/login");
        return;
      }
      notify(error instanceof ApiError ? error.message : "Sign-out failed. Try again.");
      setPending(false);
    }
  }

  return <button className="chip" type="button" onClick={signOut} disabled={pending}>
    {pending ? "Signing out…" : "Sign out"}
  </button>;
}
