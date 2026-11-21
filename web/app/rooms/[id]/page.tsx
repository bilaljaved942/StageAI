import { Suspense } from "react";
import { RoomStudio } from "@/components/RoomStudio";

export const metadata = { title: "Room · StageAI" };

export default function RoomPage() {
  return (
    <Suspense fallback={<div className="mx-auto w-full max-w-6xl px-4 sm:px-6"><div className="h-[480px] animate-pulse rounded-3xl bg-sand" /></div>}>
      <RoomStudio />
    </Suspense>
  );
}
