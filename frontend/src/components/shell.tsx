"use client";

import { Bell, Bot, Briefcase, Check, FileText, KanbanSquare, LayoutDashboard, LogOut, Menu, Moon, Search, Settings, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Failure, Loading } from "@/components/common";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { NotificationPage } from "@/lib/types";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/agents", label: "AI Agent Center", icon: Bot },
  { href: "/jobs", label: "Jobs & Opportunities", icon: Briefcase },
  { href: "/resumes", label: "Resume & Interview Studio", icon: FileText },
  { href: "/applications", label: "Applications & Automation", icon: KanbanSquare },
  { href: "/settings", label: "Profile & Settings", icon: Settings },
];

function Brand() {
  return (
    <Link href="/dashboard" className="flex items-center gap-2.5 px-2 text-lg font-semibold tracking-tight">
      <span aria-hidden className="grid size-8 place-items-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">CS</span>
      CareerSync AI
    </Link>
  );
}

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="space-y-1">
      {NAV.map(({ href, label, icon: Icon }) => {
        const active = path.startsWith(href);
        return (
          <Link key={href} href={href} onClick={onNavigate} aria-current={active ? "page" : undefined}
            className={cn("flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors", active ? "bg-primary text-primary-foreground" : "text-foreground/75 hover:bg-accent hover:text-accent-foreground")}>
            <Icon className="size-4.5 shrink-0" aria-hidden />{label}
          </Link>
        );
      })}
    </nav>
  );
}

function Notifications() {
  const query = useApi<NotificationPage>("/notifications?page_size=10", { poll: 30_000 });
  const readAll = useAction(() => api.post("/notifications/read"));
  const readOne = useAction((id: string) => api.post(`/notifications/${id}/read`));
  const router = useRouter();
  const unread = query.data?.unread ?? 0;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="relative" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}>
          <Bell />
          {unread > 0 && <span className="absolute top-0.5 right-0.5 grid min-w-4 place-items-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">{unread > 9 ? "9+" : unread}</span>}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-88 max-w-[92vw]">
        <DropdownMenuLabel>Notifications</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {!query.data?.items.length && <p className="px-2 py-6 text-center text-sm text-muted-foreground">{query.error ? query.error.message : "Nothing new."}</p>}
        <div className="max-h-96 overflow-y-auto">
          {query.data?.items.map((n) => (
            <DropdownMenuItem key={n.id} className="items-start gap-2 py-2" onSelect={() => { if (!n.read_at) readOne.mutate(n.id); if (n.link) router.push(n.link); }}>
              <span aria-hidden className={cn("mt-1.5 size-2 shrink-0 rounded-full", n.read_at ? "bg-transparent" : "bg-primary")} />
              <span className="min-w-0">
                <span className={cn("block text-sm", !n.read_at && "font-medium")}>{n.title}</span>
                {n.body && <span className="line-clamp-2 block text-xs text-muted-foreground">{n.body}</span>}
                <span className="text-xs text-muted-foreground">{ago(n.due_at)}</span>
              </span>
            </DropdownMenuItem>
          ))}
        </div>
        {unread > 0 && <><DropdownMenuSeparator /><DropdownMenuItem onSelect={() => readAll.mutate()}><Check />Mark all as read</DropdownMenuItem></>}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function ThemeButton() {
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <Button variant="ghost" size="icon" aria-label="Switch between light and dark" onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}>
      <Sun className="hidden dark:block" /><Moon className="dark:hidden" />
    </Button>
  );
}

function JobSearch() {
  const router = useRouter();
  const [text, setText] = useState("");
  return (
    <form role="search" className="relative hidden w-full max-w-sm sm:block" onSubmit={(e) => { e.preventDefault(); router.push(text.trim() ? `/jobs?q=${encodeURIComponent(text.trim())}` : "/jobs"); }}>
      <Search aria-hidden className="absolute top-2.5 left-3 size-4 text-muted-foreground" />
      <Input aria-label="Search jobs" placeholder="Search jobs" className="bg-card pl-9" value={text} onChange={(e) => setText(e.target.value)} />
    </form>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const { user, error, signOut, retry } = useAuth();
  const [menu, setMenu] = useState(false);
  const router = useRouter();
  const path = usePathname();

  useEffect(() => {
    if (user === null) router.replace(`/login?next=${encodeURIComponent(path + window.location.search)}`);
  }, [user, router, path]);

  if (error && !user) return <div className="mx-auto max-w-md pt-24"><Failure error={{ message: error }} retry={retry} /></div>;
  if (!user) return <div className="mx-auto max-w-md p-8 pt-24"><Loading /></div>;

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[17rem_1fr]">
      <a href="#content" className="sr-only z-50 rounded bg-card p-2 focus:not-sr-only focus:absolute focus:top-2 focus:left-2">Skip to content</a>
      <aside className="sticky top-0 hidden h-dvh flex-col gap-7 border-r bg-card p-4 pt-5 lg:flex"><Brand /><Navigation /></aside>
      <Sheet open={menu} onOpenChange={setMenu}>
        <SheetContent side="left" className="w-72 p-4">
          <SheetHeader className="p-0 pt-1"><SheetTitle asChild><div><Brand /></div></SheetTitle><SheetDescription className="sr-only">Main menu</SheetDescription></SheetHeader>
          <Navigation onNavigate={() => setMenu(false)} />
        </SheetContent>
      </Sheet>
      <div className="min-w-0">
        <header className="sticky top-0 z-30 flex h-16 items-center gap-2 border-b bg-background/90 px-4 backdrop-blur sm:px-6">
          <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu" onClick={() => setMenu(true)}><Menu /></Button>
          <JobSearch />
          <div className="ml-auto flex items-center gap-1">
            <ThemeButton /><Notifications />
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" className="gap-2 px-2" aria-label="Account menu">
                  <span aria-hidden className="grid size-8 place-items-center rounded-full bg-accent text-xs font-semibold text-accent-foreground">{user.full_name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase()}</span>
                  <span className="hidden max-w-36 truncate md:block">{user.full_name}</span>
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-56">
                <DropdownMenuLabel className="truncate font-normal text-muted-foreground">{user.email}</DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem asChild><Link href="/settings"><Settings />Profile & settings</Link></DropdownMenuItem>
                <DropdownMenuItem onSelect={() => void signOut()}><LogOut />Sign out</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>
        <main id="content" className="mx-auto max-w-7xl p-4 sm:p-6">{children}</main>
      </div>
    </div>
  );
}
