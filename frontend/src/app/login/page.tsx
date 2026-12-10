"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AlertCircle, GraduationCap, ShieldCheck } from "lucide-react";
import { ApiError, authApi, studentsApi } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"user" | "admin">("user");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const auth = await authApi.login({ email, password });
      if (mode === "admin" && auth.user.role !== "Admin") {
        await authApi.logout().catch(() => undefined);
        setError("This account does not have Admin access.");
        return;
      }
      if (auth.user.role === "Admin") {
        router.push("/admin");
        return;
      }
      const list = await studentsApi.list();
      router.push(list.length === 0 ? "/onboarding" : "/search");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to sign in. Please try again.");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-4">
      <div className="w-full max-w-md border-2 border-[#000000] bg-[#FFFFFF] p-8">
        <div className="flex items-center gap-3 mb-5">
          <span className="inline-flex items-center justify-center w-10 h-10 bg-[#C9A227] border-2 border-[#000000]">
            {mode === "admin" ? (
              <ShieldCheck className="w-5 h-5 text-[#000000]" aria-hidden="true" />
            ) : (
              <GraduationCap className="w-5 h-5 text-[#000000]" aria-hidden="true" />
            )}
          </span>
          <div>
            <h1 className="text-2xl font-bold tracking-tight">
              {mode === "admin" ? "Admin Sign in" : "Sign in"}
            </h1>
            <p className="text-sm">University Application Tracker</p>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 mb-5">
          <button
            type="button"
            onClick={() => {
              setMode("user");
              setError(null);
            }}
            className={`border-2 border-[#000000] px-3 py-2 text-xs font-bold cursor-pointer ${
              mode === "user"
                ? "bg-[#C9A227] text-[#000000]"
                : "bg-[#FFFFFF] text-[#000000] hover:bg-[#C9A227]"
            }`}
          >
            Student / Parent
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("admin");
              setError(null);
            }}
            className={`inline-flex items-center justify-center gap-1.5 border-2 border-[#000000] px-3 py-2 text-xs font-bold cursor-pointer ${
              mode === "admin"
                ? "bg-[#000000] text-[#FFFFFF]"
                : "bg-[#FFFFFF] text-[#000000] hover:bg-[#C9A227]"
            }`}
          >
            <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
            Admin Login
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-4 border-2 border-[#000000] bg-[#C9A227] p-3 flex items-start gap-2 text-sm font-semibold"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="email" className="block text-sm font-bold mb-1">
              Email
            </label>
            <input
              id="email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="password" className="block text-sm font-bold mb-1">
              Password
            </label>
            <input
              id="password"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-3 py-2 text-sm"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className={`w-full border-2 border-[#000000] font-bold py-2.5 px-4 text-sm cursor-pointer ${
              mode === "admin"
                ? "bg-[#000000] text-[#FFFFFF] hover:bg-[#C9A227] hover:text-[#000000]"
                : "bg-[#C9A227] text-[#000000] hover:bg-[#000000] hover:text-[#FFFFFF]"
            }`}
          >
            {loading
              ? "Signing in…"
              : mode === "admin"
              ? "Sign in to Admin Dashboard"
              : "Sign in"}
          </button>
        </form>

        {mode === "user" ? (
          <p className="mt-6 text-sm">
            New here?{" "}
            <Link href="/register" className="font-bold underline decoration-2">
              Create an account
            </Link>
          </p>
        ) : (
          <p className="mt-6 text-xs font-semibold">
            Admin credentials only. Signing in opens the Admin Dashboard (`/admin`).
          </p>
        )}
      </div>
    </div>
  );
}
