"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { PaperProvider } from "@/features/paper-trading/PaperContext";
import { FeedbackProvider } from "@/components/ui/feedback";
import { Header } from "./Header";
import { Sidebar } from "./Sidebar";
import { navigation } from "./navigation";

export function PlatformShell({ children, csrfToken, apiReady }: {
  children: ReactNode;
  csrfToken: string;
  apiReady: boolean;
}) {
  const pathname = usePathname();
  const route = navigation.flatMap(({ items }) => items).find(({ slug }) => pathname === `/${slug}`);
  return (
    <PaperProvider csrf={csrfToken}><FeedbackProvider>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="desktop-sidebar"><Sidebar pathname={pathname} /></aside>
      <main id="main-content" tabIndex={-1}>
        <Header key={pathname} pathname={pathname} title={route?.title ?? route?.label ?? "TradePilot AI"}
          csrfToken={csrfToken} apiReady={apiReady} />
        {children}
        <footer className="note">Paper trading · Simulated fills only</footer>
      </main>
    </FeedbackProvider></PaperProvider>
  );
}
