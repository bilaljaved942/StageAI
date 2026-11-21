"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useAuth } from "./AuthProvider";

export function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2.5">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <path d="M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z" strokeLinejoin="round" />
        </svg>
      </span>
      <span className="font-serif text-xl font-semibold tracking-tight">StageAI</span>
    </Link>
  );
}

const GridIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden>
    <rect x="3.5" y="3.5" width="7" height="7" rx="1.5" />
    <rect x="13.5" y="3.5" width="7" height="7" rx="1.5" />
    <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" />
    <rect x="13.5" y="13.5" width="7" height="7" rx="1.5" />
  </svg>
);

const PlusIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

export function Header() {
  const { user, loading, logout } = useAuth();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);

  // close the account menu on outside click, Escape, or navigation
  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (menu.current && !menu.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("click", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("click", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  const onRooms = pathname.startsWith("/rooms");
  const onNew = pathname === "/new";

  return (
    <header className="sticky top-0 z-30 border-b border-line/70 bg-paper/85 backdrop-blur-md">
      <div className="mx-auto flex h-16 w-full max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
        <Logo />

        {loading ? (
          <span className="h-9 w-40" />
        ) : user ? (
          <div className="flex items-center gap-2 sm:gap-3">
            <Link
              href="/rooms"
              aria-label="My rooms"
              aria-current={onRooms ? "page" : undefined}
              className={`inline-flex h-9 items-center gap-2 rounded-full border px-3 text-sm font-medium transition sm:px-4 ${
                onRooms ? "border-ink/15 bg-card text-ink shadow-sm" : "border-transparent text-muted hover:bg-card hover:text-ink"
              }`}
            >
              <GridIcon />
              <span className="hidden sm:inline">My rooms</span>
            </Link>

            <Link
              href="/new"
              aria-current={onNew ? "page" : undefined}
              className={`inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-sm font-semibold text-white shadow-sm transition sm:px-4 ${
                onNew ? "bg-[#243a2d] ring-2 ring-accent/25 ring-offset-2 ring-offset-paper" : "bg-accent hover:bg-[#243a2d]"
              }`}
            >
              <PlusIcon />
              New room
            </Link>

            <span className="mx-0.5 hidden h-6 w-px bg-line sm:block" aria-hidden />

            <div className="relative" ref={menu}>
              <button
                onClick={() => setOpen((o) => !o)}
                aria-expanded={open}
                aria-haspopup="menu"
                aria-label="Account menu"
                className={`flex h-9 w-9 items-center justify-center rounded-full bg-sand text-sm font-semibold uppercase text-accent ring-1 ring-line transition hover:ring-accent/40 ${open ? "ring-2 ring-accent/40" : ""}`}
              >
                {(user.name || user.email).charAt(0)}
              </button>
              {open && (
                <div role="menu" className="absolute right-0 z-40 mt-2 w-64 overflow-hidden rounded-2xl border border-line bg-card shadow-[0_16px_40px_-12px_rgba(40,30,15,0.25)]">
                  <div className="flex items-center gap-3 px-4 py-3.5">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent text-sm font-semibold uppercase text-white">
                      {(user.name || user.email).charAt(0)}
                    </span>
                    <div className="min-w-0">
                      {user.name && <p className="truncate text-sm font-medium">{user.name}</p>}
                      <p className="truncate text-xs text-muted">{user.email}</p>
                    </div>
                  </div>
                  <div className="border-t border-line p-1.5">
                    <Link role="menuitem" href="/rooms" onClick={() => setOpen(false)} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition hover:bg-sand">
                      <GridIcon /> My rooms
                    </Link>
                    <Link role="menuitem" href="/new" onClick={() => setOpen(false)} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition hover:bg-sand">
                      <PlusIcon /> New room
                    </Link>
                  </div>
                  <div className="border-t border-line p-1.5">
                    <button
                      role="menuitem"
                      onClick={() => { setOpen(false); logout(); }}
                      className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-danger transition hover:bg-[#fbecea]"
                    >
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                        <path d="M15 4h3a2 2 0 012 2v12a2 2 0 01-2 2h-3M10 17l-5-5 5-5M5 12h11" />
                      </svg>
                      Log out
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <Link href="/login" className="inline-flex h-9 items-center rounded-full px-4 text-sm font-medium text-muted transition hover:bg-card hover:text-ink">
              Log in
            </Link>
            <Link href="/signup" className="inline-flex h-9 items-center rounded-full bg-ink px-4 text-sm font-semibold text-white transition hover:bg-black">
              Sign up
            </Link>
          </div>
        )}
      </div>
    </header>
  );
}
