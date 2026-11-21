# StageAI web app

The Next.js frontend for StageAI. See the [main README](../README.md) for the full setup.

```bash
npm install
npm run dev        # http://localhost:3000
```

It needs the Python API running on port 8000 (`.venv/bin/uvicorn stageai.api.server:app --port 8000` from the repo root).
Every `/api/*` request is forwarded there (see `next.config.ts`; override with `STAGEAI_API_URL`).

- `app/page.tsx`: landing page
- `components/Studio.tsx`: upload → choose → progress → result flow
- `components/BeforeAfter.tsx`: before/after comparison slider
- `lib/api.ts`: typed API client
