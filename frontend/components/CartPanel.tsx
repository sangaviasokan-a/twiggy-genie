"use client";

import { useState } from "react";
import type { Cart } from "@/lib/api";
import { rupees, rupeesExact } from "@/lib/format";
import {
  IconAlert,
  IconBag,
  IconClock,
  IconLeaf,
  IconMinus,
  IconPlus,
  IconShield,
  IconTrash,
} from "./icons";

export function CartPanel({
  cart,
  busy,
  onQuantity,
  onRemove,
  onPreview,
  onClear,
  compact = false,
}: {
  cart: Cart | null;
  busy: boolean;
  onQuantity: (dishId: string, quantity: number) => void;
  onRemove: (dishId: string) => void;
  onPreview: () => void;
  onClear: () => void;
  compact?: boolean;
}) {
  const [pending, setPending] = useState<string | null>(null);

  const act = async (dishId: string, fn: () => void) => {
    setPending(dishId);
    try {
      fn();
    } finally {
      setTimeout(() => setPending(null), 350);
    }
  };

  const empty = !cart || cart.line_count === 0;

  return (
    <div className={`flex h-full flex-col ${compact ? "" : "gap-3"}`}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-amber-glow/15 text-amber-glow">
            <IconBag size={15} />
          </span>
          <div>
            <h2 className="text-[13.5px] font-semibold tracking-tight text-white">Live cart</h2>
            <p className="text-[10.5px] text-white/35">
              {empty ? "Nothing added yet" : `${cart!.item_count} item${cart!.item_count === 1 ? "" : "s"}`}
            </p>
          </div>
        </div>
        {!empty && (
          <button
            onClick={onClear}
            className="rounded-lg px-2 py-1 text-[11px] text-white/35 transition hover:bg-white/[0.06] hover:text-coral"
          >
            Clear
          </button>
        )}
      </div>

      {empty ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-xl2 border border-dashed border-white/[0.08] px-6 py-10 text-center">
          <div className="flex h-11 w-11 items-center justify-center rounded-full bg-white/[0.04] text-white/25">
            <IconBag size={20} />
          </div>
          <p className="text-[12.5px] leading-relaxed text-white/35">
            Ask Genie for something —
            <br />
            <span className="text-white/50">&ldquo;spicy veg under ₹300&rdquo;</span>
          </p>
        </div>
      ) : (
        <>
          {/* Items */}
          <div className="-mr-1 flex-1 space-y-2 overflow-y-auto pr-1">
            {cart!.items.map((line) => {
              const blocked = !line.safety_ok || !line.is_available;
              return (
                <div
                  key={line.dish_id}
                  className={`group rounded-xl2 border p-2.5 transition ${
                    blocked
                      ? "border-coral/30 bg-coral/[0.05]"
                      : "border-white/[0.07] bg-white/[0.025] hover:border-white/[0.12]"
                  }`}
                >
                  <div className="flex items-start gap-2.5">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span
                          className={`mt-[1px] flex h-3 w-3 shrink-0 items-center justify-center rounded-[3px] border ${
                            line.veg_type === "veg"
                              ? "border-mint/60 text-mint"
                              : line.veg_type === "egg"
                              ? "border-amber-glow/60 text-amber-glow"
                              : "border-coral/60 text-coral"
                          }`}
                        >
                          <span className="h-1 w-1 rounded-full bg-current" />
                        </span>
                        <p className="truncate text-[12.5px] font-medium text-white/90">
                          {line.name}
                        </p>
                      </div>
                      <p className="mt-0.5 truncate pl-[18px] text-[10.5px] text-white/35">
                        {line.restaurant_name} · {rupees(line.unit_price)}
                      </p>
                      {blocked && (
                        <p className="mt-1 flex items-center gap-1 pl-[18px] text-[10.5px] text-coral">
                          <IconAlert size={11} />
                          {!line.is_available ? "Restaurant closed" : line.issues[0]}
                        </p>
                      )}
                      {line.cross_city && !blocked && (
                        <p className="mt-1 flex items-center gap-1 pl-[18px] text-[10.5px] text-amber-glow/80">
                          <IconAlert size={11} />
                          Different city · {line.restaurant_city}
                        </p>
                      )}
                    </div>
                    <button
                      onClick={() => act(line.dish_id, () => onRemove(line.dish_id))}
                      aria-label={`Remove ${line.name}`}
                      className="rounded-md p-1 text-white/20 opacity-0 transition group-hover:opacity-100 hover:bg-white/10 hover:text-coral"
                    >
                      <IconTrash size={13} />
                    </button>
                  </div>

                  <div className="mt-2 flex items-center justify-between pl-[18px]">
                    <div className="flex items-center gap-0.5 rounded-lg border border-white/[0.08] bg-black/30 p-0.5">
                      <button
                        disabled={busy || pending === line.dish_id}
                        onClick={() =>
                          act(line.dish_id, () => onQuantity(line.dish_id, line.quantity - 1))
                        }
                        aria-label="Decrease quantity"
                        className="rounded-md p-1 text-white/50 transition hover:bg-white/10 hover:text-white disabled:opacity-30"
                      >
                        <IconMinus size={12} />
                      </button>
                      <span className="min-w-[18px] text-center text-[11.5px] font-semibold tabular-nums text-white/85">
                        {line.quantity}
                      </span>
                      <button
                        disabled={busy || pending === line.dish_id || line.quantity >= 50}
                        onClick={() =>
                          act(line.dish_id, () => onQuantity(line.dish_id, line.quantity + 1))
                        }
                        aria-label="Increase quantity"
                        className="rounded-md p-1 text-white/50 transition hover:bg-white/10 hover:text-white disabled:opacity-30"
                      >
                        <IconPlus size={12} />
                      </button>
                    </div>
                    <span className="text-[12.5px] font-semibold tabular-nums text-white/85">
                      {rupees(line.line_total)}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Warnings */}
          {(cart!.warnings?.length ?? 0) > 0 && (
            <div className="rounded-xl border border-amber-glow/25 bg-amber-glow/[0.07] p-2.5">
              {cart!.warnings!.slice(0, 2).map((warning, index) => (
                <p
                  key={index}
                  className="flex items-start gap-1.5 text-[10.5px] leading-relaxed text-amber-soft/90"
                >
                  <IconAlert size={11} className="mt-[2px] shrink-0" />
                  <span>{warning}</span>
                </p>
              ))}
            </div>
          )}

          {/* Totals */}
          <div className="space-y-1.5 rounded-xl2 border border-white/[0.07] bg-white/[0.022] p-3">
            <Row label="Subtotal" value={rupeesExact(cart!.subtotal)} />
            <Row label="Taxes (GST 5%)" value={rupeesExact(cart!.taxes)} />
            <Row
              label="Delivery"
              value={cart!.delivery_fee === 0 ? "Free" : rupeesExact(cart!.delivery_fee)}
              tone={cart!.delivery_fee === 0 ? "mint" : undefined}
            />
            <div className="hairline my-1.5" />
            <div className="flex items-baseline justify-between">
              <span className="text-[12.5px] font-medium text-white/70">Total</span>
              <span className="text-[17px] font-semibold tabular-nums tracking-tight text-white">
                {rupees(cart!.total)}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              <span className="chip">
                <IconClock size={11} />
                {cart!.eta_minutes} min
              </span>
              <span className="chip">
                <IconLeaf size={11} />
                {cart!.restaurant_names.length} kitchen
                {cart!.restaurant_names.length === 1 ? "" : "s"}
              </span>
              {cart!.over_budget && (
                <span className="chip chip-amber">
                  <IconAlert size={11} />
                  Over {rupees(cart!.budget)}
                </span>
              )}
            </div>
          </div>

          <button
            onClick={onPreview}
            disabled={busy || cart!.has_blocking_issues}
            className="btn btn-primary w-full"
          >
            <IconShield size={15} />
            Preview &amp; confirm
          </button>
          {cart!.has_blocking_issues && (
            <p className="text-center text-[10.5px] text-coral">
              Remove the flagged items to continue.
            </p>
          )}
        </>
      )}
    </div>
  );
}

function Row({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "mint";
}) {
  return (
    <div className="flex items-center justify-between text-[11.5px]">
      <span className="text-white/40">{label}</span>
      <span className={`tabular-nums ${tone === "mint" ? "text-mint" : "text-white/70"}`}>
        {value}
      </span>
    </div>
  );
}
