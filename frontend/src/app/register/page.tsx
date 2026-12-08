"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AlertCircle, GraduationCap } from "lucide-react";
import { ApiError, authApi } from "@/lib/api";
import type { RegisterRole } from "@/lib/types";

export default function RegisterPage() {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<RegisterRole>("Student");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await authApi.register({ full_name: fullName, email, password, role });
      router.push(role === "Student" ? "/onboarding" : "/dashboard");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to register. Please try again.");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-4">
      <div className="w-full max-w-md border-2 border-[#000000] bg-[#FFFFFF] p-8">
        <div className="flex items-center gap-3 mb-6">
          <span className="inline-flex items-center justify-center w-10 h-10 bg-[#C9A227] border-2 border-[#000000]">
            <GraduationCap className="w-5 h-5 text-[#000000]" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Create account</h1>
            <p className="text-sm">Invite-based access keeps student data private</p>
          </div>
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
            <label htmlFor="full_name" className="block text-sm font-bold mb-1">
              Full name
            </label>
            <input
              id="full_name"
              type="text"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-3 py-2 text-sm"
            />
          </div>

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
              Password (min 8 characters)
            </label>
            <input
              id="password"
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="role" className="block text-sm font-bold mb-1">
              Role
            </label>
            <select
              id="role"
              value={role}
              onChange={(e) => setRole(e.target.value as RegisterRole)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-3 py-2 text-sm font-semibold"
            >
              <option value="Student">Student</option>
              <option value="Parent">Parent</option>
              <option value="Counselor">Counselor</option>
            </select>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] font-bold py-2.5 px-4 text-sm cursor-pointer"
          >
            {loading ? "Creating account…" : "Create account"}
          </button>
        </form>

        <p className="mt-6 text-sm">
          Already have an account?{" "}
          <Link href="/login" className="font-bold underline decoration-2">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
