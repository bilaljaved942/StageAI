"use client";

import { useRouter } from "next/navigation";
import { useLayoutEffect, useState } from "react";
import { api } from "@/lib/api";
import { ErrorBanner, ServiceStatus, Spinner } from "./ui";

const TYPES = ["image/jpeg", "image/png", "image/webp"];

export function UploadRoom() {
  const router = useRouter();
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Next.js keeps visited pages alive (hidden) and shows them again later. When this
  // page is hidden, reset it so "New room" always opens a fresh upload box.
  useLayoutEffect(() => {
    return () => {
      setBusy(false);
      setDragging(false);
      setError(null);
    };
  }, []);

  const onFile = async (file: File) => {
    if (!TYPES.includes(file.type)) {
      setError("Please choose a JPG, PNG or WebP photo.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const room = await api.upload(file);
      router.push(`/rooms/${room.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-4xl px-4 sm:px-6">
      <h1 className="mb-2 font-serif text-3xl sm:text-4xl">Stage a new room</h1>
      <p className="mb-8 text-muted">Upload a photo of an empty room. It&apos;s saved to your account so you can come back to it later.</p>
      <ServiceStatus />
      {error && <ErrorBanner message={error} onClose={() => setError(null)} />}
      <label
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          const f = e.dataTransfer.files?.[0];
          if (f && !busy) onFile(f);
        }}
        className={`flex flex-col items-center justify-center rounded-3xl border-2 border-dashed px-6 py-16 text-center transition sm:py-24 ${busy ? "cursor-wait" : "cursor-pointer"} ${dragging ? "border-accent bg-accent-soft" : "border-line bg-card hover:border-muted/40"}`}
      >
        <input
          type="file"
          accept={TYPES.join(",")}
          className="sr-only"
          disabled={busy}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onFile(f);
            e.target.value = "";
          }}
        />
        <div className="mb-5 flex h-14 w-14 items-center justify-center rounded-2xl bg-accent-soft text-accent">
          {busy ? (
            <Spinner className="h-6 w-6" />
          ) : (
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
              <path d="M12 16V4m0 0l-4.5 4.5M12 4l4.5 4.5M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          )}
        </div>
        <p className="font-serif text-2xl">{busy ? "Uploading…" : "Drop a photo of an empty room"}</p>
        <p className="mt-2 text-sm text-muted">or click to browse · JPG, PNG or WebP, up to 20 MB</p>
        <p className="mt-6 max-w-md text-xs text-muted">Tip: a wide shot that shows plenty of floor gives the best results.</p>
      </label>
    </div>
  );
}
