import { Studio } from "@/components/Studio";

const STEPS = [
  {
    n: "01",
    title: "Reads the room",
    body: "Vision models map the walls, floor, windows and doors, and measure depth and perspective lines.",
  },
  {
    n: "02",
    title: "Furnishes it",
    body: "An SDXL model guided by the room's depth and lines adds furniture, but only on the floor and lower walls.",
  },
  {
    n: "03",
    title: "Checks the result",
    body: "Everything that isn't furniture is put back pixel for pixel, then the result is checked. If it fails, it tries again.",
  },
];

export default function Home() {
  return (
    <>
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-5 sm:px-6">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
              <path d="M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z" strokeLinejoin="round" />
            </svg>
          </span>
          <span className="font-serif text-xl font-semibold tracking-tight">StageAI</span>
        </div>
        <span className="hidden text-sm text-muted sm:block">Virtual staging for real estate photos</span>
      </header>

      <main className="flex-1 pb-20">
        <section className="mx-auto max-w-3xl px-4 pb-10 pt-8 text-center sm:px-6 sm:pt-14">
          <h1 className="font-serif text-4xl leading-[1.08] tracking-tight sm:text-6xl">
            Empty rooms, <em className="text-accent">beautifully</em> furnished.
          </h1>
          <p className="mx-auto mt-5 max-w-xl text-base text-muted sm:text-lg">
            Upload a photo of an empty room and pick a style. You get it back staged in about a minute, with the
            walls, windows and floors exactly as they were.
          </p>
        </section>

        <Studio />

        <section className="mx-auto mt-20 max-w-6xl px-4 sm:px-6">
          <h2 className="mb-6 font-serif text-2xl">How it works</h2>
          <div className="grid gap-4 sm:grid-cols-3">
            {STEPS.map((s) => (
              <div key={s.n} className="rounded-2xl border border-line bg-card/60 p-5">
                <p className="font-serif text-sm text-accent">{s.n}</p>
                <p className="mt-2 font-medium">{s.title}</p>
                <p className="mt-1.5 text-sm leading-relaxed text-muted">{s.body}</p>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer className="border-t border-line py-6 text-center text-xs text-muted">
        StageAI runs fully on open models: SegFormer, Depth Anything V2, CLIP and SDXL.
      </footer>
    </>
  );
}
