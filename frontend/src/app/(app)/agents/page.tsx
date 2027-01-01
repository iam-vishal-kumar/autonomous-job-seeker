import type { Metadata } from "next";

import { AgentsPage } from "@/features/agents";

export const metadata: Metadata = { title: "AI Agent Center" };

export default function Page() {
  return <AgentsPage />;
}
