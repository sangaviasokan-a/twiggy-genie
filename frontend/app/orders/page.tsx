"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { IconArrow, IconClock, IconReceipt } from "@/components/icons";
import { api, type Order } from "@/lib/api";
import { orderStatusLabel, relativeTime, rupees, statusTone } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function OrdersPage() {
  const router = useRouter();
  const { user, ready } = useSession();
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.orders();
      setOrders(data.orders);
    } catch {
      setOrders([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!ready || !user) {
    return (
      <div className="relative z-10 flex h-dvh items-center justify-center text-[13px] text-white/35">
        Loading…
      </div>
    );
  }

  return (
    <div className="relative z-10 flex h-dvh overflow-hidden">
      <div className="hidden lg:block">
        <Sidebar />
      </div>

      <main className="min-w-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8">
        <div className="mx-auto max-w-[820px]">
          <div className="flex items-end justify-between">
            <div>
              <h1 className="display text-[27px] text-white">My orders</h1>
              <p className="mt-0.5 text-[12px] text-white/35">
                {orders.length} order{orders.length === 1 ? "" : "s"} placed
              </p>
            </div>
            <button onClick={load} className="btn btn-ghost !text-[12px]">
              Refresh
            </button>
          </div>

          <div className="mt-5 space-y-2.5">
            {loading &&
              Array.from({ length: 3 }).map((_, index) => (
                <div key={index} className="skeleton h-[92px]" />
              ))}

            {!loading && orders.length === 0 && (
              <div className="panel flex flex-col items-center gap-3 px-6 py-14 text-center">
                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-white/[0.04] text-white/25">
                  <IconReceipt size={20} />
                </span>
                <p className="text-[13.5px] text-white/60">No orders yet.</p>
                <p className="max-w-xs text-[12px] leading-relaxed text-white/30">
                  Ask Genie for something and confirm the preview to place your first order.
                </p>
                <Link href="/" className="btn btn-primary mt-1">
                  Talk to Genie
                </Link>
              </div>
            )}

            {orders.map((order) => (
              <Link
                key={order.order_id}
                href={`/orders/${order.order_id}`}
                className="panel panel-hover block p-3.5"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[12.5px] font-semibold text-white/90">
                        {order.order_id}
                      </span>
                      <StatusChip status={order.status} />
                    </div>
                    <p className="mt-1 truncate text-[12px] text-white/45">
                      {order.items
                        .slice(0, 2)
                        .map((item) => `${item.quantity}× ${item.name}`)
                        .join(", ")}
                      {order.items.length > 2 ? ` +${order.items.length - 2} more` : ""}
                    </p>
                    <p className="mt-0.5 text-[10.5px] text-white/25">
                      {order.restaurants?.join(" · ")} · {relativeTime(order.created_at)}
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <span className="text-[14px] font-semibold tabular-nums text-white">
                      {rupees(order.total)}
                    </span>
                    <span className="flex items-center gap-1 text-[10.5px] text-white/30">
                      <IconClock size={10} />
                      {order.eta_minutes} min
                      <IconArrow size={11} />
                    </span>
                  </div>
                </div>
              </Link>
            ))}
          </div>
        </div>
      </main>
    </div>
  );
}

function StatusChip({ status }: { status: string }) {
  const tone = statusTone(status);
  const cls =
    tone === "mint"
      ? "chip chip-mint"
      : tone === "coral"
      ? "chip chip-coral"
      : tone === "amber"
      ? "chip chip-amber"
      : "chip";
  return <span className={cls}>{orderStatusLabel(status)}</span>;
}
