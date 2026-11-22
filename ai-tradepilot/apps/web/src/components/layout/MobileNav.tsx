"use client";

import { useRef } from "react";
import { Menu, X } from "lucide-react";
import { Sidebar } from "./Sidebar";

export function MobileNav({ pathname }: { pathname: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button type="button" className="mobile-menu" aria-haspopup="dialog"
        onClick={() => dialog.current?.showModal()}>
        <Menu size={16} aria-hidden="true" /> Menu
      </button>
      <dialog ref={dialog} className="mobile-drawer" aria-label="Platform menu"
        onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}>
        <div className="drawer-inner">
          <button type="button" className="drawer-close chip" aria-label="Close menu"
            onClick={() => dialog.current?.close()}><X size={16} /></button>
          <Sidebar pathname={pathname} onNavigate={() => dialog.current?.close()} />
        </div>
      </dialog>
    </>
  );
}
