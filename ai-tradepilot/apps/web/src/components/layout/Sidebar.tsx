import Link from "next/link";
import { Activity } from "lucide-react";
import { navigation } from "./navigation";

export function Sidebar({ pathname, onNavigate }: { pathname: string; onNavigate?: () => void }) {
  return (
    <>
      <Link className="brand" href="/dashboard" onClick={onNavigate}>
        <i><Activity size={22} aria-hidden="true" /></i>
        <div>TradePilot <span>AI</span><small>INTELLIGENCE TERMINAL</small></div>
      </Link>
      <nav aria-label="Platform">
        {navigation.map(({ label, items }) => (
          <div key={label}>
            <div className="nav-label">{label}</div>
            {items.map(({ slug, label, icon: Icon }) => {
              const href = `/${slug}`;
              const active = pathname === href;
              return (
                <Link key={slug} href={href} onClick={onNavigate} aria-current={active ? "page" : undefined}
                  className={active ? "nav-item active" : "nav-item"}>
                  <Icon aria-hidden="true" />{label}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>
      <div className="side-bottom">
        <b><span aria-hidden="true">●</span> Paper environment</b>
        <p>Workspace for simulated trades and index options research.</p>
        <div className="metric-note">Broker data <b>Upstox or offline</b></div>
      </div>
    </>
  );
}
