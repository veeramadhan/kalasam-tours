"use client";

import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { DemoButton, useFeedback } from "@/components/ui/feedback";

const preferenceKey = "tradepilot_demo_risk";
const fields = [
  { name: "capital", label: "Starting virtual capital (₹)", min: 1000 },
  { name: "tradeRisk", label: "Max planned risk / trade (₹)", min: 1 },
  { name: "dailyLoss", label: "Daily loss threshold (₹)", min: 1 },
  { name: "maxTrades", label: "Max trades / day", min: 1 },
] as const;
const schema = z.object({
  capital: z.number().min(1000),
  tradeRisk: z.number().min(1),
  dailyLoss: z.number().min(1),
  maxTrades: z.number().int().min(1),
}).refine(({ capital, tradeRisk, dailyLoss }) => tradeRisk <= capital && dailyLoss <= capital);
type Preferences = z.infer<typeof schema>;

export function RiskSettings() {
  const notify = useFeedback();
  const { register, handleSubmit, reset } = useForm<Preferences>({
    defaultValues: { capital: 10000, tradeRisk: 100, dailyLoss: 200, maxTrades: 3 },
  });

  useEffect(() => {
    try {
      const stored: unknown = JSON.parse(localStorage.getItem(preferenceKey) ?? "null");
      const candidate = Array.isArray(stored) && stored.length === fields.length
        ? Object.fromEntries(fields.map(({ name }, index) => [name, stored[index]]))
        : stored;
      const parsed = schema.safeParse(candidate);
      if (parsed.success) reset(parsed.data);
    } catch {
      // Browser storage may be unavailable or contain malformed data.
    }
  }, [reset]);

  function save(values: Preferences) {
    const parsed = schema.safeParse(values);
    if (!parsed.success) {
      notify("Use positive values, a whole number of trades, and risk limits within virtual capital.");
      return;
    }
    try {
      localStorage.setItem(preferenceKey, JSON.stringify(parsed.data));
      notify("Demo preferences saved in this browser.");
    } catch {
      notify("Browser storage is unavailable. Preferences could not be saved.");
    }
  }

  return (
    <>
      <p className="section-intro">Set browser-local demo preferences. Server-side risk enforcement is planned for the paper engine.</p>
      <div className="feature-grid">
        <section className="card feature-card">
          <h2>Risk Limits</h2>
          <form onSubmit={handleSubmit(save)}>
            {fields.map(({ name, label, min }) => (
              <div className="field" key={name}>
                <label htmlFor={name}>{label}</label>
                <input id={name} type="number" min={min} step={name === "maxTrades" ? 1 : "0.01"}
                  required {...register(name, { valueAsNumber: true })} />
              </div>
            ))}
            <button className="action" type="submit">Save demo preferences</button>
          </form>
        </section>
        <section className="card feature-card">
          <h2>System Safety</h2>
          <div className="list-lines">
            <div>Execution mode <span>PAPER ONLY</span></div>
            <div>Upstox feed <span>NOT CONNECTED</span></div>
            <div>Agent <span>NOT RUNNING</span></div>
            <div>Overnight positions <span>DISABLED</span></div>
          </div>
          <DemoButton className="chip danger full-action" message="The demo has no running trading agent.">Emergency stop</DemoButton>
        </section>
      </div>
    </>
  );
}
