"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ChatView, type ChatMessage } from "@/components/ChatView";
import { CartPanel } from "@/components/CartPanel";
import { Sidebar } from "@/components/Sidebar";
import {
  api,
  streamChat,
  type Confirmation,
  type Order,
  type ToolTrace,
} from "@/lib/api";
import { rupees } from "@/lib/format";
import { useSession } from "@/lib/session";
import { IconSparkle } from "@/components/icons";

const uid = () => Math.random().toString(36).slice(2, 10);

export default function ChatPage() {
  const router = useRouter();
  const { user, ready, cart, refreshCart } = useSession();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [cartBusy, setCartBusy] = useState(false);
  const [historyKey, setHistoryKey] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [railOpen, setRailOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  // Load a conversation from ?session=
  useEffect(() => {
    if (!user) return;
    const params = new URLSearchParams(window.location.search);
    const requested = params.get("session");
    if (!requested) return;
    setSessionId(requested);
    api
      .session(requested)
      .then((session) => {
        setMessages(
          session.messages
            .filter((m) => m.role === "user" || m.role === "assistant")
            .map((m) => ({
              id: String(m.id),
              role: m.role as "user" | "assistant",
              content: m.content,
            }))
        );
      })
      .catch(() => setError("Could not load that conversation."));
  }, [user]);

  const resetChat = useCallback(() => {
    abortRef.current?.abort();
    setMessages([]);
    setSessionId(null);
    setError(null);
    if (typeof window !== "undefined") {
      window.history.replaceState({}, "", "/");
    }
  }, []);

  const send = useCallback(
    async (text: string) => {
      if (!text.trim() || busy) return;
      setError(null);
      setBusy(true);

      const userMessage: ChatMessage = { id: uid(), role: "user", content: text };
      const assistantId = uid();
      const placeholder: ChatMessage = {
        id: assistantId,
        role: "assistant",
        content: "",
        streaming: true,
        traces: [],
      };
      setMessages((prev) => [...prev, userMessage, placeholder]);

      const controller = new AbortController();
      abortRef.current = controller;

      const patch = (updater: (message: ChatMessage) => ChatMessage) =>
        setMessages((prev) =>
          prev.map((message) => (message.id === assistantId ? updater(message) : message))
        );

      try {
        await streamChat(
          text,
          sessionId,
          {
            onSession: (id, mode) => {
              setSessionId(id);
              patch((message) => ({ ...message, mode }));
            },
            onTool: (trace: ToolTrace) =>
              patch((message) => ({ ...message, traces: [...(message.traces ?? []), trace] })),
            onToken: (chunk) =>
              patch((message) => ({ ...message, content: message.content + chunk })),
            onFinal: (turn) => {
              patch((message) => ({
                ...message,
                streaming: false,
                confirmation: turn.confirmation ?? null,
                order: (turn.order as Order | null) ?? null,
              }));
              setHistoryKey((key) => key + 1);
              void refreshCart();
            },
          },
          controller.signal
        );
      } catch (err) {
        if ((err as Error).name === "AbortError") return;
        patch((message) => ({
          ...message,
          streaming: false,
          content:
            message.content ||
            "I couldn't reach the kitchen just now. Check that the API is running and try again.",
        }));
        setError((err as Error).message);
      } finally {
        setBusy(false);
        abortRef.current = null;
      }
    },
    [busy, sessionId, refreshCart]
  );

  const confirmOrder = useCallback(
    async (
      confirmation: Confirmation,
      opts: { approveOverThreshold: boolean; allowOverBudget: boolean }
    ) => {
      setConfirming(true);
      try {
        const placed = await api.placeOrder(confirmation.confirmation_id, opts);
        const order = await api.order(placed.order_id).catch(() => null);
        setMessages((prev) => [
          ...prev.map((message) =>
            message.confirmation?.confirmation_id === confirmation.confirmation_id
              ? { ...message, confirmation: null }
              : message
          ),
          {
            id: uid(),
            role: "assistant",
            content: `Order **${placed.order_id}** is placed — ${rupees(
              placed.total
            )}, arriving in about **${placed.eta_minutes} minutes**. I'll keep tracking it.`,
            order: order ?? undefined,
          },
        ]);
        void refreshCart();
        setHistoryKey((key) => key + 1);
      } catch (err) {
        setError((err as Error).message);
      } finally {
        setConfirming(false);
      }
    },
    [refreshCart]
  );

  const dismissConfirmation = useCallback(() => {
    setMessages((prev) => prev.map((message) => ({ ...message, confirmation: null })));
  }, []);

  const changeQuantity = useCallback(
    async (dishId: string, quantity: number) => {
      setCartBusy(true);
      try {
        if (quantity <= 0) await api.removeItem(dishId);
        else await api.setQuantity(dishId, quantity);
        await refreshCart();
      } catch (err) {
        setError((err as Error).message);
      } finally {
        setCartBusy(false);
      }
    },
    [refreshCart]
  );

  const removeItem = useCallback(
    async (dishId: string) => {
      setCartBusy(true);
      try {
        await api.removeItem(dishId);
        await refreshCart();
      } catch (err) {
        setError((err as Error).message);
      } finally {
        setCartBusy(false);
      }
    },
    [refreshCart]
  );

  const previewFromCart = useCallback(async () => {
    setCartBusy(true);
    try {
      const preview = await api.preview();
      setMessages((prev) => [
        ...prev,
        {
          id: uid(),
          role: "assistant",
          content: preview.message || "Here's your preview. Confirm to place it.",
          confirmation: preview,
        },
      ]);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setCartBusy(false);
    }
  }, []);

  const clearCart = useCallback(async () => {
    setCartBusy(true);
    try {
      await api.clearCart();
      await refreshCart();
    } finally {
      setCartBusy(false);
    }
  }, [refreshCart]);

  if (!ready || !user) {
    return (
      <div className="relative z-10 flex h-dvh items-center justify-center">
        <div className="flex items-center gap-2.5 text-white/40">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/15 border-t-amber-glow" />
          <span className="text-[13px]">Waking up Genie…</span>
        </div>
      </div>
    );
  }

  return (
    <div className="relative z-10 flex h-dvh overflow-hidden">
      <div className="hidden lg:block">
        <Sidebar onNewChat={resetChat} refreshKey={historyKey} />
      </div>

      <main className="flex min-w-0 flex-1 flex-col">
        {/* Mobile top bar */}
        <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-2.5 lg:hidden">
          <button onClick={() => setRailOpen(true)} className="btn btn-ghost !py-1.5 !text-[12px]">
            Cart · {cart?.item_count ?? 0}
          </button>
          <span className="text-[12px] font-semibold text-white/70">Twiggy Genie</span>
          <button onClick={resetChat} className="btn btn-ghost !py-1.5 !text-[12px]">
            New
          </button>
        </div>

        <div className="flex min-h-0 flex-1">
          <ChatView
            messages={messages}
            busy={busy}
            onSend={send}
            onConfirmOrder={confirmOrder}
            onDismissConfirmation={dismissConfirmation}
            confirming={confirming}
            user={user}
          />

          {/* Live cart rail */}
          <aside className="hidden w-[332px] shrink-0 flex-col border-l border-white/[0.06] bg-black/20 p-3.5 xl:flex">
            <CartPanel
              cart={cart}
              busy={cartBusy}
              onQuantity={changeQuantity}
              onRemove={removeItem}
              onPreview={previewFromCart}
              onClear={clearCart}
            />
          </aside>
        </div>

        {error && (
          <div className="flex items-center gap-2 border-t border-coral/25 bg-coral/[0.08] px-4 py-2">
            <IconSparkle size={12} className="text-coral" />
            <p className="flex-1 truncate text-[11.5px] text-coral/90">{error}</p>
            <button onClick={() => setError(null)} className="text-[11px] text-coral/60 hover:text-coral">
              Dismiss
            </button>
          </div>
        )}
      </main>

      {/* Mobile cart drawer */}
      {railOpen && (
        <div className="fixed inset-0 z-50 flex xl:hidden">
          <div
            className="absolute inset-0 bg-black/70 backdrop-blur-sm"
            onClick={() => setRailOpen(false)}
          />
          <div className="glass-strong relative ml-auto flex h-full w-[88%] max-w-[360px] flex-col p-4">
            <button
              onClick={() => setRailOpen(false)}
              className="mb-2 self-end text-[12px] text-white/40 hover:text-white"
            >
              Close
            </button>
            <CartPanel
              cart={cart}
              busy={cartBusy}
              onQuantity={changeQuantity}
              onRemove={removeItem}
              onPreview={previewFromCart}
              onClear={clearCart}
            />
          </div>
        </div>
      )}
    </div>
  );
}
