"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, type User } from "@/lib/api";
import { dietLabel, rupees } from "@/lib/format";
import { useSession } from "@/lib/session";
import {
  IconBag,
  IconChat,
  IconCompass,
  IconLogout,
  IconPlus,
  IconReceipt,
  IconUser,
  TwiggyMark,
} from "./icons";

interface SessionSummary {
  id: string;
  title: string;
  updated_at: string;
}

const NAV = [
  { href: "/", label: "Genie", icon: IconChat },
  { href: "/discover", label: "Discover", icon: IconCompass },
  { href: "/orders", label: "My orders", icon: IconReceipt },
  { href: "/preferences", label: "Preferences", icon: IconUser },
];

export function Sidebar({
  onNewChat,
  refreshKey,
}: {
  onNewChat?: () => void;
  refreshKey?: number;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, signOut, cartCount } = useSession();
  const [sessions, setSessions] = useState<SessionSummary[]>([]);

  useEffect(() => {
    if (!user) return;
    api
      .sessions()
      .then((res) => setSessions(res.sessions.slice(0, 12)))
      .catch(() => setSessions([]));
  }, [user, refreshKey, pathname]);

  const openSession = (id: string) => {
    router.push(`/?session=${id}`);
  };

  return (
    <aside className="flex h-full w-[264px] shrink-0 flex-col gap-3 border-r border-white/[0.06] bg-black/25 px-3 py-4 backdrop-blur-xl">
      {/* Brand */}
      <div className="flex items-center gap-2.5 px-1.5 pb-1">
        <TwiggyMark size={34} />
        <div className="min-w-0">
          <div className="flex items-baseline gap-1.5">
            <span className="display text-[19px] leading-none text-white">Twiggy</span>
            <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-amber-glow">
              Genie
            </span>
          </div>
          <p className="mt-0.5 truncate text-[10.5px] text-white/35">
            AI food ordering · MCP native
          </p>
        </div>
      </div>

      <button
        onClick={() => {
          onNewChat?.();
          if (pathname !== "/") router.push("/");
        }}
        className="btn btn-primary w-full"
      >
        <IconPlus size={15} />
        New conversation
      </button>

      {/* Primary nav */}
      <nav className="mt-1 flex flex-col gap-0.5">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={`group flex items-center gap-2.5 rounded-xl px-2.5 py-[9px] text-[13.5px] transition ${
                active
                  ? "bg-white/[0.075] text-white"
                  : "text-white/55 hover:bg-white/[0.04] hover:text-white/85"
              }`}
            >
              <Icon size={16} className={active ? "text-amber-glow" : "text-white/40"} />
              <span className="flex-1">{label}</span>
              {href === "/" && cartCount > 0 && (
                <span className="rounded-full bg-amber-glow/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-soft">
                  {cartCount}
                </span>
              )}
            </Link>
          );
        })}
      </nav>

      <div className="hairline my-1" />

      {/* Conversation history */}
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center justify-between px-2 pb-1.5">
          <span className="label">History</span>
          <span className="text-[10px] text-white/25">{sessions.length}</span>
        </div>
        <div className="-mr-1 flex-1 space-y-0.5 overflow-y-auto pr-1">
          {sessions.length === 0 && (
            <p className="px-2 py-2 text-[11.5px] leading-relaxed text-white/25">
              Your conversations will appear here.
            </p>
          )}
          {sessions.map((session) => (
            <button
              key={session.id}
              onClick={() => openSession(session.id)}
              className="group flex w-full items-start gap-2 rounded-lg px-2 py-[7px] text-left transition hover:bg-white/[0.045]"
            >
              <span className="mt-[5px] h-1 w-1 shrink-0 rounded-full bg-white/20 group-hover:bg-amber-glow" />
              <span className="line-clamp-2 text-[12px] leading-snug text-white/50 group-hover:text-white/80">
                {session.title}
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="hairline" />

      {/* Account */}
      <div className="flex items-center gap-2.5 rounded-xl bg-white/[0.03] p-2">
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-amber-glow/25 to-mint/15 text-[12px] font-semibold text-amber-soft">
          {(user?.full_name || user?.email || "G").slice(0, 1).toUpperCase()}
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[12px] font-medium text-white/85">
            {user?.full_name || "Guest"}
          </p>
          <p className="truncate text-[10.5px] text-white/35">
            {user ? `${dietLabel(user.diet)} · ${rupees(user.default_budget)}` : "—"}
          </p>
        </div>
        <button
          onClick={signOut}
          title="Sign out"
          aria-label="Sign out"
          className="rounded-lg p-1.5 text-white/30 transition hover:bg-white/10 hover:text-white/80"
        >
          <IconLogout size={15} />
        </button>
      </div>

      <div className="flex items-center gap-1.5 px-1 pt-0.5 text-[10px] text-white/25">
        <IconBag size={11} />
        <span className="truncate">{user?.city ?? "—"} · MCP ready</span>
      </div>
    </aside>
  );
}

export function useCurrentUser(): User | null {
  return useSession().user;
}
