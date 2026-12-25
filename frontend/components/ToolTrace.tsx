"use client";

import { useState } from "react";
import type { ToolTrace as Trace } from "@/lib/api";
import { IconCheck, IconChevron, IconTool, IconX } from "./icons";

const TOOL_LABELS: Record<string, string> = {
  search_restaurants: "Searching restaurants",
  search_dishes: "Searching dishes",
  get_menu: "Reading the menu",
  add_to_cart: "Adding to cart",
  view_cart: "Checking the cart",
  preview_order: "Preparing the preview",
  place_order: "Placing the order",
  track_order: "Tracking the order",
  cancel_order: "Cancelling the order",
  set_quantity: "Updating quantity",
  remove_item: "Removing an item",
  clear_cart: "Clearing the cart",
};

export function ToolTraceList({ traces }: { traces: Trace[] }) {
  const [open, setOpen] = useState(false);
  if (!traces || traces.length === 0) return null;

  const failed = traces.filter((trace) => !trace.ok).length;

  return (
    <div className="mt-2 overflow-hidden rounded-xl border border-white/[0.07] bg-black/25">
      <button
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left transition hover:bg-white/[0.03]"
        aria-expanded={open}
      >
        <IconTool size={12} className="text-amber-glow/70" />
        <span className="text-[11px] font-medium text-white/55">
          {traces.length} tool call{traces.length === 1 ? "" : "s"}
        </span>
        {failed > 0 && (
          <span className="rounded-full bg-coral/15 px-1.5 py-[1px] text-[9.5px] font-semibold text-coral">
            {failed} rejected
          </span>
        )}
        <span className="ml-auto flex items-center gap-1.5">
          <span className="hidden font-mono text-[10px] text-white/25 sm:inline">
            MCP · {traces.map((trace) => trace.tool).slice(0, 2).join(", ")}
            {traces.length > 2 ? "…" : ""}
          </span>
          <IconChevron
            size={12}
            className={`text-white/30 transition-transform ${open ? "rotate-90" : ""}`}
          />
        </span>
      </button>

      {open && (
        <div className="space-y-1 border-t border-white/[0.06] px-2.5 py-2">
          {traces.map((trace, index) => (
            <div key={index} className="flex items-start gap-2 py-0.5">
              <span
                className={`mt-[3px] flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full ${
                  trace.ok ? "bg-mint/15 text-mint" : "bg-coral/15 text-coral"
                }`}
              >
                {trace.ok ? <IconCheck size={9} /> : <IconX size={9} />}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-medium text-white/65">
                  {TOOL_LABELS[trace.tool] ?? trace.tool}
                </p>
                <p className="truncate font-mono text-[10px] text-white/30">
                  {trace.tool}({formatArgs(trace.arguments)})
                </p>
                {trace.result_summary && (
                  <p
                    className={`truncate text-[10px] ${
                      trace.ok ? "text-white/35" : "text-coral/80"
                    }`}
                  >
                    → {trace.result_summary}
                  </p>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function formatArgs(args: Record<string, unknown>): string {
  const entries = Object.entries(args || {}).filter(
    ([, value]) => value !== null && value !== undefined && value !== ""
  );
  if (entries.length === 0) return "";
  return entries
    .slice(0, 3)
    .map(([key, value]) => `${key}=${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(", ");
}
