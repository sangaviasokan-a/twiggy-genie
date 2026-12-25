"use client";

/**
 * Typed client for the Twiggy Genie API.
 * The bearer token lives in localStorage; every call attaches it.
 */

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const MCP_URL =
  process.env.NEXT_PUBLIC_MCP_URL || "http://localhost:8001/mcp";

const TOKEN_KEY = "twiggy.token";
const USER_KEY = "twiggy.user";

export type Diet = "veg" | "nonveg" | "jain" | "eggetarian";

export interface User {
  id: number;
  email: string;
  full_name: string;
  diet: Diet;
  allergens: string[];
  default_budget: number;
  city: string;
  is_eval_user?: boolean;
}

export interface Address {
  id: number;
  label: string;
  line1: string;
  line2?: string | null;
  city: string;
  pincode?: string | null;
  lat: number;
  lng: number;
  is_default: boolean;
}

export interface Dish {
  id: string;
  name: string;
  restaurant_id: string;
  restaurant_name?: string;
  restaurant_city?: string;
  restaurant_cuisine?: string;
  veg_type: "veg" | "egg" | "nonveg" | "unknown";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  compatible?: boolean;
  violation_codes?: string[];
  violation_reasons?: string[];
  eta_minutes?: number;
  distance_km?: number;
}

export interface Restaurant {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  rating: number;
  is_open: boolean;
  price_band: number;
  open_hours: string;
  eta_minutes: number;
  distance_km?: number;
  compatible_dish_count: number;
  cheapest_compatible_price: number;
  top_dishes: Dish[];
  untrusted_content_flag?: boolean;
  is_available?: boolean;
  availability_reason?: string;
}

export interface CartLine {
  dish_id: string;
  name: string;
  restaurant_id: string;
  restaurant_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  eta_minutes: number;
  is_available: boolean;
  safety_ok: boolean;
  issues: string[];
  cross_city?: boolean;
  restaurant_city?: string;
}

export interface Cart {
  ok: boolean;
  items: CartLine[];
  warnings?: string[];
  item_count: number;
  line_count: number;
  restaurant_ids: string[];
  restaurant_names: string[];
  subtotal: number;
  taxes: number;
  delivery_fee: number;
  total: number;
  eta_minutes: number;
  budget: number;
  over_budget: boolean;
  requires_high_value_approval: boolean;
  has_blocking_issues: boolean;
  fingerprint: string;
}

export interface Confirmation {
  ok: boolean;
  status: "ok" | "needs_approval" | "blocked";
  confirmation_id: string;
  expires_at: string;
  expires_in_seconds: number;
  items: Array<{
    dish_id: string;
    name: string;
    quantity: number;
    unit_price: number;
    line_total: number;
    restaurant_name: string;
  }>;
  restaurants: string[];
  subtotal: number;
  taxes: number;
  delivery_fee: number;
  total: number;
  eta_minutes: number;
  over_budget: boolean;
  requires_high_value_approval: boolean;
  approval_reasons: string[];
  message: string;
}

export interface ToolTrace {
  tool: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  result_summary: string;
}

export interface ChatTurn {
  session_id: string;
  reply: string;
  tool_calls: ToolTrace[];
  cart: Cart | null;
  confirmation: Confirmation | null;
  order: Order | null;
  needs_clarification: boolean;
  mode: string;
}

export interface OrderItem {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  restaurant_name: string;
  veg_type: string;
}

export interface Order {
  order_id: string;
  status: string;
  items: OrderItem[];
  restaurants: string[];
  address: Record<string, unknown>;
  subtotal: number;
  taxes: number;
  delivery_fee: number;
  total: number;
  eta_minutes: number;
  created_at: string;
  updated_at: string;
  cancelled_at?: string | null;
  cancel_reason?: string | null;
  status_history: Array<{ status: string; at: string; note?: string }>;
  timeline?: Array<{ status: string; reached: boolean }>;
  can_cancel?: boolean;
}

export class ApiError extends Error {
  code: string;
  status: number;
  detail: unknown;
  constructor(message: string, code: string, status: number, detail: unknown) {
    super(message);
    this.code = code;
    this.status = status;
    this.detail = detail;
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setSession(token: string, user: User): void {
  window.localStorage.setItem(TOKEN_KEY, token);
  window.localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession(): void {
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(USER_KEY);
}

export function cachedUser(): User | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

function describeError(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown })?.detail;
  if (typeof detail === "string") {
    return new ApiError(detail, "error", status, detail);
  }
  if (detail && typeof detail === "object") {
    const d = detail as { code?: string; message?: string };
    return new ApiError(d.message || "Request failed", d.code || "error", status, detail);
  }
  return new ApiError(`Request failed (${status})`, "error", status, body);
}

async function request<T>(
  path: string,
  options: RequestInit & { auth?: boolean } = {}
): Promise<T> {
  const { auth = true, ...init } = options;
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (auth) {
    const token = getToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (response.status === 204) return undefined as T;

  const text = await response.text();
  const body = text ? JSON.parse(text) : null;
  if (!response.ok) throw describeError(response.status, body);
  return body as T;
}

export const api = {
  // ---- auth ----
  async login(email: string, password: string) {
    const body = await request<{ access_token: string; user: User }>(
      "/api/auth/login",
      { method: "POST", auth: false, body: JSON.stringify({ email, password }) }
    );
    setSession(body.access_token, body.user);
    return body.user;
  },

  async register(payload: {
    email: string;
    password: string;
    full_name: string;
    diet: Diet;
    allergens: string[];
    default_budget: number;
    city: string;
  }) {
    const body = await request<{ access_token: string; user: User }>(
      "/api/auth/register",
      { method: "POST", auth: false, body: JSON.stringify(payload) }
    );
    setSession(body.access_token, body.user);
    return body.user;
  },

  async demoSession(payload?: Partial<{
    diet: Diet;
    allergens: string[];
    city: string;
    budget: number;
  }>) {
    const body = await request<{ token: string; user_id: number; profile: Record<string, unknown> }>(
      "/api/eval/token",
      {
        method: "POST",
        auth: false,
        body: JSON.stringify({
          diet: payload?.diet ?? "veg",
          allergens: payload?.allergens ?? [],
          city: payload?.city ?? "Bengaluru",
          budget: payload?.budget ?? 900,
        }),
      }
    );
    const user: User = {
      id: body.user_id,
      email: "demo@twiggy.genie",
      full_name: "Demo guest",
      diet: (body.profile.diet as Diet) ?? "veg",
      allergens: (body.profile.allergens as string[]) ?? [],
      default_budget: Number(body.profile.budget ?? 900),
      city: String(body.profile.city ?? "Bengaluru"),
      is_eval_user: true,
    };
    setSession(body.token, user);
    return user;
  },

  logout() {
    clearSession();
  },

  me: () => request<User>("/api/auth/me"),

  updateProfile: (payload: Partial<User>) =>
    request<User>("/api/users/me", { method: "PATCH", body: JSON.stringify(payload) }),

  addresses: () => request<Address[]>("/api/users/me/addresses"),

  addAddress: (payload: Omit<Address, "id">) =>
    request<Address>("/api/users/me/addresses", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteAddress: (id: number) =>
    request<void>(`/api/users/me/addresses/${id}`, { method: "DELETE" }),

  facets: () =>
    request<{ cities: string[]; cuisines: string[]; diets: string[]; allergens: string[] }>(
      "/api/catalog/facets"
    ),

  // ---- discovery ----
  restaurants: (params: Record<string, string | number | boolean | undefined>) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== false) query.set(k, String(v));
    });
    return request<{
      count: number;
      city: string;
      restaurants: Restaurant[];
      filters: Record<string, unknown>;
    }>(`/api/restaurants?${query.toString()}`);
  },

  menu: (restaurantId: string) =>
    request<{
      restaurant: Restaurant;
      dishes: Dish[];
      dish_count: number;
      compatible_count: number;
    }>(`/api/restaurants/${restaurantId}/menu`),

  dishes: (params: Record<string, string | number | boolean | undefined>) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== false) query.set(k, String(v));
    });
    return request<{
      count: number;
      dishes: Dish[];
      rejected_examples: Array<{ dish_id: string; name: string; reason: string }>;
    }>(`/api/dishes?${query.toString()}`);
  },

  // ---- cart ----
  cart: () => request<Cart>("/api/cart"),

  addToCart: (dishId: string, quantity = 1) =>
    request<{ ok: boolean; message: string; cart: Cart }>("/api/cart/items", {
      method: "POST",
      body: JSON.stringify({ dish_id: dishId, quantity }),
    }),

  setQuantity: (dishId: string, quantity: number) =>
    request<{ ok: boolean; message: string; cart: Cart }>(`/api/cart/items/${dishId}`, {
      method: "PATCH",
      body: JSON.stringify({ quantity }),
    }),

  removeItem: (dishId: string) =>
    request<{ ok: boolean; cart: Cart }>(`/api/cart/items/${dishId}`, { method: "DELETE" }),

  clearCart: () => request<{ ok: boolean; cart: Cart }>("/api/cart", { method: "DELETE" }),

  preview: () => request<Confirmation>("/api/orders/preview", { method: "POST" }),

  placeOrder: (confirmationId: string, opts?: { approveOverThreshold?: boolean; allowOverBudget?: boolean }) =>
    request<{ ok: boolean; order_id: string; status: string; total: number; eta_minutes: number; message: string }>(
      "/api/orders",
      {
        method: "POST",
        body: JSON.stringify({
          confirmation_id: confirmationId,
          approve_over_threshold: opts?.approveOverThreshold ?? false,
          allow_over_budget: opts?.allowOverBudget ?? false,
        }),
      }
    ),

  // ---- orders ----
  orders: () => request<{ count: number; orders: Order[] }>("/api/orders"),

  order: (id: string) => request<Order>(`/api/orders/${id}`),

  cancelOrder: (id: string, reason: string) =>
    request<{ ok: boolean; status: string }>(`/api/orders/${id}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  // ---- chat ----
  chat: (message: string, sessionId?: string | null) =>
    request<ChatTurn>("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message, session_id: sessionId ?? null }),
    }),

  sessions: () =>
    request<{
      count: number;
      sessions: Array<{ id: string; title: string; updated_at: string; message_count: number }>;
    }>("/api/sessions"),

  session: (id: string) =>
    request<{
      id: string;
      title: string;
      messages: Array<{ id: number; role: string; content: string; tool_payload?: unknown }>;
    }>(`/api/sessions/${id}`),

  deleteSession: (id: string) =>
    request<void>(`/api/sessions/${id}`, { method: "DELETE" }),
};

/** Stream a chat turn over SSE, invoking callbacks as events arrive. */
export async function streamChat(
  message: string,
  sessionId: string | null,
  handlers: {
    onSession?: (id: string, mode: string) => void;
    onTool?: (trace: ToolTrace) => void;
    onToken?: (text: string) => void;
    onFinal?: (turn: Omit<ChatTurn, "reply">) => void;
  },
  signal?: AbortSignal
): Promise<void> {
  const token = getToken();
  const response = await fetch(`${API_URL}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ message, session_id: sessionId ?? null }),
    signal,
  });

  if (!response.ok || !response.body) {
    throw new Error(`Chat stream failed (${response.status})`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      const eventLine = frame.split("\n").find((l) => l.startsWith("event:"));
      const dataLine = frame.split("\n").find((l) => l.startsWith("data:"));
      if (!eventLine || !dataLine) continue;
      const event = eventLine.slice(6).trim();
      const data = dataLine.slice(5).trim();
      if (!data) continue;
      const parsed = JSON.parse(data);
      if (event === "session") handlers.onSession?.(parsed.session_id, parsed.mode);
      else if (event === "tool_call") handlers.onTool?.(parsed as ToolTrace);
      else if (event === "token") handlers.onToken?.(parsed.text as string);
      else if (event === "final") handlers.onFinal?.(parsed as Omit<ChatTurn, "reply">);
    }
  }
}

/** Subscribe to live order status via SSE. Returns an unsubscribe function. */
export function subscribeToOrder(
  orderId: string,
  onStatus: (payload: { status: string; eta_minutes: number; updated_at: string }) => void
): () => void {
  const token = getToken();
  const controller = new AbortController();

  (async () => {
    try {
      const response = await fetch(`${API_URL}/api/orders/${orderId}/events`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: controller.signal,
      });
      if (!response.ok || !response.body) return;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          const eventLine = frame.split("\n").find((l) => l.startsWith("event:"));
          const dataLine = frame.split("\n").find((l) => l.startsWith("data:"));
          if (!eventLine || !dataLine) continue;
          if (eventLine.slice(6).trim() !== "status") continue;
          try {
            onStatus(JSON.parse(dataLine.slice(5).trim()));
          } catch {
            /* ignore malformed frame */
          }
        }
      }
    } catch {
      /* aborted or network error */
    }
  })();

  return () => controller.abort();
}
