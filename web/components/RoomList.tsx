"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, type Room } from "@/lib/api";
import { ErrorBanner, timeAgo } from "./ui";

function badge(r: Room) {
  if (r.status === "failed") return { text: "Couldn't use photo", cls: "bg-[#fbecea] text-danger" };
  if (r.status !== "ready") return { text: "Reading room…", cls: "bg-warn-soft text-warn" };
  if (r.versions === 0) return { text: "Not staged yet", cls: "bg-sand text-muted" };
  return { text: `${r.versions} version${r.versions > 1 ? "s" : ""}`, cls: "bg-accent-soft text-accent" };
}

export function RoomList() {
  const router = useRouter();
  const [rooms, setRooms] = useState<Room[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.rooms().then(setRooms).catch((e) => {
      if (e.status === 401) router.replace("/login?next=/rooms");
      else setError(e.message);
    });
  }, [router]);

  return (
    <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-3xl sm:text-4xl">My rooms</h1>
          <p className="mt-1 text-muted">Every photo you upload and every staged version, saved to your account.</p>
        </div>
      </div>

      {error && <ErrorBanner message={error} />}

      {rooms === null && !error && (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-72 animate-pulse rounded-2xl bg-sand" />
          ))}
        </div>
      )}

      {rooms?.length === 0 && (
        <div className="rounded-3xl border border-dashed border-line bg-card px-6 py-20 text-center">
          <p className="font-serif text-2xl">No rooms yet</p>
          <p className="mt-2 text-sm text-muted">Upload a photo of an empty room to stage your first one.</p>
          <Link href="/new" className="mt-6 inline-block rounded-full bg-ink px-5 py-2.5 text-sm font-medium text-white transition hover:bg-black">
            Upload a photo
          </Link>
        </div>
      )}

      {rooms && rooms.length > 0 && (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {rooms.map((r) => {
            const b = badge(r);
            return (
              <Link
                key={r.id}
                href={`/rooms/${r.id}`}
                className="group overflow-hidden rounded-2xl border border-line bg-card transition hover:-translate-y-0.5 hover:shadow-[0_12px_30px_-12px_rgba(60,45,20,0.25)]"
              >
                <div className="relative aspect-[4/3] overflow-hidden bg-sand">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={r.cover} alt={r.title} className="h-full w-full object-cover transition duration-500 group-hover:scale-[1.03]" loading="lazy" />
                  <span className={`absolute left-3 top-3 rounded-full px-2.5 py-1 text-xs font-medium ${b.cls}`}>{b.text}</span>
                </div>
                <div className="px-4 py-3">
                  <p className="truncate font-medium">{r.title || "Room photo"}</p>
                  <p className="text-xs text-muted">
                    {r.suggestion ? `${r.suggestion.charAt(0).toUpperCase()}${r.suggestion.slice(1)} · ` : ""}
                    {timeAgo(r.created_at)}
                  </p>
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
