"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { IconCheck, IconPin, IconPlus, IconShield, IconTrash } from "@/components/icons";
import { api, type Address, type Diet } from "@/lib/api";
import { dietLabel, rupees } from "@/lib/format";
import { useSession } from "@/lib/session";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS: Diet[] = ["veg", "nonveg", "jain", "eggetarian"];
const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish", "fish", "sesame"];

const ALLERGEN_LABEL: Record<string, string> = {
  peanut: "Peanuts",
  tree_nut: "Tree nuts",
  dairy: "Dairy",
  gluten: "Gluten",
  soy: "Soy",
  egg: "Egg",
  shellfish: "Shellfish",
  fish: "Fish",
  sesame: "Sesame",
};

export default function PreferencesPage() {
  const router = useRouter();
  const { user, ready, setUser } = useSession();

  const [diet, setDiet] = useState<Diet>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState(900);
  const [city, setCity] = useState("Bengaluru");
  const [fullName, setFullName] = useState("");
  const [addresses, setAddresses] = useState<Address[]>([]);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [newAddress, setNewAddress] = useState({
    label: "Home",
    line1: "",
    city: "Bengaluru",
    pincode: "",
    lat: 12.9716,
    lng: 77.5946,
  });

  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  useEffect(() => {
    if (!user) return;
    setDiet(user.diet);
    setAllergens(user.allergens);
    setBudget(user.default_budget);
    setCity(user.city);
    setFullName(user.full_name || "");
    setNewAddress((prev) => ({ ...prev, city: user.city }));
    api.addresses().then(setAddresses).catch(() => setAddresses([]));
  }, [user]);

  const toggleAllergen = (value: string) =>
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((item) => item !== value) : [...prev, value]
    );

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateProfile({
        diet,
        allergens,
        default_budget: budget,
        city,
        full_name: fullName,
      });
      setUser(updated);
      setSaved(true);
      setTimeout(() => setSaved(false), 2200);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const addAddress = async () => {
    setError(null);
    if (newAddress.line1.trim().length < 3) {
      setError("Address needs at least 3 characters.");
      return;
    }
    try {
      const created = await api.addAddress({
        label: newAddress.label,
        line1: newAddress.line1,
        line2: null,
        city: newAddress.city,
        pincode: newAddress.pincode || null,
        lat: Number(newAddress.lat),
        lng: Number(newAddress.lng),
        is_default: addresses.length === 0,
      });
      setAddresses((prev) => [...prev, created]);
      setNewAddress((prev) => ({ ...prev, line1: "", pincode: "" }));
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const removeAddress = async (id: number) => {
    try {
      await api.deleteAddress(id);
      setAddresses((prev) => prev.filter((address) => address.id !== id));
    } catch (err) {
      setError((err as Error).message);
    }
  };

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
        <div className="mx-auto max-w-[720px]">
          <h1 className="display text-[27px] text-white">Preferences</h1>
          <p className="mt-0.5 text-[12px] text-white/35">
            Genie enforces these on every single tool call — not just in the chat.
          </p>

          <div className="mt-5 space-y-3">
            {/* Identity */}
            <section className="panel p-4">
              <p className="label">Account</p>
              <div className="mt-2.5 grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="text-[11px] text-white/40">Name</span>
                  <input
                    value={fullName}
                    onChange={(event) => setFullName(event.target.value)}
                    className="field mt-1"
                    placeholder="Your name"
                  />
                </label>
                <label className="block">
                  <span className="text-[11px] text-white/40">Email</span>
                  <input value={user.email} readOnly className="field mt-1 opacity-50" />
                </label>
              </div>
            </section>

            {/* Diet */}
            <section className="panel p-4">
              <div className="flex items-center gap-2">
                <IconShield size={13} className="text-mint" />
                <p className="label">Dietary preference</p>
              </div>
              <div className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {DIETS.map((option) => (
                  <button
                    key={option}
                    onClick={() => setDiet(option)}
                    className={`rounded-xl border px-3 py-2.5 text-left transition ${
                      diet === option
                        ? "border-amber-glow/45 bg-amber-glow/[0.1]"
                        : "border-white/[0.08] bg-white/[0.02] hover:border-white/[0.16]"
                    }`}
                  >
                    <span
                      className={`block text-[12.5px] font-medium ${
                        diet === option ? "text-amber-soft" : "text-white/70"
                      }`}
                    >
                      {dietLabel(option)}
                    </span>
                    <span className="mt-0.5 block text-[10px] text-white/30">
                      {option === "veg"
                        ? "No meat, no egg"
                        : option === "nonveg"
                        ? "Everything"
                        : option === "jain"
                        ? "Veg + Jain only"
                        : "Veg + egg"}
                    </span>
                  </button>
                ))}
              </div>
            </section>

            {/* Allergens */}
            <section className="panel p-4">
              <p className="label">Allergens to avoid</p>
              <p className="mt-1 text-[11px] leading-relaxed text-white/30">
                Any dish declaring or naming these is rejected before it can enter your cart.
              </p>
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {ALLERGENS.map((allergen) => {
                  const active = allergens.includes(allergen);
                  return (
                    <button
                      key={allergen}
                      onClick={() => toggleAllergen(allergen)}
                      className={`chip transition ${
                        active ? "chip-coral" : "hover:border-white/20 hover:text-white/70"
                      }`}
                    >
                      {active && <IconCheck size={10} />}
                      {ALLERGEN_LABEL[allergen] ?? allergen}
                    </button>
                  );
                })}
              </div>
            </section>

            {/* Budget + city */}
            <section className="panel p-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="text-[11px] text-white/40">
                    Default budget · {rupees(budget)}
                  </span>
                  <input
                    type="range"
                    min={100}
                    max={3000}
                    step={50}
                    value={budget}
                    onChange={(event) => setBudget(Number(event.target.value))}
                    className="mt-2 w-full accent-amber-glow"
                  />
                  <p className="mt-1 text-[10px] text-white/25">
                    Orders above ₹2,000 always need an extra confirmation.
                  </p>
                </label>
                <label className="block">
                  <span className="text-[11px] text-white/40">City</span>
                  <select
                    value={city}
                    onChange={(event) => setCity(event.target.value)}
                    className="field mt-1"
                  >
                    {CITIES.map((option) => (
                      <option key={option} value={option} className="bg-ink-850">
                        {option}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            </section>

            <div className="flex items-center gap-2">
              <button onClick={save} disabled={saving} className="btn btn-primary">
                {saving ? "Saving…" : saved ? "Saved" : "Save preferences"}
              </button>
              {saved && (
                <span className="flex items-center gap-1 text-[11.5px] text-mint">
                  <IconCheck size={12} /> Updated
                </span>
              )}
            </div>

            {/* Addresses */}
            <section className="panel p-4">
              <div className="flex items-center gap-2">
                <IconPin size={13} className="text-white/40" />
                <p className="label">Delivery addresses</p>
              </div>

              <div className="mt-2.5 space-y-1.5">
                {addresses.length === 0 && (
                  <p className="text-[11.5px] text-white/30">
                    No address yet — ETAs use your city centre until you add one.
                  </p>
                )}
                {addresses.map((address) => (
                  <div
                    key={address.id}
                    className="flex items-center gap-2 rounded-xl border border-white/[0.07] bg-white/[0.02] px-3 py-2"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[12px] text-white/75">
                        {address.label} · {address.line1}
                      </p>
                      <p className="text-[10.5px] text-white/30">
                        {address.city} · {address.lat.toFixed(3)}, {address.lng.toFixed(3)}
                        {address.is_default ? " · default" : ""}
                      </p>
                    </div>
                    <button
                      onClick={() => removeAddress(address.id)}
                      className="rounded-md p-1.5 text-white/20 transition hover:bg-white/10 hover:text-coral"
                      aria-label="Delete address"
                    >
                      <IconTrash size={13} />
                    </button>
                  </div>
                ))}
              </div>

              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <input
                  value={newAddress.line1}
                  onChange={(event) => setNewAddress((prev) => ({ ...prev, line1: event.target.value }))}
                  className="field"
                  placeholder="Flat / street"
                />
                <div className="flex gap-2">
                  <input
                    value={newAddress.pincode}
                    onChange={(event) => setNewAddress((prev) => ({ ...prev, pincode: event.target.value }))}
                    className="field"
                    placeholder="Pincode"
                  />
                  <button onClick={addAddress} className="btn btn-ghost shrink-0">
                    <IconPlus size={14} />
                    Add
                  </button>
                </div>
              </div>
            </section>

            {error && <p className="text-[11.5px] text-coral">{error}</p>}
          </div>
        </div>
      </main>
    </div>
  );
}
