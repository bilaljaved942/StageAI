"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Job, type Options, type Room, type StageResult } from "@/lib/api";
import { BeforeAfter } from "./BeforeAfter";

type Version = { jobId: string; style: string; roomType: string; engine: string; result: StageResult };

const ROOM_ICONS: Record<string, string> = {
  "living room": "🛋️",
  bedroom: "🛏️",
  "dining room": "🍽️",
  "home office": "💻",
  kitchen: "🍳",
  bathroom: "🛁",
};

const SWATCH: Record<string, string> = {
  "warm grey": "#a59d93", "off-white": "#f2efe8", black: "#1f1f1f", walnut: "#6b4a32",
  white: "#ffffff", "light oak": "#d7b98e", "soft grey": "#c9c7c2", "sage green": "#9aab8f",
  "pale blue": "#bcd0dc", ivory: "#f6f0e1", gold: "#c6a15b", "deep green": "#2f4a3a",
  "deep navy": "#22304a", navy: "#22304a", charcoal: "#3a3a3a", cream: "#efe6d2",
  marble: "#e7e4df", "brass": "#b5944f", "emerald": "#2f6b4f", beige: "#d9c9ae", oak: "#c49a6c",
  "light grey": "#d5d3cf", "linen": "#e9e2d3", "natural wood": "#c8a679", "dusty pink": "#d4a9a2",
};

function swatch(name: string) {
  const key = name.toLowerCase().trim();
  return SWATCH[key] ?? Object.entries(SWATCH).find(([k]) => key.includes(k))?.[1] ?? "#cfc8bc";
}

function cap(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function Studio() {
  const [options, setOptions] = useState<Options | null>(null);
  const [comfy, setComfy] = useState<boolean | null>(null);
  const [room, setRoom] = useState<Room | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [roomType, setRoomType] = useState("");
  const [style, setStyle] = useState("");
  const [engine, setEngine] = useState("preview");
  const [job, setJob] = useState<Job | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [selected, setSelected] = useState<number>(-1);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  // Options + generator status
  useEffect(() => {
    api.options().then((o) => {
      setOptions(o);
      setStyle((s) => s || o.styles[0]?.key || "");
    }).catch((e) => setError(e.message));
    const check = () => api.health().then((h) => setComfy(h.comfy)).catch(() => setComfy(false));
    check();
    const t = setInterval(check, 15000);
    return () => clearInterval(t);
  }, []);

  // Poll the running job
  useEffect(() => {
    if (!job || job.status === "done" || job.status === "failed") return;
    const t = setTimeout(async () => {
      try {
        const j = await api.job(job.id);
        setJob(j);
        if (j.status === "done" && j.result) {
          setVersions((v) => {
            const next = [...v, { jobId: j.id, style: j.style, roomType: j.room_type, engine: j.engine, result: j.result! }];
            setSelected(next.length - 1);
            return next;
          });
        } else if (j.status === "failed") {
          setError(j.error ?? "Staging failed.");
        }
      } catch (e) {
        setError((e as Error).message);
        setJob(null);
      }
    }, 1500);
    return () => clearTimeout(t);
  }, [job]);

  const onFile = useCallback(async (file: File) => {
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
      setError("Please choose a JPG, PNG or WebP photo.");
      return;
    }
    setError(null);
    setRoom(null);
    setVersions([]);
    setSelected(-1);
    setJob(null);
    setPreview((old) => {
      if (old) URL.revokeObjectURL(old);
      return URL.createObjectURL(file);
    });
    setAnalyzing(true);
    try {
      const r = await api.upload(file);
      setRoom(r);
      setRoomType(r.suggestion);
    } catch (e) {
      setError((e as Error).message);
      setPreview(null);
    } finally {
      setAnalyzing(false);
    }
  }, []);

  const startStaging = async () => {
    if (!room) return;
    setError(null);
    try {
      const { job_id } = await api.stage(room.room_id, { room_type: roomType, style, engine });
      setSelected(-1);
      setJob(await api.job(job_id));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const reset = () => {
    setRoom(null);
    setPreview(null);
    setVersions([]);
    setSelected(-1);
    setJob(null);
    setError(null);
  };

  const busy = !!job && (job.status === "queued" || job.status === "running");
  const current = selected >= 0 ? versions[selected] : null;
  const styleName = (k: string) => options?.styles.find((s) => s.key === k)?.name ?? cap(k);

  return (
    <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
      {comfy === false && (
        <div className="mb-6 flex items-start gap-3 rounded-xl border border-warn/30 bg-warn-soft px-4 py-3 text-sm text-warn">
          <span aria-hidden>⚠</span>
          <p>
            The image generator is offline. Start it with <code className="font-mono">scripts/start_comfy.sh</code>. You can
            still upload a photo.
          </p>
        </div>
      )}
      {error && (
        <div role="alert" className="mb-6 flex items-start justify-between gap-3 rounded-xl border border-danger/25 bg-[#fbecea] px-4 py-3 text-sm text-danger">
          <p>{error}</p>
          <button onClick={() => setError(null)} className="shrink-0 font-medium hover:underline">Dismiss</button>
        </div>
      )}

      {!preview ? (
        <UploadZone
          dragging={dragging}
          setDragging={setDragging}
          onFile={onFile}
          inputRef={fileInput}
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
          {/* Viewer */}
          <section className="min-w-0">
            <div className="rounded-3xl border border-line bg-card p-3 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_12px_40px_-12px_rgba(60,45,20,0.15)]">
              {current ? (
                <BeforeAfter before={current.result.before} after={current.result.image} width={current.result.width} height={current.result.height} />
              ) : (
                <div
                  className="relative w-full overflow-hidden rounded-2xl bg-sand"
                  style={{ aspectRatio: room ? `${room.width} / ${room.height}` : "4 / 3" }}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={room?.image ?? preview} alt="Your empty room" className={`absolute inset-0 h-full w-full object-cover transition ${busy || analyzing ? "scale-[1.01] brightness-[0.8]" : ""}`} />
                  {(busy || analyzing) && <div className="shimmer absolute inset-0 overflow-hidden" />}
                  {analyzing && <Overlay title="Reading the room…" detail="Finding walls, floor, windows and depth" />}
                  {busy && job && <JobProgress job={job} />}
                  {!busy && !analyzing && room && (
                    <span className="absolute left-3 top-3 rounded-full bg-black/55 px-3 py-1 text-xs font-medium text-white backdrop-blur">
                      Empty room
                    </span>
                  )}
                </div>
              )}

              {current && (
                <div className="flex flex-wrap items-center justify-between gap-3 px-1 pb-1 pt-4">
                  <div className="min-w-0">
                    <p className="font-serif text-lg">
                      {styleName(current.style)} {current.roomType}
                    </p>
                    <p className="text-sm text-muted">
                      {current.result.passed ? "Passed quality check" : "Didn't fully pass the quality check, so review it"} ·{" "}
                      {Math.round(current.result.seconds)}s · {current.engine === "sdxl" ? "Best quality" : "Fast"}
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <a
                      href={current.result.download}
                      download={`stageai-${current.style}-${current.roomType.replace(" ", "-")}.png`}
                      className="inline-flex items-center gap-2 rounded-full bg-ink px-5 py-2.5 text-sm font-medium text-white transition hover:bg-black"
                    >
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
                        <path d="M12 4v12m0 0l-5-5m5 5l5-5M5 20h14" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                      Download
                    </a>
                  </div>
                </div>
              )}
            </div>

            {versions.length > 0 && (
              <div className="mt-5">
                <p className="mb-2 text-xs font-medium uppercase tracking-wider text-muted">Your versions</p>
                <div className="flex gap-3 overflow-x-auto pb-2">
                  {versions.map((v, i) => (
                    <button
                      key={v.jobId}
                      onClick={() => setSelected(i)}
                      className={`group shrink-0 overflow-hidden rounded-xl border-2 bg-card text-left transition ${i === selected ? "border-accent" : "border-transparent hover:border-line"}`}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={v.result.image} alt={`${styleName(v.style)} version`} className="h-20 w-32 object-cover" />
                      <span className="block px-2 py-1.5 text-xs font-medium">{styleName(v.style)}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </section>

          {/* Controls */}
          <aside className="h-fit rounded-3xl border border-line bg-card p-5 lg:sticky lg:top-6">
            <div className="mb-5 flex items-center justify-between">
              <h2 className="font-serif text-xl">Stage this room</h2>
              <button onClick={reset} disabled={busy} className="text-sm text-muted transition hover:text-ink disabled:opacity-40">
                New photo
              </button>
            </div>

            <fieldset disabled={!room || busy} className="space-y-6 disabled:opacity-60">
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
                      {room?.suggestion === t && (
                        <span className="absolute -right-1.5 -top-2 rounded-full bg-accent px-1.5 py-0.5 text-[10px] font-semibold text-white">
                          AI pick
                        </span>
                      )}
                    </button>
                  ))}
                </div>
                {room && room.ambiguous && (
                  <p className="mt-2 text-xs text-muted">
                    Empty rooms often look alike, so check this is right.
                  </p>
                )}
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
              onClick={startStaging}
              disabled={!room || busy || !roomType || !style || comfy === false}
              className="mt-6 w-full rounded-full bg-accent px-5 py-3.5 text-sm font-semibold text-white transition hover:bg-[#243a2d] disabled:cursor-not-allowed disabled:opacity-40"
            >
              {busy ? "Staging…" : analyzing ? "Reading the room…" : versions.length ? "Stage again" : "Stage this room"}
            </button>
            <p className="mt-3 text-center text-xs text-muted">Walls, windows, doors and floors stay as they are.</p>
          </aside>
        </div>
      )}
    </div>
  );
}

function UploadZone({ dragging, setDragging, onFile, inputRef }: {
  dragging: boolean;
  setDragging: (b: boolean) => void;
  onFile: (f: File) => void;
  inputRef: React.RefObject<HTMLInputElement | null>;
}) {
  return (
    <label
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        const f = e.dataTransfer.files?.[0];
        if (f) onFile(f);
      }}
      className={`flex cursor-pointer flex-col items-center justify-center rounded-3xl border-2 border-dashed px-6 py-16 text-center transition sm:py-24 ${dragging ? "border-accent bg-accent-soft" : "border-line bg-card hover:border-muted/40"}`}
    >
      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        className="sr-only"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) onFile(f);
          e.target.value = "";
        }}
      />
      <div className="mb-5 flex h-14 w-14 items-center justify-center rounded-2xl bg-accent-soft text-accent">
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
          <path d="M12 16V4m0 0l-4.5 4.5M12 4l4.5 4.5M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </div>
      <p className="font-serif text-2xl">Drop a photo of an empty room</p>
      <p className="mt-2 text-sm text-muted">or click to browse · JPG, PNG or WebP, up to 20 MB</p>
      <p className="mt-6 max-w-md text-xs text-muted">
        Tip: a wide shot that shows plenty of floor gives the best results.
      </p>
    </label>
  );
}

function Overlay({ title, detail, children }: { title: string; detail?: string; children?: React.ReactNode }) {
  return (
    <div className="absolute inset-0 flex items-center justify-center p-4">
      <div className="w-full max-w-sm rounded-2xl bg-white/95 p-5 shadow-xl backdrop-blur">
        <div className="flex items-center gap-3">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-accent border-t-transparent" aria-hidden />
          <p className="font-medium">{title}</p>
        </div>
        {detail && <p className="mt-1.5 pl-7 text-sm text-muted">{detail}</p>}
        {children}
      </div>
    </div>
  );
}

function JobProgress({ job }: { job: Job }) {
  if (job.status === "queued") {
    return (
      <Overlay
        title="Waiting in line…"
        detail={job.queue_position > 0 ? `${job.queue_position} room${job.queue_position > 1 ? "s" : ""} ahead of you` : "Starting shortly"}
      />
    );
  }

  const done = job.attempts.reduce((s, a) => s + a.seconds + 6, 0);
  const inAttempt = Math.max(0, job.elapsed - done);
  const frac = Math.min(0.96, inAttempt / job.estimate);
  const last = job.attempts[job.attempts.length - 1];
  const phase = frac < 0.12 ? "Preparing depth and room lines" : frac < 0.85 ? "Placing furniture" : "Checking walls and windows are unchanged";

  return (
    <Overlay
      title={job.attempt > 1 ? `Trying again (${job.attempt} of ${job.max_attempts})` : "Furnishing your room…"}
      detail={job.attempt > 1 && last ? `The last try ${last.reasons[0]?.replace(/^no /, "had no ") ?? "missed the quality bar"}.` : phase}
    >
      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-sand">
        <div className="h-full rounded-full bg-accent transition-[width] duration-700 ease-out" style={{ width: `${Math.max(4, frac * 100)}%` }} />
      </div>
      <p className="mt-2 text-right text-xs tabular-nums text-muted">
        {Math.round(job.elapsed)}s · usually ~{job.estimate < 60 ? "1 min" : `${Math.round(job.estimate / 60)} min`}
      </p>
    </Overlay>
  );
}
