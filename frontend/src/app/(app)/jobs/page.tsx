import type { Metadata } from "next";

import { JobsPage } from "@/features/jobs";

export const metadata: Metadata = { title: "Jobs & Opportunities" };

export default function Page() {
  return <JobsPage />;
}
