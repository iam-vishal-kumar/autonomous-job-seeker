import type { Metadata } from "next";

import { ApplicationsPage } from "@/features/applications";

export const metadata: Metadata = { title: "Applications & Automation" };

export default function Page() {
  return <ApplicationsPage />;
}
