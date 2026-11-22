import { BrainCircuit, CandlestickChart, ChartNoAxesCombined, ClipboardList, FlaskConical, LayoutDashboard, List, Settings, Sparkles, Wallet } from "lucide-react";

export const navigation = [
  { label: "Workspace", items: [
    { slug: "dashboard", label: "Overview", title: "Market Overview", icon: LayoutDashboard },
    { slug: "market-intelligence", label: "Market Intelligence", icon: CandlestickChart },
    { slug: "ai-signals", label: "AI Signals", icon: Sparkles },
    { slug: "options-chain", label: "Options Chain", icon: List },
    { slug: "strategy-lab", label: "Strategy Lab", icon: FlaskConical },
    { slug: "ai-analyst", label: "AI Analyst", icon: BrainCircuit },
  ] },
  { label: "Trading", items: [
    { slug: "paper-trading", label: "Paper Trades", icon: Wallet },
    { slug: "performance", label: "Performance", title: "Performance Analytics", icon: ChartNoAxesCombined },
    { slug: "trade-journal", label: "Trade Journal", icon: ClipboardList },
  ] },
  { label: "System", items: [
    { slug: "risk-settings", label: "Risk Settings", icon: Settings },
  ] },
];
