"use client";

import { useEffect, useState } from "react";
import { api, type Health, type Job } from "@/lib/api";

export function cap(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function timeAgo(iso: string) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`;
  return new Date(iso).toLocaleDateString();
}

export function ErrorBanner({ message, onClose }: { message: string; onClose?: () => void }) {
  return (
    <div role="alert" className="mb-6 flex items-start justify-between gap-3 rounded-xl border border-danger/25 bg-[#fbecea] px-4 py-3 text-sm text-danger">
      <p>{message}</p>
      {onClose && (
        <button onClick={onClose} className="shrink-0 font-medium hover:underline">
          Dismiss
        </button>
      )}
    </div>
  );
}

/** Warns when the AI worker or image generator is down (checked every 15 s). */
export function ServiceStatus() {
  const [h, setH] = useState<Health | null>(null);
  useEffect(() => {
    const check = () => api.health().then(setH).catch(() => setH({ ok: false, comfy: false, worker: false }));
    check();
    const t = setInterval(check, 15000);
    return () => clearInterval(t);
  }, []);
  if (!h || (h.ok && h.worker && h.comfy)) return null;
  const msg = !h.ok
    ? "Can't reach the StageAI server."
    : !h.worker
      ? "The AI worker is offline, so new photos will wait in line until it starts (python -m stageai.worker)."
      : "The image generator (ComfyUI) is offline. Start it with scripts/start_comfy.sh.";
  return (
    <div className="mb-6 flex items-start gap-3 rounded-xl border border-warn/30 bg-warn-soft px-4 py-3 text-sm text-warn">
      <span aria-hidden>⚠</span>
      <p>{msg}</p>
    </div>
  );
}

export function Spinner({ className = "" }: { className?: string }) {
  return <span className={`inline-block h-4 w-4 animate-spin rounded-full border-2 border-accent border-t-transparent ${className}`} aria-hidden />;
}

export function Overlay({ title, detail, children }: { title: string; detail?: string; children?: React.ReactNode }) {
  return (
    <div className="absolute inset-0 flex items-center justify-center p-4">
      <div className="w-full max-w-sm rounded-2xl bg-white/95 p-5 shadow-xl backdrop-blur">
        <div className="flex items-center gap-3">
          <Spinner />
          <p className="font-medium">{title}</p>
        </div>
        {detail && <p className="mt-1.5 pl-7 text-sm text-muted">{detail}</p>}
        {children}
      </div>
    </div>
  );
}

export function JobProgress({ job }: { job: Job }) {
  if (job.status === "queued") {
    return (
      <Overlay
        title="Waiting in line…"
        detail={job.queue_position > 0 ? `${job.queue_position} job${job.queue_position > 1 ? "s" : ""} ahead of you` : "Starting shortly"}
      />
    );
  }
  const done = job.attempts.reduce((s, a) => s + a.seconds + 6, 0);
  const frac = Math.min(0.96, Math.max(0, job.elapsed - done) / job.estimate);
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
        {Math.round(job.elapsed)}s · usually ~{job.estimate < 90 ? "1 min" : `${Math.round(job.estimate / 60)} min`}
      </p>
    </Overlay>
  );
}
