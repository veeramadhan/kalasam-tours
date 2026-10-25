"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

const navigation = [
  { label: "Journeys", href: "/journeys", sectionId: "journeys" },
  {
    label: "Temple Circuits",
    href: "/temple-circuits",
    sectionId: "circuits",
  },
  {
    label: "Destinations",
    href: "/destinations",
    sectionId: "destinations",
  },
  { label: "Ceremonies", href: "/ceremonies", sectionId: "ceremonies" },
  {
    label: "Senior Care",
    href: "/senior-assistance",
    sectionId: "senior",
  },
  { label: "Travel Partners", href: "/partners", sectionId: "partners" },
];

export function Header() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);

  function handleNavigation(
    event: React.MouseEvent<HTMLAnchorElement>,
    sectionId: string,
  ) {
    setOpen(false);

    if (pathname !== "/") {
      return;
    }

    const section = document.getElementById(sectionId);

    if (!section) {
      return;
    }

    event.preventDefault();
    section.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  useEffect(() => {
    if (pathname !== "/") {
      return;
    }

    const hero = document.getElementById("top");

    if (!hero || !("IntersectionObserver" in window)) {
      return;
    }

    const observer = new IntersectionObserver(
      ([entry]) => setScrolled(!entry.isIntersecting),
      { threshold: 0.05 },
    );

    observer.observe(hero);
    return () => observer.disconnect();
  }, [pathname]);

  return (
    <header
      className="site-header"
      data-scrolled={scrolled || pathname !== "/"}
      data-menu-open={open}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          setOpen(false);
        }
      }}
    >
      <div className="container nav-inner">
        <Link className="brand" href="/" onClick={() => setOpen(false)}>
          <span className="brand-mark" aria-hidden="true">
            𑁍
          </span>
          <span>KALASAM</span>
        </Link>

        <nav className="desktop-nav" aria-label="Main navigation">
          {navigation.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              onClick={(event) => handleNavigation(event, item.sectionId)}
            >
              {item.label}
            </Link>
          ))}
        </nav>

        <Link
          className="nav-cta"
          href="/contact"
          onClick={(event) => handleNavigation(event, "plan")}
        >
          Plan My Journey
        </Link>

        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          className="menu-toggle"
          aria-label={open ? "Close navigation menu" : "Open navigation menu"}
          aria-expanded={open}
          aria-controls="mobile-navigation"
        >
          {open ? (
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="m6 6 12 12M18 6 6 18" stroke="currentColor" strokeWidth="1.7" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M4 7h16M4 12h16M4 17h16" stroke="currentColor" strokeWidth="1.7" />
            </svg>
          )}
        </button>
      </div>

      {open && (
        <nav
          id="mobile-navigation"
          className="mobile-nav"
          aria-label="Mobile navigation"
        >
          {navigation.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              onClick={(event) => handleNavigation(event, item.sectionId)}
            >
              {item.label}
            </Link>
          ))}
          <Link
            className="mobile-cta"
            href="/contact"
            onClick={(event) => handleNavigation(event, "plan")}
          >
            Plan My Journey
          </Link>
        </nav>
      )}
    </header>
  );
}
