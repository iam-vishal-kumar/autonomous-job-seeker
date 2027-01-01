import { BadgeCheck, FileCheck2, ShieldCheck } from "lucide-react";
import { Suspense } from "react";

const POINTS = [
  { icon: BadgeCheck, text: "Real listings from public job boards, scored against your own profile" },
  { icon: FileCheck2, text: "Resumes and letters that use only what you have actually done" },
  { icon: ShieldCheck, text: "Nothing is sent to anyone until you approve it" },
];

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="grid min-h-dvh lg:grid-cols-2">
      <div className="hidden flex-col justify-between bg-primary p-12 text-primary-foreground lg:flex">
        <p className="text-lg font-semibold">CareerSync AI</p>
        <div className="max-w-md space-y-8">
          <p className="text-3xl leading-tight font-semibold">Your job search, organised and in your control.</p>
          <ul className="space-y-4">{POINTS.map(({ icon: Icon, text }) => <li key={text} className="flex gap-3"><Icon className="mt-0.5 size-5 shrink-0" aria-hidden />{text}</li>)}</ul>
        </div>
        <span />
      </div>
      <div className="grid place-items-center p-6"><div className="w-full max-w-sm"><Suspense>{children}</Suspense></div></div>
    </main>
  );
}
