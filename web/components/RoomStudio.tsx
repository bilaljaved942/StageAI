"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, type Job, type Options, type Room } from "@/lib/api";
import { BeforeAfter } from "./BeforeAfter";
import { cap, ErrorBanner, JobProgress, Overlay, ServiceStatus, timeAgo } from "./ui";

const ROOM_ICONS: Record<string, string> = {
  "living room": "🛋️", bedroom: "🛏️", "dining room": "🍽️", "home office": "💻", kitchen: "🍳", bathroom: "🛁",
};

const SWATCH: Record<string, string> = {
  "warm grey": "#a59d93", "off-white": "#f2efe8", black: "#1f1f1f", walnut: "#6b4a32", white: "#ffffff",
  "light oak": "#d7b98e", "sage green": "#9aab8f", beige: "#d9c9ae", cream: "#efe6d2", "deep green": "#2f4a3a",
  brass: "#b5944f", marble: "#e7e4df",
};
const swatch = (name: string) =>
  SWATCH[name.toLowerCase()] ?? Object.entries(SWATCH).find(([k]) => name.toLowerCase().includes(k))?.[1] ?? "#cfc8bc";

export function RoomStudio() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [room, setRoom] = useState<Room | null>(null);
  const [options, setOptions] = useState<Options | null>(null);
  const [roomType, setRoomType] = useState("");
  const [style, setStyle] = useState("");
  const [engine, setEngine] = useState("preview");
  const [active, setActive] = useState<Job | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);

  const handle = useCallback((e: { status?: number; message: string }) => {
    if (e.status === 401) router.replace(`/login?next=/rooms/${id}`);
    else if (e.status === 404) setNotFound(true);
    else setError(e.message);
  }, [id, router]);

  const apply = useCallback((r: Room) => {
    setRoom(r);
    setRoomType((t) => t || r.suggestion || "");
    setActive(r.jobs?.find((j) => j.status === "queued" || j.status === "running") ?? null);
  }, []);

  const load = useCallback(
    () => api.room(id).then(apply).catch((e) => handle(e as { status?: number; message: string })),
    [id, apply, handle],
  );

  useEffect(() => {
    api.room(id).then(apply).catch(handle);
    api.options().then((o) => {
      setOptions(o);
      setStyle((s) => s || o.styles.find((x) => x.key === "modern")?.key || o.styles[0]?.key || "");
    }).catch(handle);
  }, [id, apply, handle]);

  // While the worker is reading the room, poll the room.
  useEffect(() => {
    if (!room || (room.status !== "queued" && room.status !== "analyzing")) return;
    const t = setTimeout(load, 1500);
    return () => clearTimeout(t);
  }, [room, load]);

  // While a job runs, poll it; when it ends, reload the room to get the new version.
  useEffect(() => {
    if (!active) return;
    const t = setTimeout(async () => {
      try {
        const j = await api.job(active.id);
        if (j.status === "done" || j.status === "failed") {
          setActive(null);
          await load();
          if (j.status === "done") setSelected(j.id);
          else setError(j.error ?? "Staging failed.");
        } else {
          setActive(j);
        }
      } catch (e) {
        handle(e as { status?: number; message: string });
      }
    }, 1500);
    return () => clearTimeout(t);
  }, [active, load, handle]);

  const stage = async () => {
    setError(null);
    try {
      setActive(await api.stage(id, { room_type: roomType, style, engine }));
    } catch (e) {
      handle(e as { status?: number; message: string });
    }
  };

  const remove = async () => {
    if (!confirm("Delete this room and all its staged versions? This can't be undone.")) return;
    try {
      await api.deleteRoom(id);
      router.push("/rooms");
    } catch (e) {
      handle(e as { status?: number; message: string });
    }
  };

  if (notFound) {
    return (
      <div className="mx-auto max-w-md px-4 pt-16 text-center">
        <p className="font-serif text-2xl">Room not found</p>
        <p className="mt-2 text-sm text-muted">It may have been deleted, or it belongs to another account.</p>
        <Link href="/rooms" className="mt-6 inline-block rounded-full bg-ink px-5 py-2.5 text-sm font-medium text-white">Back to my rooms</Link>
      </div>
    );
  }
  if (!room) {
    return (
      <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
        <div className="h-[480px] animate-pulse rounded-3xl bg-sand" />
      </div>
    );
  }

  const versions = room.jobs?.filter((j) => j.status === "done" && j.result) ?? [];
  // the picked version, or the newest one by default
  const current = versions.find((v) => v.id === selected) ?? versions[versions.length - 1] ?? null;
  const reading = room.status === "queued" || room.status === "analyzing";
  const busy = !!active;
  const styleName = (k: string) => options?.styles.find((s) => s.key === k)?.name ?? cap(k);
  const ratio = room.width && room.height ? `${room.width} / ${room.height}` : "4 / 3";

  return (
    <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <Link href="/rooms" className="text-sm text-muted transition hover:text-ink">← My rooms</Link>
          <h1 className="mt-1 truncate font-serif text-2xl sm:text-3xl">{room.title || "Room photo"}</h1>
          <p className="text-xs text-muted">Uploaded {timeAgo(room.created_at)}</p>
        </div>
        <button onClick={remove} disabled={busy} className="rounded-full border border-line px-4 py-2 text-sm text-muted transition hover:border-danger/40 hover:text-danger disabled:opacity-40">
          Delete room
        </button>
      </div>

      <ServiceStatus />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}

      {room.status === "failed" ? (
        <div className="rounded-3xl border border-line bg-card p-6 text-center sm:p-10">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={room.image} alt="" className="mx-auto mb-6 max-h-72 rounded-2xl object-contain opacity-70" />
          <p className="font-serif text-xl">We couldn&apos;t use this photo</p>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted">{room.error}</p>
          <Link href="/new" className="mt-6 inline-block rounded-full bg-accent px-5 py-2.5 text-sm font-semibold text-white">Upload another photo</Link>
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
          <section className="min-w-0">
            <div className="rounded-3xl border border-line bg-card p-3 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_12px_40px_-12px_rgba(60,45,20,0.15)]">
              {current?.result && !busy ? (
                <BeforeAfter before={room.image} after={current.result.image} width={room.width ?? 4} height={room.height ?? 3} />
              ) : (
                <div className="relative w-full overflow-hidden rounded-2xl bg-sand" style={{ aspectRatio: ratio }}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={room.image} alt="Your empty room" className={`absolute inset-0 h-full w-full object-cover transition ${busy || reading ? "scale-[1.01] brightness-[0.8]" : ""}`} />
                  {(busy || reading) && <div className="shimmer absolute inset-0 overflow-hidden" />}
                  {reading && <Overlay title="Reading the room…" detail="Finding walls, floor, windows and depth" />}
                  {active && <JobProgress job={active} />}
                  {!busy && !reading && (
                    <span className="absolute left-3 top-3 rounded-full bg-black/55 px-3 py-1 text-xs font-medium text-white backdrop-blur">Empty room</span>
                  )}
                </div>
              )}

              {current?.result && !busy && (
                <div className="flex flex-wrap items-center justify-between gap-3 px-1 pb-1 pt-4">
                  <div className="min-w-0">
                    <p className="font-serif text-lg">{styleName(current.style)} {current.room_type}</p>
                    <p className="text-sm text-muted">
                      {current.result.passed ? "Passed quality check" : "Didn't fully pass the quality check, so review it"} ·{" "}
                      {Math.round(current.result.seconds)}s · {current.engine === "sdxl" ? "Best quality" : "Fast"}
                    </p>
                  </div>
                  <a href={current.result.download} className="inline-flex items-center gap-2 rounded-full bg-ink px-5 py-2.5 text-sm font-medium text-white transition hover:bg-black">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
                      <path d="M12 4v12m0 0l-5-5m5 5l5-5M5 20h14" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                    Download
                  </a>
                </div>
              )}
            </div>

            {versions.length > 0 && (
              <div className="mt-5">
                <p className="mb-2 text-xs font-medium uppercase tracking-wider text-muted">Versions ({versions.length})</p>
                <div className="flex gap-3 overflow-x-auto pb-2">
                  {versions.map((v) => (
                    <button
                      key={v.id}
                      onClick={() => setSelected(v.id)}
                      disabled={busy}
                      className={`shrink-0 overflow-hidden rounded-xl border-2 bg-card text-left transition disabled:opacity-50 ${v.id === selected && !busy ? "border-accent" : "border-transparent hover:border-line"}`}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={v.result!.image} alt={`${styleName(v.style)} version`} className="h-20 w-32 object-cover" loading="lazy" />
                      <span className="block px-2 pt-1.5 text-xs font-medium">{styleName(v.style)}</span>
                      <span className="block px-2 pb-1.5 text-[11px] text-muted">{timeAgo(v.created_at)}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </section>

          <aside className="h-fit rounded-3xl border border-line bg-card p-5 lg:sticky lg:top-24">
            <h2 className="mb-5 font-serif text-xl">Stage this room</h2>
            <fieldset disabled={reading || busy} className="space-y-6 disabled:opacity-60">
              <div>
                <legend className="mb-2 text-sm font-medium">Room type</legend>
                <div className="grid grid-cols-2 gap-2">
                  {(options?.room_types ?? []).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setRoomType(t)}
                      aria-pressed={roomType === t}
                      className={`relative flex items-center gap-2 rounded-xl border px-3 py-2.5 text-left text-sm transition ${roomType === t ? "border-accent bg-accent-soft text-accent" : "border-line hover:border-muted/50"}`}
                    >
                      <span aria-hidden>{ROOM_ICONS[t] ?? "🏠"}</span>
                      <span className="truncate">{cap(t)}</span>
                      {room.suggestion === t && (
                        <span className="absolute -right-1.5 -top-2 rounded-full bg-accent px-1.5 py-0.5 text-[10px] font-semibold text-white">AI pick</span>
                      )}
                    </button>
                  ))}
                </div>
                {room.ambiguous && <p className="mt-2 text-xs text-muted">Empty rooms often look alike, so check this is right.</p>}
              </div>

              <div>
                <legend className="mb-2 text-sm font-medium">Style</legend>
                <div className="space-y-2">
                  {(options?.styles ?? []).map((s) => (
                    <button
                      key={s.key}
                      type="button"
                      onClick={() => setStyle(s.key)}
                      aria-pressed={style === s.key}
                      className={`flex w-full items-center justify-between gap-3 rounded-xl border px-3.5 py-3 text-left transition ${style === s.key ? "border-accent bg-accent-soft" : "border-line hover:border-muted/50"}`}
                    >
                      <span className={`text-sm font-medium ${style === s.key ? "text-accent" : ""}`}>{s.name}</span>
                      <span className="flex -space-x-1.5">
                        {s.palette.slice(0, 4).map((c) => (
                          <span key={c} title={c} className="h-5 w-5 rounded-full border-2 border-white shadow-sm" style={{ background: swatch(c) }} />
                        ))}
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <legend className="mb-2 text-sm font-medium">Speed</legend>
                <div className="grid grid-cols-2 gap-1 rounded-xl bg-sand p-1">
                  {(options?.engines ?? []).map((e) => (
                    <button
                      key={e.key}
                      type="button"
                      onClick={() => setEngine(e.key)}
                      aria-pressed={engine === e.key}
                      className={`rounded-lg px-3 py-2 text-left transition ${engine === e.key ? "bg-card shadow-sm" : "text-muted hover:text-ink"}`}
                    >
                      <span className="block text-sm font-medium">{e.label}</span>
                      <span className="block text-xs text-muted">{e.detail}</span>
                    </button>
                  ))}
                </div>
              </div>
            </fieldset>

            <button
              onClick={stage}
              disabled={reading || busy || !roomType || !style}
              className="mt-6 w-full rounded-full bg-accent px-5 py-3.5 text-sm font-semibold text-white transition hover:bg-[#243a2d] disabled:cursor-not-allowed disabled:opacity-40"
            >
              {busy ? "Staging…" : reading ? "Reading the room…" : versions.length ? "Stage another version" : "Stage this room"}
            </button>
            <p className="mt-3 text-center text-xs text-muted">Walls, windows, doors and floors stay as they are.</p>
          </aside>
        </div>
      )}
    </div>
  );
}
