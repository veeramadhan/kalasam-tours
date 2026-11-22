import { Clock3 } from "lucide-react";
import { MobileNav } from "./MobileNav";

export function Header({ pathname, title }: { pathname: string; title: string }) {
  return (
    <header className="top">
      <div>
        <MobileNav pathname={pathname} />
        <div className="eyebrow">Your Quant Command Center</div>
        <h1 className="heading">{title}</h1>
        <div className="sub">AI-assisted research · Indian index options · Paper environment</div>
      </div>
      <div className="actions">
        <div className="pill"><span className="dot" aria-hidden="true" /> PAPER MODE</div>
        <div className="pill market-status"><Clock3 size={13} aria-hidden="true" /> Market data · Demo</div>
        <div className="avatar" aria-label="TradePilot">TP</div>
      </div>
    </header>
  );
}
