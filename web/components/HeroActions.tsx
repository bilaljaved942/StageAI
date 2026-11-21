"use client";

import Link from "next/link";
import { useAuth } from "./AuthProvider";

export function HeroActions() {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-12" />;
  return (
    <div className="flex flex-wrap items-center justify-center gap-3">
      <Link
        href={user ? "/new" : "/signup"}
        className="rounded-full bg-accent px-6 py-3 text-sm font-semibold text-white transition hover:bg-[#243a2d]"
      >
        {user ? "Stage a new room" : "Get started, it's free"}
      </Link>
      <Link href={user ? "/rooms" : "/login"} className="rounded-full border border-line bg-card px-6 py-3 text-sm font-medium transition hover:border-muted/50">
        {user ? "My rooms" : "Log in"}
      </Link>
    </div>
  );
}
