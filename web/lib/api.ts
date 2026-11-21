// Small typed client for the StageAI Python API (proxied through Next.js at /api).

export type Style = { key: string; name: string; description: string; palette: string[] };
export type EngineOption = { key: string; label: string; detail: string; seconds_per_attempt: number };
export type Options = { styles: Style[]; room_types: string[]; engines: EngineOption[]; max_attempts: number };

export type Room = {
  room_id: string;
  image: string;
  width: number;
  height: number;
  suggestion: string;
  confident: boolean;
  ambiguous: boolean;
};

export type AttemptInfo = { n: number; seed: number; seconds: number; passed: boolean; reasons: string[]; furniture: string[] };

export type StageResult = {
  image: string;
  download: string;
  before: string;
  passed: boolean;
  best_attempt: number;
  seconds: number;
  cost_usd: number;
  furniture: string[];
  width: number;
  height: number;
};

export type Job = {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  attempt: number;
  max_attempts: number;
  attempts: AttemptInfo[];
  queue_position: number;
  elapsed: number;
  estimate: number;
  error: string | null;
  result: StageResult | null;
  room_type: string;
  style: string;
  engine: string;
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { cache: "no-store", ...init });
  } catch {
    throw new Error("Can't reach the StageAI server. Is the API running?");
  }
  if (!res.ok) {
    let msg = `Something went wrong (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
    } catch {
      if (res.status >= 500) msg = "Can't reach the StageAI server. Is the API running?";
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => call<{ ok: boolean; comfy: boolean; queued: number }>("/api/health"),
  options: () => call<Options>("/api/options"),
  upload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return call<Room>("/api/rooms", { method: "POST", body: fd });
  },
  stage: (roomId: string, body: { room_type: string; style: string; engine: string }) =>
    call<{ job_id: string }>(`/api/rooms/${roomId}/stage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  job: (id: string) => call<Job>(`/api/jobs/${id}`),
};
