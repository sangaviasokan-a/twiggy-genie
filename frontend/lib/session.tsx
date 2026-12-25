"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";
import {
  api,
  cachedUser,
  clearSession,
  getToken,
  type Cart,
  type User,
} from "./api";

interface SessionValue {
  user: User | null;
  ready: boolean;
  cart: Cart | null;
  refreshCart: () => Promise<void>;
  setUser: (user: User) => void;
  signOut: () => void;
  cartCount: number;
}

const SessionContext = createContext<SessionValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [user, setUserState] = useState<User | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [ready, setReady] = useState(false);

  // Hydrate from localStorage, then verify the token against the API.
  useEffect(() => {
    const token = getToken();
    const cached = cachedUser();
    if (!token) {
      setReady(true);
      return;
    }
    if (cached) setUserState(cached);
    api
      .me()
      .then((live) => setUserState(live))
      .catch(() => {
        clearSession();
        setUserState(null);
      })
      .finally(() => setReady(true));
  }, []);

  const refreshCart = useCallback(async () => {
    if (!getToken()) {
      setCart(null);
      return;
    }
    try {
      setCart(await api.cart());
    } catch {
      setCart(null);
    }
  }, []);

  useEffect(() => {
    if (ready && user) void refreshCart();
  }, [ready, user, refreshCart]);

  const setUser = useCallback((next: User) => {
    setUserState(next);
    if (typeof window !== "undefined") {
      window.localStorage.setItem("twiggy.user", JSON.stringify(next));
    }
  }, []);

  const signOut = useCallback(() => {
    api.logout();
    setUserState(null);
    setCart(null);
    router.push("/login");
  }, [router]);

  const value = useMemo<SessionValue>(
    () => ({
      user,
      ready,
      cart,
      refreshCart,
      setUser,
      signOut,
      cartCount: cart?.item_count ?? 0,
    }),
    [user, ready, cart, refreshCart, setUser, signOut]
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside <SessionProvider>");
  return ctx;
}
