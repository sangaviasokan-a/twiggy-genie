"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { CartPanel } from "@/components/CartPanel";
import {
  IconAlert,
  IconClock,
  IconFlame,
  IconLeaf,
  IconPin,
  IconPlus,
  IconStar,
  IconX,
} from "@/components/icons";
import { api, type Dish, type Restaurant, type User } from "@/lib/api";
import { cuisineTile, dietLabel, priceBand, rupees, spiceLabel } from "@/lib/format";
import { useSession } from "@/lib/session";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = [
  { value: "", label: "Any" },
  { value: "veg", label: "Veg" },
  { value: "nonveg", label: "Non-veg" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Egg" },
];

export default function DiscoverPage() {
  const router = useRouter();
  const { user, ready, cart, refreshCart } = useSession();

  const [city, setCity] = useState("Bengaluru");
  const [cuisine, setCuisine] = useState("");
  const [diet, setDiet] = useState("");
  const [maxEta, setMaxEta] = useState(60);
  const [query, setQuery] = useState("");
  const [cuisines, setCuisines] = useState<string[]>([]);
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [loading, setLoading] = useState(true);
  const [openRestaurant, setOpenRestaurant] = useState<Restaurant | null>(null);
  const [menu, setMenu] = useState<{ dishes: Dish[]; compatible_count: number } | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyDish, setBusyDish] = useState<string | null>(null);

  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  useEffect(() => {
    if (user) setCity(user.city);
  }, [user]);

  useEffect(() => {
    api.facets().then((data) => setCuisines(data.cuisines)).catch(() => setCuisines([]));
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.restaurants({
        city,
        cuisine: cuisine || undefined,
        diet: diet || undefined,
        max_eta_minutes: maxEta,
        q: query || undefined,
        limit: 30,
      });
      setRestaurants(data.restaurants);
    } catch {
      setRestaurants([]);
    } finally {
      setLoading(false);
    }
  }, [city, cuisine, diet, maxEta, query]);

  useEffect(() => {
    if (!user) return;
    const timer = setTimeout(() => void load(), 220);
    return () => clearTimeout(timer);
  }, [user, load]);

  const openMenu = async (restaurant: Restaurant) => {
    setOpenRestaurant(restaurant);
    setMenuLoading(true);
    setMenu(null);
    try {
      const data = await api.menu(restaurant.id);
      setMenu({ dishes: data.dishes, compatible_count: data.compatible_count });
    } catch {
      setMenu(null);
    } finally {
      setMenuLoading(false);
    }
  };

  const addDish = async (dish: Dish) => {
    setBusyDish(dish.id);
    try {
      const result = await api.addToCart(dish.id, 1);
      setNotice(result.message);
      await refreshCart();
      setTimeout(() => setNotice(null), 2600);
    } catch (err) {
      setNotice((err as Error).message);
      setTimeout(() => setNotice(null), 4200);
    } finally {
      setBusyDish(null);
    }
  };

  const cuisineOptions = useMemo(() => ["", ...cuisines], [cuisines]);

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

      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Header + filters */}
        <header className="border-b border-white/[0.06] px-5 py-4 sm:px-7">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h1 className="display text-[26px] text-white">Discover</h1>
              <p className="mt-0.5 text-[12px] text-white/35">
                {restaurants.length} kitchens in {city} that can serve a{" "}
                {dietLabel(diet || user.diet).toLowerCase()} profile
              </p>
            </div>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search restaurants or cuisines"
              className="field max-w-[260px]"
            />
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <select value={city} onChange={(e) => setCity(e.target.value)} className="field w-auto !py-1.5 !text-[12px]">
              {CITIES.map((option) => (
                <option key={option} value={option} className="bg-ink-850">
                  {option}
                </option>
              ))}
            </select>

            <select
              value={cuisine}
              onChange={(e) => setCuisine(e.target.value)}
              className="field w-auto !py-1.5 !text-[12px]"
            >
              {cuisineOptions.map((option) => (
                <option key={option || "any"} value={option} className="bg-ink-850">
                  {option || "All cuisines"}
                </option>
              ))}
            </select>

            <div className="flex items-center gap-0.5 rounded-xl border border-white/[0.08] bg-white/[0.03] p-0.5">
              {DIETS.map((option) => (
                <button
                  key={option.value || "any"}
                  onClick={() => setDiet(option.value)}
                  className={`rounded-lg px-2.5 py-1 text-[11.5px] transition ${
                    diet === option.value
                      ? "bg-white/[0.1] text-white"
                      : "text-white/40 hover:text-white/70"
                  }`}
                >
                  {option.label}
                </button>
              ))}
            </div>

            <label className="flex items-center gap-2 rounded-xl border border-white/[0.08] bg-white/[0.03] px-2.5 py-1.5">
              <IconClock size={12} className="text-white/35" />
              <input
                type="range"
                min={15}
                max={90}
                step={5}
                value={maxEta}
                onChange={(event) => setMaxEta(Number(event.target.value))}
                className="w-20 accent-amber-glow"
                aria-label="Maximum delivery time"
              />
              <span className="w-10 text-[11px] tabular-nums text-white/50">≤{maxEta}m</span>
            </label>
          </div>
        </header>

        {/* Grid */}
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
          {loading ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {Array.from({ length: 6 }).map((_, index) => (
                <div key={index} className="skeleton h-[148px]" />
              ))}
            </div>
          ) : restaurants.length === 0 ? (
            <div className="mx-auto mt-16 max-w-sm text-center">
              <p className="text-[14px] text-white/60">No kitchens match those filters.</p>
              <p className="mt-1 text-[12px] text-white/30">
                Try widening the delivery time or clearing the cuisine filter.
              </p>
              <button
                onClick={() => {
                  setCuisine("");
                  setMaxEta(90);
                  setDiet("");
                  setQuery("");
                }}
                className="btn btn-ghost mt-4"
              >
                Reset filters
              </button>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {restaurants.map((restaurant, index) => (
                <RestaurantCard
                  key={restaurant.id}
                  restaurant={restaurant}
                  index={index}
                  onOpen={() => openMenu(restaurant)}
                />
              ))}
            </div>
          )}
        </div>
      </main>

      {/* Cart rail */}
      <aside className="hidden w-[320px] shrink-0 flex-col border-l border-white/[0.06] bg-black/20 p-3.5 2xl:flex">
        <CartPanel
          cart={cart}
          busy={false}
          onQuantity={async (id, qty) => {
            if (qty <= 0) await api.removeItem(id);
            else await api.setQuantity(id, qty);
            await refreshCart();
          }}
          onRemove={async (id) => {
            await api.removeItem(id);
            await refreshCart();
          }}
          onPreview={() => router.push("/")}
          onClear={async () => {
            await api.clearCart();
            await refreshCart();
          }}
        />
      </aside>

      {/* Menu drawer */}
      {openRestaurant && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={() => setOpenRestaurant(null)} />
          <div className="glass-strong relative flex h-full w-full max-w-[460px] flex-col">
            <div className="flex items-start justify-between border-b border-white/[0.07] p-4">
              <div className="min-w-0">
                <h2 className="truncate text-[17px] font-semibold text-white">{openRestaurant.name}</h2>
                <p className="mt-0.5 text-[11.5px] text-white/40">
                  {openRestaurant.cuisine} · {openRestaurant.city} · ★{openRestaurant.rating} ·{" "}
                  {priceBand(openRestaurant.price_band)}
                </p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  <span className="chip">
                    <IconClock size={10} /> {openRestaurant.eta_minutes} min
                  </span>
                  <span className="chip">
                    <IconLeaf size={10} /> {menu?.compatible_count ?? "—"} safe for you
                  </span>
                  {!openRestaurant.is_available && (
                    <span className="chip chip-coral">
                      <IconAlert size={10} /> Closed
                    </span>
                  )}
                </div>
              </div>
              <button
                onClick={() => setOpenRestaurant(null)}
                className="rounded-lg p-1.5 text-white/40 transition hover:bg-white/10 hover:text-white"
                aria-label="Close menu"
              >
                <IconX size={16} />
              </button>
            </div>

            <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto p-3">
              {menuLoading && <div className="skeleton h-24" />}
              {menu?.dishes.map((dish) => (
                <div
                  key={dish.id}
                  className={`flex items-start gap-3 rounded-xl2 border p-2.5 transition ${
                    dish.compatible
                      ? "border-white/[0.07] bg-white/[0.02] hover:border-white/[0.13]"
                      : "border-white/[0.04] bg-white/[0.008] opacity-60"
                  }`}
                >
                  <div
                    className="dish-tile flex h-12 w-12 shrink-0 items-center justify-center text-[15px] font-semibold text-white/25"
                    style={
                      {
                        "--tile-a": cuisineTile(openRestaurant.cuisine).a,
                        "--tile-b": cuisineTile(openRestaurant.cuisine).b,
                      } as React.CSSProperties
                    }
                  >
                    {dish.name.slice(0, 1)}
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`flex h-2.5 w-2.5 items-center justify-center rounded-[2px] border ${
                          dish.veg_type === "veg"
                            ? "border-mint/60 text-mint"
                            : dish.veg_type === "egg"
                            ? "border-amber-glow/60 text-amber-glow"
                            : "border-coral/60 text-coral"
                        }`}
                      >
                        <span className="h-[3px] w-[3px] rounded-full bg-current" />
                      </span>
                      <p className="truncate text-[12.5px] font-medium text-white/90">{dish.name}</p>
                    </div>
                    <p className="mt-0.5 text-[10.5px] text-white/35">
                      {rupees(dish.price)} · {spiceLabel(dish.spice_level)} · {dish.prep_minutes} min
                      {dish.jain_friendly ? " · Jain" : ""}
                    </p>
                    {dish.allergens.length > 0 && (
                      <p className="mt-0.5 truncate text-[10px] text-white/25">
                        contains {dish.allergens.join(", ")}
                      </p>
                    )}
                    {!dish.compatible && dish.violation_reasons?.[0] && (
                      <p className="mt-1 flex items-start gap-1 text-[10px] text-coral/80">
                        <IconAlert size={10} className="mt-[1px] shrink-0" />
                        {dish.violation_reasons[0]}
                      </p>
                    )}
                  </div>

                  <button
                    onClick={() => addDish(dish)}
                    disabled={!dish.compatible || busyDish === dish.id}
                    aria-label={`Add ${dish.name}`}
                    className={`mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border transition ${
                      dish.compatible
                        ? "border-amber-glow/30 bg-amber-glow/10 text-amber-glow hover:bg-amber-glow/20"
                        : "border-white/[0.06] text-white/15"
                    }`}
                  >
                    <IconPlus size={13} />
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {notice && (
        <div className="fixed bottom-5 left-1/2 z-[60] -translate-x-1/2 animate-rise rounded-xl border border-white/10 bg-ink-800/95 px-4 py-2.5 shadow-panel backdrop-blur">
          <p className="text-[12px] text-white/80">{notice}</p>
        </div>
      )}
    </div>
  );
}

function RestaurantCard({
  restaurant,
  index,
  onOpen,
}: {
  restaurant: Restaurant;
  index: number;
  onOpen: () => void;
}) {
  const tile = cuisineTile(restaurant.cuisine);
  return (
    <button
      onClick={onOpen}
      style={{ animationDelay: `${Math.min(index, 8) * 35}ms` }}
      className="panel panel-hover animate-rise group overflow-hidden p-0 text-left"
    >
      <div
        className="dish-tile h-[86px] w-full rounded-none border-0"
        style={{ "--tile-a": tile.a, "--tile-b": tile.b } as React.CSSProperties}
      >
        <div className="absolute inset-0 flex items-end justify-between p-2.5">
          <span className="rounded-md bg-black/45 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-white/75 backdrop-blur">
            {restaurant.cuisine}
          </span>
          {restaurant.untrusted_content_flag && (
            <span className="rounded-md bg-coral/25 px-1.5 py-0.5 text-[9.5px] font-semibold text-coral backdrop-blur">
              unverified text
            </span>
          )}
        </div>
      </div>

      <div className="p-3">
        <div className="flex items-start justify-between gap-2">
          <h3 className="min-w-0 truncate text-[13.5px] font-semibold text-white/90">
            {restaurant.name}
          </h3>
          <span className="flex shrink-0 items-center gap-1 rounded-md bg-mint/12 px-1.5 py-0.5 text-[10.5px] font-semibold text-mint">
            <IconStar size={9} />
            {restaurant.rating.toFixed(1)}
          </span>
        </div>
        <p className="mt-0.5 truncate text-[11px] text-white/35">
          {restaurant.city} · {priceBand(restaurant.price_band)} ·{" "}
          {restaurant.compatible_dish_count} safe dishes
        </p>
        <div className="mt-2 flex items-center gap-1.5">
          <span className="chip">
            <IconClock size={10} /> {restaurant.eta_minutes} min
          </span>
          <span className="chip">
            <IconPin size={10} /> {restaurant.distance_km} km
          </span>
          {restaurant.cheapest_compatible_price <= 250 && (
            <span className="chip chip-amber">
              <IconFlame size={10} /> from {rupees(restaurant.cheapest_compatible_price)}
            </span>
          )}
        </div>
      </div>
    </button>
  );
}
