import type { ReactNode } from "react";

export function TableScroll({ label, children }: { label: string; children: ReactNode }) {
  return <div className="overflow-x-auto" role="region" tabIndex={0} aria-label={label}>{children}</div>;
}
