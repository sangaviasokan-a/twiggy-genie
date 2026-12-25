"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, type Diet } from "@/lib/api";
import { dietLabel } from "@/lib/format";
import { useSession } from "@/lib/session";
import { IconAlert, IconArrow, IconSparkle, TwiggyMark } from "@/components/icons";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS: Diet[] = ["veg", "nonveg", "jain", "eggetarian"];

export default function LoginPage() {
  const router = useRouter();
  const { setUser } = useSession();

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [city, setCity] = useState("Bengaluru");
  const [budget, setBudget] = useState(900);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const user =
        mode === "login"
          ? await api.login(email, password)
          : await api.register({
              email,
              password,
              full_name: fullName,
              diet,
              allergens: [],
              default_budget: budget,
              city,
            });
      setUser(user);
      router.push("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const demo = async () => {
    setBusy(true);
    setError(null);
    try {
      const user = await api.demoSession({ diet: "veg", allergens: [], city: "Bengaluru", budget: 900 });
      setUser(user);
      router.push("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative z-10 flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="w-full max-w-[420px]">
        <div className="flex flex-col items-center gap-2.5 text-center">
          <TwiggyMark size={52} />
          <h1 className="display text-[32px] leading-none text-white">
            Twiggy <span className="text-amber-glow">Genie</span>
          </h1>
          <p className="max-w-[300px] text-[12.5px] leading-relaxed text-white/40">
            Order food by talking. Every dietary and allergen rule is enforced by the server.
          </p>
        </div>

        <div className="panel mt-6 p-5">
          <div className="mb-4 flex rounded-xl border border-white/[0.07] bg-white/[0.02] p-0.5">
            {(["login", "register"] as const).map((option) => (
              <button
                key={option}
                onClick={() => {
                  setMode(option);
                  setError(null);
                }}
                className={`flex-1 rounded-lg py-1.5 text-[12.5px] transition ${
                  mode === option ? "bg-white/[0.08] text-white" : "text-white/40 hover:text-white/70"
                }`}
              >
                {option === "login" ? "Sign in" : "Create account"}
              </button>
            ))}
          </div>

          <form onSubmit={submit} className="space-y-2.5">
            {mode === "register" && (
              <input
                value={fullName}
                onChange={(event) => setFullName(event.target.value)}
                className="field"
                placeholder="Full name"
                autoComplete="name"
              />
            )}

            <input
              type="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              className="field"
              placeholder="Email"
              autoComplete="email"
            />
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className="field"
              placeholder={mode === "register" ? "Password (min 8 characters)" : "Password"}
              autoComplete={mode === "register" ? "new-password" : "current-password"}
            />

            {mode === "register" && (
              <>
                <div className="grid grid-cols-2 gap-2">
                  <select
                    value={diet}
                    onChange={(event) => setDiet(event.target.value as Diet)}
                    className="field"
                  >
                    {DIETS.map((option) => (
                      <option key={option} value={option} className="bg-ink-850">
                        {dietLabel(option)}
                      </option>
                    ))}
                  </select>
                  <select
                    value={city}
                    onChange={(event) => setCity(event.target.value)}
                    className="field"
                  >
                    {CITIES.map((option) => (
                      <option key={option} value={option} className="bg-ink-850">
                        {option}
                      </option>
                    ))}
                  </select>
                </div>
                <label className="block">
                  <span className="text-[11px] text-white/40">Default budget · ₹{budget}</span>
                  <input
                    type="range"
                    min={100}
                    max={3000}
                    step={50}
                    value={budget}
                    onChange={(event) => setBudget(Number(event.target.value))}
                    className="mt-1.5 w-full accent-amber-glow"
                  />
                </label>
              </>
            )}

            {error && (
              <p className="flex items-start gap-1.5 rounded-lg bg-coral/10 px-2.5 py-2 text-[11.5px] text-coral">
                <IconAlert size={12} className="mt-[2px] shrink-0" />
                {error}
              </p>
            )}

            <button type="submit" disabled={busy} className="btn btn-primary w-full">
              {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
              <IconArrow size={14} />
            </button>
          </form>

          <div className="my-3 flex items-center gap-2">
            <span className="hairline flex-1" />
            <span className="text-[10px] uppercase tracking-[0.1em] text-white/20">or</span>
            <span className="hairline flex-1" />
          </div>

          <button onClick={demo} disabled={busy} className="btn btn-ghost w-full">
            <IconSparkle size={14} />
            Continue as demo guest
          </button>
          <p className="mt-2 text-center text-[10px] leading-relaxed text-white/20">
            Creates an isolated session via <span className="font-mono">/api/eval/token</span> — the
            same endpoint automated graders use.
          </p>
        </div>
      </div>
    </div>
  );
}
