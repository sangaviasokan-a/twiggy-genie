"use client";

import { useState } from "react";
import type { Confirmation } from "@/lib/api";
import { rupees, rupeesExact } from "@/lib/format";
import { IconAlert, IconCheck, IconClock, IconShield, IconX } from "./icons";

/**
 * The confirmation card is the only path from a preview to a real order.
 * It states plainly that nothing has been ordered yet, and it surfaces the
 * ₹2,000 / over-budget approvals that the backend will enforce anyway.
 */
export function ConfirmationCard({
  confirmation,
  busy,
  onConfirm,
  onDismiss,
}: {
  confirmation: Confirmation;
  busy: boolean;
  onConfirm: (opts: { approveOverThreshold: boolean; allowOverBudget: boolean }) => void;
  onDismiss: () => void;
}) {
  const [acknowledged, setAcknowledged] = useState(false);
  const needsApproval =
    confirmation.requires_high_value_approval || confirmation.over_budget;
  const blocked = confirmation.status === "blocked";

  return (
    <div className="animate-rise overflow-hidden rounded-xl3 border border-amber-glow/30 bg-gradient-to-b from-amber-glow/[0.09] to-white/[0.015] shadow-glow">
      <div className="flex items-center justify-between border-b border-white/[0.07] px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="flex h-6 w-6 items-center justify-center rounded-md bg-amber-glow/20 text-amber-glow">
            <IconShield size={13} />
          </span>
          <span className="text-[12.5px] font-semibold tracking-tight text-white">
            Order preview
          </span>
        </div>
        <span className="chip chip-amber">
          <IconClock size={11} />
          {confirmation.eta_minutes} min
        </span>
      </div>

      <div className="space-y-2 px-4 py-3">
        {confirmation.items.map((item) => (
          <div key={item.dish_id} className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate text-[12.5px] text-white/80">
              <span className="tabular-nums text-white/40">{item.quantity}×</span> {item.name}
            </span>
            <span className="shrink-0 text-[12.5px] tabular-nums text-white/70">
              {rupees(item.line_total)}
            </span>
          </div>
        ))}

        <div className="hairline my-1" />

        <div className="space-y-1">
          <Line label="Subtotal" value={rupeesExact(confirmation.subtotal)} />
          <Line label="Taxes" value={rupeesExact(confirmation.taxes)} />
          <Line
            label="Delivery"
            value={confirmation.delivery_fee === 0 ? "Free" : rupeesExact(confirmation.delivery_fee)}
          />
        </div>

        <div className="flex items-baseline justify-between pt-1">
          <span className="text-[12.5px] font-medium text-white/70">Payable</span>
          <span className="text-[20px] font-semibold tabular-nums tracking-tight text-white">
            {rupees(confirmation.total)}
          </span>
        </div>

        {confirmation.approval_reasons.length > 0 && (
          <div className="rounded-xl border border-amber-glow/30 bg-amber-glow/[0.08] p-2.5">
            {confirmation.approval_reasons.map((reason, index) => (
              <p
                key={index}
                className="flex items-start gap-1.5 text-[11px] leading-relaxed text-amber-soft"
              >
                <IconAlert size={11} className="mt-[2px] shrink-0" />
                <span>{reason}</span>
              </p>
            ))}
          </div>
        )}

        {needsApproval && !blocked && (
          <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-white/[0.08] bg-white/[0.02] p-2.5">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => setAcknowledged(event.target.checked)}
              className="mt-[2px] h-3.5 w-3.5 shrink-0 cursor-pointer accent-amber-glow"
            />
            <span className="text-[11px] leading-relaxed text-white/60">
              I understand the total is{" "}
              {confirmation.requires_high_value_approval ? "above ₹2,000" : "over my budget"} and I
              approve it.
            </span>
          </label>
        )}

        <p className="text-[10.5px] leading-relaxed text-white/30">
          Nothing has been ordered yet. Confirming sends this to the kitchen and cannot be undone
          once it is out for delivery.
        </p>
      </div>

      <div className="flex items-center gap-2 border-t border-white/[0.07] bg-black/20 px-4 py-2.5">
        <button
          onClick={() =>
            onConfirm({
              approveOverThreshold: confirmation.requires_high_value_approval,
              allowOverBudget: confirmation.over_budget,
            })
          }
          disabled={busy || blocked || (needsApproval && !acknowledged)}
          className="btn btn-primary flex-1"
        >
          <IconCheck size={15} />
          {busy ? "Placing…" : "Confirm & place order"}
        </button>
        <button onClick={onDismiss} disabled={busy} className="btn btn-ghost">
          <IconX size={14} />
          Not now
        </button>
      </div>
    </div>
  );
}

function Line({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between text-[11.5px]">
      <span className="text-white/35">{label}</span>
      <span className="tabular-nums text-white/60">{value}</span>
    </div>
  );
}
