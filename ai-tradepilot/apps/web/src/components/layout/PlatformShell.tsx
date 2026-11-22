"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { FeedbackProvider } from "@/components/ui/feedback";
import { Header } from "./Header";
import { Sidebar } from "./Sidebar";
import { navigation } from "./navigation";

export function PlatformShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const route = navigation.flatMap(({ items }) => items).find(({ slug }) => pathname === `/${slug}`);
  return (
    <FeedbackProvider>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="desktop-sidebar"><Sidebar pathname={pathname} /></aside>
      <main id="main-content" tabIndex={-1}>
        <Header key={pathname} pathname={pathname} title={route?.title ?? route?.label ?? "TradePilot AI"} />
        {children}
        <footer className="note">Demo environment · Illustrative market data and research examples</footer>
      </main>
    </FeedbackProvider>
  );
}
