import type { Metadata } from "next";

import { StudioPage } from "@/features/resumes";

export const metadata: Metadata = { title: "Resume & Interview Studio" };

export default function Page() {
  return <StudioPage />;
}
