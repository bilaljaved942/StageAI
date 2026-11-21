# StageAI web app

The Next.js frontend for StageAI. See the [main README](../README.md) for the full setup.

```bash
npm install
npm run dev        # http://localhost:3000
```

It needs the Python API running on port 8000 (`.venv/bin/uvicorn stageai.api.main:app --port 8000`) and the AI worker (`python -m stageai.worker`) from the repo root.
Every `/api/*` request is forwarded there (see `next.config.ts`; override with `STAGEAI_API_URL`).

- `app/page.tsx`: landing page
- `components/RoomStudio.tsx`: one room: stage, progress, versions, download
- `components/UploadRoom.tsx`, `RoomList.tsx`, `AuthForm.tsx`, `AuthProvider.tsx`: upload, history, login/sign up, session
- `proxy.ts`: sends logged-out visitors to /login
- `components/BeforeAfter.tsx`: before/after comparison slider
- `lib/api.ts`: typed API client
