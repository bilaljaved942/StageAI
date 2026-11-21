import type { Metadata } from "next";
import { Suspense } from "react";
import { Fraunces, Geist } from "next/font/google";
import { AuthProvider } from "@/components/AuthProvider";
import { Header, Logo } from "@/components/Header";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const fraunces = Fraunces({ variable: "--font-fraunces", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "StageAI · Virtual staging",
  description:
    "Upload a photo of an empty room, pick a style, and get it furnished. Walls, windows and floors stay exactly as they are.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${fraunces.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col">
        <AuthProvider>
          <Suspense
            fallback={
              <div className="border-b border-line/70">
                <div className="mx-auto flex h-16 w-full max-w-6xl items-center px-4 sm:px-6">
                  <Logo />
                </div>
              </div>
            }
          >
            <Header />
          </Suspense>
          <main className="flex-1 pb-20 pt-8 sm:pt-10">{children}</main>
          <footer className="border-t border-line py-6 text-center text-xs text-muted">
            StageAI runs fully on open models: SegFormer, Depth Anything V2, CLIP and SDXL.
          </footer>
        </AuthProvider>
      </body>
    </html>
  );
}
