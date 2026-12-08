"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { ApiError, studentsApi } from "@/lib/api";

export default function InviteAcceptPage() {
  const params = useParams<{ token: string }>();
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [accepted, setAccepted] = useState(false);

  async function handleAccept() {
    setError(null);
    setLoading(true);
    try {
      await studentsApi.acceptInvite(params.token);
      setAccepted(true);
      setTimeout(() => router.push("/dashboard"), 1000);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          setError("Please sign in with the invited email address first, then open this invite link again.");
        } else {
          setError(err.message);
        }
      } else {
        setError("Failed to accept invite.");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-4">
      <div className="w-full max-w-md border-2 border-[#000000] bg-[#FFFFFF] p-8">
        <h1 className="text-2xl font-bold mb-2">Student Tracker Invitation</h1>
        <p className="text-sm mb-6">
          Accept this invitation using the exact email address it was sent to.
        </p>

        {error && (
          <div
            role="alert"
            className="mb-4 border-2 border-[#000000] bg-[#C9A227] p-3 flex items-start gap-2 text-sm font-semibold"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {accepted ? (
          <div className="border-2 border-[#000000] bg-[#C9A227] p-4 flex items-center gap-2 font-bold text-sm">
            <CheckCircle2 className="w-5 h-5" aria-hidden="true" />
            <span>Invitation accepted. Redirecting to dashboard…</span>
          </div>
        ) : (
          <div className="space-y-3">
            <button
              type="button"
              onClick={handleAccept}
              disabled={loading}
              className="w-full border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] font-bold py-2.5 px-4 text-sm cursor-pointer"
            >
              {loading ? "Accepting…" : "Accept Invitation"}
            </button>
            <div className="flex justify-between text-sm pt-2">
              <Link href="/login" className="font-bold underline">
                Sign in
              </Link>
              <Link href="/register" className="font-bold underline">
                Create account
              </Link>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
