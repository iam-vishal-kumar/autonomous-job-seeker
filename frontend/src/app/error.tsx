"use client";

import { Button } from "@/components/ui/button";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="grid min-h-dvh place-items-center p-6 text-center">
      <div className="space-y-3">
        <h1 className="text-2xl font-semibold">Something went wrong on this page</h1>
        <p className="text-muted-foreground">Your data is safe. Try loading the page again.</p>
        <Button onClick={reset}>Try again</Button>
      </div>
    </main>
  );
}
