"use client";

import { useEffect, useRef, useState } from "react";
import type { ChatTurn, Confirmation, Order, ToolTrace } from "@/lib/api";
import { renderMarkdown, rupees } from "@/lib/format";
import { ConfirmationCard } from "./ConfirmationCard";
import { ToolTraceList } from "./ToolTrace";
import {
  IconArrow,
  IconCheck,
  IconClock,
  IconSend,
  IconSparkle,
  TwiggyMark,
} from "./icons";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  traces?: ToolTrace[];
  confirmation?: Confirmation | null;
  order?: Order | null;
  streaming?: boolean;
  mode?: string;
}

const SUGGESTIONS = [
  "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian",
  "Get me a light Jain lunch",
  "Chicken biryani for two",
  "A dessert under ₹150 without tree nuts",
  "Chinese food, I'm allergic to soy",
];

export function ChatView({
  messages,
  busy,
  onSend,
  onConfirmOrder,
  onDismissConfirmation,
  confirming,
  user,
}: {
  messages: ChatMessage[];
  busy: boolean;
  onSend: (text: string) => void;
  onConfirmOrder: (confirmation: Confirmation, opts: { approveOverThreshold: boolean; allowOverBudget: boolean }) => void;
  onDismissConfirmation: () => void;
  confirming: boolean;
  user: { full_name: string; diet: string; city: string; allergens: string[] } | null;
}) {
  const [draft, setDraft] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    const node = textareaRef.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 160)}px`;
  }, [draft]);

  const submit = () => {
    const text = draft.trim();
    if (!text || busy) return;
    setDraft("");
    onSend(text);
  };

  const isEmpty = messages.length === 0;

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col">
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[760px] px-5 py-6 sm:px-8">
          {isEmpty ? (
            <Welcome name={user?.full_name} onPick={onSend} />
          ) : (
            <div className="space-y-5">
              {messages.map((message) => (
                <MessageRow
                  key={message.id}
                  message={message}
                  onConfirmOrder={onConfirmOrder}
                  onDismissConfirmation={onDismissConfirmation}
                  confirming={confirming}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Composer */}
      <div className="border-t border-white/[0.06] bg-gradient-to-t from-black/50 to-transparent px-4 pb-4 pt-3 sm:px-8">
        <div className="mx-auto w-full max-w-[760px]">
          <div className="group relative rounded-2xl border border-white/[0.09] bg-white/[0.035] p-1.5 transition focus-within:border-amber-glow/40 focus-within:bg-white/[0.055] focus-within:shadow-[0_0_0_3px_rgba(245,179,90,0.09)]">
            <div className="flex items-end gap-2">
              <textarea
                ref={textareaRef}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    submit();
                  }
                }}
                rows={1}
                placeholder="Ask Genie for something…"
                aria-label="Message Genie"
                className="max-h-40 min-h-[38px] flex-1 resize-none bg-transparent px-2.5 py-2 text-[13.5px] leading-relaxed text-white placeholder:text-white/25 focus:outline-none"
              />
              <button
                onClick={submit}
                disabled={busy || !draft.trim()}
                aria-label="Send message"
                className="btn btn-primary h-9 w-9 shrink-0 !p-0"
              >
                {busy ? (
                  <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-black/25 border-t-black/80" />
                ) : (
                  <IconSend size={15} />
                )}
              </button>
            </div>
          </div>
          <div className="mt-1.5 flex items-center justify-between px-1">
            <p className="text-[10px] text-white/25">
              Dietary &amp; allergen rules are enforced server-side — not just by the model.
            </p>
            <p className="hidden text-[10px] text-white/20 sm:block">Enter to send · Shift+Enter for a new line</p>
          </div>
        </div>
      </div>
    </div>
  );
}

function Welcome({ name, onPick }: { name?: string; onPick: (text: string) => void }) {
  return (
    <div className="animate-rise pt-6 sm:pt-12">
      <div className="flex items-center gap-3">
        <TwiggyMark size={44} />
        <div>
          <h1 className="display text-[30px] leading-tight text-white sm:text-[38px]">
            What are you <span className="gradient-text">craving</span>
            {name ? `, ${name.split(" ")[0]}` : ""}?
          </h1>
          <p className="mt-1 text-[12.5px] text-white/40">
            Tell me a dish, a budget, a craving — I&apos;ll handle the rest.
          </p>
        </div>
      </div>

      <div className="mt-7 grid gap-2 sm:grid-cols-2">
        {SUGGESTIONS.map((suggestion, index) => (
          <button
            key={suggestion}
            onClick={() => onPick(suggestion)}
            style={{ animationDelay: `${index * 45}ms` }}
            className="panel panel-hover animate-rise group flex items-start gap-2.5 p-3 text-left"
          >
            <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-white/[0.05] text-amber-glow/70 transition group-hover:bg-amber-glow/15 group-hover:text-amber-glow">
              <IconSparkle size={12} />
            </span>
            <span className="flex-1 text-[12.5px] leading-relaxed text-white/60 transition group-hover:text-white/85">
              {suggestion}
            </span>
            <IconArrow
              size={13}
              className="mt-1 shrink-0 text-white/15 transition group-hover:translate-x-0.5 group-hover:text-amber-glow"
            />
          </button>
        ))}
      </div>

      <div className="mt-7 flex flex-wrap items-center gap-2 rounded-xl2 border border-white/[0.06] bg-white/[0.02] p-3">
        <span className="chip chip-mint">
          <IconCheck size={10} /> Allergen-safe
        </span>
        <span className="chip">
          <IconClock size={10} /> Real ETAs
        </span>
        <span className="chip">
          <IconSparkle size={10} /> 8 MCP tools
        </span>
        <span className="ml-auto text-[10.5px] text-white/25">
          Works from Claude, ChatGPT &amp; Gemini too
        </span>
      </div>
    </div>
  );
}

function MessageRow({
  message,
  onConfirmOrder,
  onDismissConfirmation,
  confirming,
}: {
  message: ChatMessage;
  onConfirmOrder: (confirmation: Confirmation, opts: { approveOverThreshold: boolean; allowOverBudget: boolean }) => void;
  onDismissConfirmation: () => void;
  confirming: boolean;
}) {
  if (message.role === "user") {
    return (
      <div className="animate-rise flex justify-end">
        <div className="max-w-[86%] rounded-2xl rounded-br-md bg-gradient-to-br from-amber-glow/20 to-amber-glow/[0.08] px-3.5 py-2.5 text-[13.5px] leading-relaxed text-white/95 ring-1 ring-inset ring-amber-glow/20">
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className="animate-rise flex gap-3">
      <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/[0.05] ring-1 ring-inset ring-white/[0.07]">
        <TwiggyMark size={18} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 pb-1">
          <span className="text-[11.5px] font-semibold text-white/70">Genie</span>
          {message.mode && (
            <span className="rounded-full bg-white/[0.05] px-1.5 py-[1px] text-[9.5px] font-medium uppercase tracking-wide text-white/30">
              {message.mode === "llm" ? "LLM" : "Planner"}
            </span>
          )}
        </div>

        {message.traces && message.traces.length > 0 && (
          <ToolTraceList traces={message.traces} />
        )}

        <div
          className={`prose-chat mt-1.5 ${message.streaming ? "caret" : ""}`}
          dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content || "") }}
        />

        {message.order && <OrderPlacedCard order={message.order} />}

        {message.confirmation && !message.order && (
          <div className="mt-3">
            <ConfirmationCard
              confirmation={message.confirmation}
              busy={confirming}
              onConfirm={(opts) => onConfirmOrder(message.confirmation!, opts)}
              onDismiss={onDismissConfirmation}
            />
          </div>
        )}
      </div>
    </div>
  );
}

function OrderPlacedCard({ order }: { order: Order }) {
  return (
    <div className="mt-3 overflow-hidden rounded-xl2 border border-mint/25 bg-mint/[0.06]">
      <div className="flex items-center gap-2 border-b border-mint/15 px-3.5 py-2">
        <span className="flex h-5 w-5 items-center justify-center rounded-full bg-mint/20 text-mint">
          <IconCheck size={11} />
        </span>
        <span className="text-[12px] font-semibold text-white/85">
          Order {order.order_id} placed
        </span>
        <span className="ml-auto chip chip-mint">
          <IconClock size={10} /> {order.eta_minutes} min
        </span>
      </div>
      <div className="flex items-center justify-between px-3.5 py-2">
        <span className="text-[11.5px] text-white/50">
          {order.items.reduce((sum, item) => sum + item.quantity, 0)} items ·{" "}
          {order.restaurants?.join(", ")}
        </span>
        <span className="text-[13px] font-semibold tabular-nums text-white">
          {rupees(order.total)}
        </span>
      </div>
    </div>
  );
}
