"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { IconArrow, IconCheck, IconClock, IconPin, IconX } from "@/components/icons";
import { api, subscribeToOrder, type Order } from "@/lib/api";
import { clockTime, orderStatusLabel, rupees, rupeesExact, statusTone } from "@/lib/format";
import { useSession } from "@/lib/session";

const STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

export default function OrderDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const { user, ready } = useSession();
  const orderId = params?.id as string;

  const [order, setOrder] = useState<Order | null>(null);
  const [loading, setLoading] = useState(true);
  const [live, setLive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  const load = useCallback(async () => {
    if (!orderId) return;
    try {
      setOrder(await api.order(orderId));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  // Live tracking over SSE.
  useEffect(() => {
    if (!order || !user) return;
    if (["DELIVERED", "CANCELLED"].includes(order.status)) return;
    setLive(true);
    const unsubscribe = subscribeToOrder(order.order_id, () => {
      void load();
    });
    return () => {
      unsubscribe();
      setLive(false);
    };
  }, [order?.order_id, order?.status, user, load]);

  const cancel = async () => {
    if (!order) return;
    setCancelling(true);
    try {
      await api.cancelOrder(order.order_id, "Cancelled by customer");
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setCancelling(false);
    }
  };

  if (!ready || !user || loading) {
    return (
      <div className="relative z-10 flex h-dvh items-center justify-center text-[13px] text-white/35">
        Loading order…
      </div>
    );
  }

  if (!order) {
    return (
      <div className="relative z-10 flex h-dvh items-center justify-center">
        <div className="text-center">
          <p className="text-[14px] text-white/60">{error ?? "Order not found."}</p>
          <Link href="/orders" className="btn btn-ghost mt-4">
            Back to orders
          </Link>
        </div>
      </div>
    );
  }

  const cancelled = order.status === "CANCELLED";
  const currentStep = STEPS.indexOf(order.status);

  return (
    <div className="relative z-10 flex h-dvh overflow-hidden">
      <div className="hidden lg:block">
        <Sidebar />
      </div>

      <main className="min-w-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8">
        <div className="mx-auto max-w-[720px]">
          <Link
            href="/orders"
            className="inline-flex items-center gap-1.5 text-[12px] text-white/35 transition hover:text-white/70"
          >
            <IconArrow size={12} className="rotate-180" />
            All orders
          </Link>

          <div className="mt-3 flex items-start justify-between gap-3">
            <div>
              <h1 className="font-mono text-[20px] font-semibold text-white">{order.order_id}</h1>
              <p className="mt-0.5 text-[11.5px] text-white/35">
                Placed {clockTime(order.created_at)} · {order.restaurants?.join(" · ")}
              </p>
            </div>
            <div className="flex flex-col items-end gap-1.5">
              <span
                className={
                  statusTone(order.status) === "mint"
                    ? "chip chip-mint"
                    : statusTone(order.status) === "coral"
                    ? "chip chip-coral"
                    : statusTone(order.status) === "amber"
                    ? "chip chip-amber"
                    : "chip"
                }
              >
                {orderStatusLabel(order.status)}
              </span>
              {live && !cancelled && (
                <span className="flex items-center gap-1 text-[10px] text-mint">
                  <span className="h-1.5 w-1.5 animate-pulseSoft rounded-full bg-mint" />
                  live
                </span>
              )}
            </div>
          </div>

          {/* ETA banner */}
          {!cancelled && (
            <div className="mt-4 overflow-hidden rounded-xl3 border border-amber-glow/25 bg-gradient-to-r from-amber-glow/[0.1] to-transparent p-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-[10.5px] uppercase tracking-[0.1em] text-amber-glow/70">
                    {order.status === "DELIVERED" ? "Delivered" : "Estimated arrival"}
                  </p>
                  <p className="mt-0.5 text-[24px] font-semibold tracking-tight text-white">
                    {order.status === "DELIVERED" ? "Enjoy your meal" : `${order.eta_minutes} min`}
                  </p>
                </div>
                <span className="flex h-10 w-10 items-center justify-center rounded-full bg-amber-glow/15 text-amber-glow">
                  <IconClock size={18} />
                </span>
              </div>
            </div>
          )}

          {/* Timeline */}
          <div className="panel mt-3 p-4">
            <p className="label">Timeline</p>
            <div className="mt-3 space-y-0">
              {STEPS.map((step, index) => {
                const reached = cancelled ? index === 0 : index <= currentStep;
                const isCurrent = !cancelled && index === currentStep;
                const stamp = order.status_history?.find((entry) => entry.status === step);
                return (
                  <div key={step} className="flex gap-3">
                    <div className="flex flex-col items-center">
                      <span
                        className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition ${
                          reached
                            ? "border-mint/50 bg-mint/15 text-mint"
                            : "border-white/[0.1] bg-white/[0.03] text-white/20"
                        } ${isCurrent ? "ring-2 ring-mint/25" : ""}`}
                      >
                        {reached ? <IconCheck size={10} /> : <span className="h-1 w-1 rounded-full bg-current" />}
                      </span>
                      {index < STEPS.length - 1 && (
                        <span
                          className={`my-0.5 h-7 w-px ${
                            index < currentStep && !cancelled ? "bg-mint/35" : "bg-white/[0.07]"
                          }`}
                        />
                      )}
                    </div>
                    <div className="pb-1">
                      <p
                        className={`text-[12.5px] ${
                          isCurrent ? "font-semibold text-white" : reached ? "text-white/70" : "text-white/30"
                        }`}
                      >
                        {orderStatusLabel(step)}
                      </p>
                      <p className="text-[10.5px] text-white/25">
                        {stamp ? clockTime(stamp.at) : reached ? "—" : "pending"}
                      </p>
                    </div>
                  </div>
                );
              })}
              {cancelled && (
                <div className="flex gap-3">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-coral/50 bg-coral/15 text-coral">
                    <IconX size={10} />
                  </span>
                  <div>
                    <p className="text-[12.5px] font-semibold text-coral">Cancelled</p>
                    <p className="text-[10.5px] text-white/25">
                      {order.cancel_reason || "Cancelled"} ·{" "}
                      {order.cancelled_at ? clockTime(order.cancelled_at) : ""}
                    </p>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Items */}
          <div className="panel mt-3 p-4">
            <p className="label">Items</p>
            <div className="mt-2.5 space-y-2">
              {order.items.map((item) => (
                <div key={`${item.dish_id}-${item.name}`} className="flex items-baseline justify-between gap-3">
                  <span className="min-w-0 truncate text-[12.5px] text-white/80">
                    <span className="tabular-nums text-white/35">{item.quantity}×</span> {item.name}
                  </span>
                  <span className="shrink-0 text-[12.5px] tabular-nums text-white/60">
                    {rupees(item.line_total)}
                  </span>
                </div>
              ))}
            </div>
            <div className="hairline my-3" />
            <div className="space-y-1">
              <Row label="Subtotal" value={rupeesExact(order.subtotal)} />
              <Row label="Taxes" value={rupeesExact(order.taxes)} />
              <Row label="Delivery" value={order.delivery_fee === 0 ? "Free" : rupeesExact(order.delivery_fee)} />
              <div className="flex items-baseline justify-between pt-1">
                <span className="text-[12.5px] font-medium text-white/70">Total paid</span>
                <span className="text-[16px] font-semibold tabular-nums text-white">{rupees(order.total)}</span>
              </div>
            </div>
          </div>

          {/* Address */}
          {order.address && (
            <div className="panel mt-3 flex items-start gap-2.5 p-4">
              <IconPin size={14} className="mt-0.5 shrink-0 text-white/30" />
              <div className="min-w-0">
                <p className="label">Delivering to</p>
                <p className="mt-0.5 truncate text-[12.5px] text-white/70">
                  {String(order.address.line1 ?? "")}
                </p>
                <p className="text-[11px] text-white/30">
                  {String(order.address.city ?? "")}
                  {order.address.pincode ? ` · ${String(order.address.pincode)}` : ""}
                </p>
              </div>
            </div>
          )}

          {error && <p className="mt-3 text-[11.5px] text-coral">{error}</p>}

          {order.can_cancel && (
            <button onClick={cancel} disabled={cancelling} className="btn btn-danger mt-4 w-full">
              <IconX size={14} />
              {cancelling ? "Cancelling…" : "Cancel this order"}
            </button>
          )}
        </div>
      </main>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between text-[11.5px]">
      <span className="text-white/35">{label}</span>
      <span className="tabular-nums text-white/60">{value}</span>
    </div>
  );
}
