"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AlertCircle } from "lucide-react";
import { ApiError, authApi, studentsApi } from "@/lib/api";

export default function OnboardingPage() {
  const router = useRouter();
  const [checking, setChecking] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [fullName, setFullName] = useState("");
  const [targetCountry, setTargetCountry] = useState("USA");
  const [targetCourse, setTargetCourse] = useState("Film Production");
  const [degreeLevel, setDegreeLevel] = useState("Undergraduate");
  const [intake, setIntake] = useState("Fall 2027");
  const [curriculum, setCurriculum] = useState("A-Levels");
  const [gradesSummary, setGradesSummary] = useState("");
  const [satScore, setSatScore] = useState("");
  const [englishTest, setEnglishTest] = useState("IELTS");
  const [englishValue, setEnglishValue] = useState("");
  const [citizenship, setCitizenship] = useState("");
  const [budgetAmount, setBudgetAmount] = useState("");
  const [budgetCurrency, setBudgetCurrency] = useState("USD");
  const [netPriceTarget, setNetPriceTarget] = useState("");
  const [aidNeeded, setAidNeeded] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const me = await authApi.me();
        if (me.role === "Admin") {
          router.replace("/admin");
          return;
        }
        setFullName(me.full_name);
      } catch {
        router.replace("/login");
      } finally {
        setChecking(false);
      }
    })();
  }, [router]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await studentsApi.create({
        full_name: fullName,
        target_country: targetCountry,
        target_course: targetCourse,
        degree_level: degreeLevel,
        intake,
        curriculum,
        grades_summary: gradesSummary,
        test_scores: satScore ? { SAT: satScore } : {},
        english_score: englishValue ? { [englishTest]: englishValue } : {},
        citizenship,
        budget_amount: budgetAmount ? Number(budgetAmount) : null,
        budget_currency: budgetCurrency,
        year_one_net_price_target: netPriceTarget ? Number(netPriceTarget) : null,
        aid_needed: aidNeeded,
        custom_owner_codes: [],
      });
      router.push("/search");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save profile.");
    } finally {
      setSubmitting(false);
    }
  }

  if (checking) {
    return (
      <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex items-center justify-center p-6">
        <div className="border-2 border-[#000000] p-6 font-bold">Loading profile setup…</div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#FFFFFF] text-[#000000] py-10 px-4">
      <div className="max-w-3xl mx-auto border-2 border-[#000000] bg-[#FFFFFF] p-6 sm:p-8">
        <div className="border-b-2 border-[#000000] pb-4 mb-6">
          <span className="inline-block bg-[#C9A227] border border-[#000000] px-2.5 py-0.5 text-xs font-bold mb-2">
            STEP 1 · STUDENT PROFILE
          </span>
          <h1 className="text-2xl font-bold tracking-tight">Set up your application profile</h1>
          <p className="text-sm mt-1">
            Used for eligibility checks, FAFSA/CSS visibility, and affordability targets.
          </p>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-6 border-2 border-[#000000] bg-[#C9A227] p-3 flex items-start gap-2 text-sm font-semibold"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="sm:col-span-2">
            <label htmlFor="fullName" className="block text-sm font-bold mb-1">
              Student full name
            </label>
            <input
              id="fullName"
              type="text"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="targetCountry" className="block text-sm font-bold mb-1">
              Target country
            </label>
            <input
              id="targetCountry"
              type="text"
              required
              value={targetCountry}
              onChange={(e) => setTargetCountry(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="targetCourse" className="block text-sm font-bold mb-1">
              Target course / major
            </label>
            <input
              id="targetCourse"
              type="text"
              required
              value={targetCourse}
              onChange={(e) => setTargetCourse(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="degreeLevel" className="block text-sm font-bold mb-1">
              Degree level
            </label>
            <select
              id="degreeLevel"
              value={degreeLevel}
              onChange={(e) => setDegreeLevel(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm font-semibold"
            >
              <option value="Undergraduate">Undergraduate</option>
              <option value="Postgraduate">Postgraduate</option>
            </select>
          </div>

          <div>
            <label htmlFor="intake" className="block text-sm font-bold mb-1">
              Intake
            </label>
            <input
              id="intake"
              type="text"
              required
              value={intake}
              onChange={(e) => setIntake(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="curriculum" className="block text-sm font-bold mb-1">
              Curriculum
            </label>
            <input
              id="curriculum"
              type="text"
              value={curriculum}
              onChange={(e) => setCurriculum(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="citizenship" className="block text-sm font-bold mb-1">
              Citizenship
            </label>
            <input
              id="citizenship"
              type="text"
              placeholder="e.g., India, USA"
              value={citizenship}
              onChange={(e) => setCitizenship(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="gradesSummary" className="block text-sm font-bold mb-1">
              Grades summary
            </label>
            <input
              id="gradesSummary"
              type="text"
              placeholder="e.g., A*AA predicted"
              value={gradesSummary}
              onChange={(e) => setGradesSummary(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="satScore" className="block text-sm font-bold mb-1">
              Test score (SAT / ACT)
            </label>
            <input
              id="satScore"
              type="text"
              placeholder="Optional"
              value={satScore}
              onChange={(e) => setSatScore(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor="englishTest" className="block text-sm font-bold mb-1">
                English test
              </label>
              <select
                id="englishTest"
                value={englishTest}
                onChange={(e) => setEnglishTest(e.target.value)}
                className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-2 py-2 text-sm font-semibold"
              >
                <option value="IELTS">IELTS</option>
                <option value="TOEFL">TOEFL</option>
                <option value="DET">DET</option>
              </select>
            </div>
            <div>
              <label htmlFor="englishValue" className="block text-sm font-bold mb-1">
                Score
              </label>
              <input
                id="englishValue"
                type="text"
                placeholder="e.g., 8.0"
                value={englishValue}
                onChange={(e) => setEnglishValue(e.target.value)}
                className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div>
            <label htmlFor="budgetAmount" className="block text-sm font-bold mb-1">
              Annual budget ({budgetCurrency})
            </label>
            <input
              id="budgetAmount"
              type="number"
              min="0"
              value={budgetAmount}
              onChange={(e) => setBudgetAmount(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="netPriceTarget" className="block text-sm font-bold mb-1">
              Year-one net price target ({budgetCurrency})
            </label>
            <input
              id="netPriceTarget"
              type="number"
              min="0"
              value={netPriceTarget}
              onChange={(e) => setNetPriceTarget(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="budgetCurrency" className="block text-sm font-bold mb-1">
              Currency
            </label>
            <select
              id="budgetCurrency"
              value={budgetCurrency}
              onChange={(e) => setBudgetCurrency(e.target.value)}
              className="w-full border-2 border-[#000000] bg-[#FFFFFF] px-3 py-2 text-sm font-semibold"
            >
              <option value="USD">USD</option>
              <option value="GBP">GBP</option>
              <option value="EUR">EUR</option>
              <option value="CAD">CAD</option>
              <option value="INR">INR</option>
            </select>
          </div>

          <div className="flex items-center gap-2 pt-6">
            <input
              id="aidNeeded"
              type="checkbox"
              checked={aidNeeded}
              onChange={(e) => setAidNeeded(e.target.checked)}
              className="w-4 h-4 accent-[#000000]"
            />
            <label htmlFor="aidNeeded" className="text-sm font-bold">
              Financial aid needed
            </label>
          </div>

          <div className="sm:col-span-2 pt-4">
            <button
              type="submit"
              disabled={submitting}
              className="w-full border-2 border-[#000000] bg-[#C9A227] hover:bg-[#000000] hover:text-[#FFFFFF] text-[#000000] font-bold py-3 px-4 text-sm cursor-pointer"
            >
              {submitting ? "Saving profile…" : "Save profile & open dashboard"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
