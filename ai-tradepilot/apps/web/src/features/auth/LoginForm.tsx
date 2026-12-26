"use client";

import { useState, type FormEvent } from "react";
import { Activity } from "lucide-react";
import { ApiError, browserApi } from "@/lib/api-client";

export function LoginForm() {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = new FormData(event.currentTarget);
    setPending(true);
    setError("");
    try {
      await browserApi.login(String(form.get("username")), String(form.get("password")));
      window.location.replace("/dashboard");
    } catch (error) {
      setError(error instanceof ApiError ? error.message : "Sign-in failed. Try again.");
      setPending(false);
    }
  }

  return (
    <section className="card login-card">
      <div className="brand">
        <i><Activity size={22} aria-hidden="true" /></i>
        <div>TradePilot <span>AI</span><small>INTELLIGENCE TERMINAL</small></div>
      </div>
      <h1 className="heading">Sign in</h1>
      <p className="section-intro">Access your private paper workspace.</p>
      <form method="post" onSubmit={submit}>
        <div className="field">
          <label htmlFor="username">Username</label>
          <input id="username" name="username" autoComplete="username" required maxLength={64} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" name="password" type="password" autoComplete="current-password"
            required maxLength={256} />
        </div>
        {error && <p role="alert" className="negative">{error}</p>}
        <button className="action full-action" type="submit" disabled={pending}>
          {pending ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </section>
  );
}
