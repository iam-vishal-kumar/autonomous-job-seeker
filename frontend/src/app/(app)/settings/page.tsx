import type { Metadata } from "next";

import { SettingsPage } from "@/features/settings";

export const metadata: Metadata = { title: "Profile & Settings" };

export default function Page() {
  return <SettingsPage />;
}
