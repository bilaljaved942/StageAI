// Typed client for the StageAI API (Next.js forwards /api/* to FastAPI).
// The login session is an httpOnly cookie, so the browser sends it automatically.

export type User = { id: string; email: string; name: string; created_at: string };

export type Style = { key: string; name: string; description: string; palette: string[] };
export type EngineOption = { key: string; label: string; detail: string; seconds_per_attempt: number };
export type Options = { styles: Style[]; room_types: string[]; engines: EngineOption[]; max_attempts: number };

export type AttemptInfo = { n: number; seed: number; seconds: number; passed: boolean; reasons: string[]; furniture: string[] };

export type JobResult = {
  image: string;
  download: string;
  passed: boolean;
  seconds: number;
  cost_usd: number;
  furniture: string[];
};

export type Job = {
  id: string;
  room_id: string;
  status: "queued" | "running" | "done" | "failed";
  room_type: string;
  style: string;
  engine: string;
  attempt: number;
  max_attempts: number;
  attempts: AttemptInfo[];
  queue_position: number;
  elapsed: number;
  estimate: number;
  error: string | null;
  result: JobResult | null;
  created_at: string;
};

export type Room = {
  id: string;
  title: string;
  status: "queued" | "analyzing" | "ready" | "failed";
  error: string | null;
  image: string;
  width: number | null;
  height: number | null;
  suggestion: string | null;
  confident: boolean;
  ambiguous: boolean;
  versions: number;
  cover: string;
  created_at: string;
  jobs?: Job[];
};

export type Health = { ok: boolean; comfy: boolean; worker: boolean };

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { cache: "no-store", credentials: "same-origin", ...init });
  } catch {
    throw new ApiError("Can't reach the StageAI server. Is the API running?", 0);
  }
  if (!res.ok) {
    let msg = `Something went wrong (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail) && body.detail[0]?.msg) msg = friendlyValidation(body.detail[0]);
    } catch {
      if (res.status >= 500) msg = "Can't reach the StageAI server. Is the API running?";
    }
    throw new ApiError(msg, res.status);
  }
  return res.json() as Promise<T>;
}

function friendlyValidation(d: { loc?: string[]; msg: string }) {
  const field = d.loc?.[d.loc.length - 1];
  if (field === "password") return "Password must be at least 8 characters.";
  if (field === "email") return "Please enter a valid email address.";
  return d.msg;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => call<Health>("/api/health"),
  options: () => call<Options>("/api/options"),

  me: () => call<User>("/api/auth/me"),
  signup: (b: { email: string; password: string; name: string }) => call<User>("/api/auth/signup", json(b)),
  login: (b: { email: string; password: string }) => call<User>("/api/auth/login", json(b)),
  logout: () => call<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),

  rooms: () => call<Room[]>("/api/rooms"),
  room: (id: string) => call<Room>(`/api/rooms/${id}`),
  deleteRoom: (id: string) => call<{ ok: boolean }>(`/api/rooms/${id}`, { method: "DELETE" }),
  upload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return call<Room>("/api/rooms", { method: "POST", body: fd });
  },
  stage: (roomId: string, b: { room_type: string; style: string; engine: string }) =>
    call<Job>(`/api/rooms/${roomId}/stage`, json(b)),
  job: (id: string) => call<Job>(`/api/jobs/${id}`),
};
