import { HeroActions } from "@/components/HeroActions";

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

const FEATURES = [
  ["Your rooms, saved", "Every upload and every staged version is kept in your account."],
  ["Three styles", "Modern, Scandinavian and Luxury. Stage the same room in each and compare."],
  ["Real structure", "Windows, doors, radiators and floors are never repainted."],
];

export default function Home() {
  return (
    <>
      <section className="mx-auto max-w-3xl px-4 pb-12 pt-4 text-center sm:px-6 sm:pt-10">
        <p className="mb-5 inline-block rounded-full bg-accent-soft px-3 py-1 text-xs font-medium text-accent">
          AI virtual staging for real estate photos
        </p>
        <h1 className="font-serif text-4xl leading-[1.08] tracking-tight sm:text-6xl">
          Empty rooms, <em className="text-accent">beautifully</em> furnished.
        </h1>
        <p className="mx-auto mt-5 max-w-xl text-base text-muted sm:text-lg">
          Upload a photo of an empty room and pick a style. You get it back staged in about a minute, with the walls,
          windows and floors exactly as they were.
        </p>
        <div className="mt-8">
          <HeroActions />
        </div>
      </section>

      <section className="mx-auto grid max-w-6xl gap-4 px-4 sm:grid-cols-3 sm:px-6">
        {FEATURES.map(([t, b]) => (
          <div key={t} className="rounded-2xl border border-line bg-card p-5">
            <p className="font-medium">{t}</p>
            <p className="mt-1.5 text-sm leading-relaxed text-muted">{b}</p>
          </div>
        ))}
      </section>

      <section className="mx-auto mt-16 max-w-6xl px-4 sm:px-6">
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
    </>
  );
}
