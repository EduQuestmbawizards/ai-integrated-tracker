"use client";

import { Bell, ExternalLink } from "lucide-react";
import type { CycleDatesInfo } from "@/lib/types";
import { StatusBadge } from "./StatusBadge";

interface CycleDatesProps {
  cycleDates?: CycleDatesInfo | null;
  intake?: string;
  compact?: boolean;
}

export function deriveCycleLabelsClient(intake?: string): { prev: string; up: string } {
  const text = (intake || "").trim();
  const yMatch = text.match(/(20\d{2})/);
  const year = yMatch ? Number(yMatch[1]) : 2027;
  const sMatch = text.match(/^([A-Za-z]+)/);
  const season = sMatch ? sMatch[1][0].toUpperCase() + sMatch[1].slice(1).toLowerCase() : "Fall";
  return {
    prev: `Previous Cycle (${season} ${year - 1})`,
    up: `Upcoming Cycle (${season} ${year})`,
  };
}

export function CycleDates({ cycleDates, intake, compact = false }: CycleDatesProps) {
  const fallbackLabels = deriveCycleLabelsClient(intake);
  const prevLabel = cycleDates?.previous_label || fallbackLabels.prev;
  const upLabel = cycleDates?.upcoming_label || fallbackLabels.up;
  const prevDate = cycleDates?.previous_date || null;
  const upDate = cycleDates?.upcoming_date || null;
  const upStatus = cycleDates?.upcoming_status || "Not found";

  return (
    <div className={`grid grid-cols-1 md:grid-cols-2 gap-2 ${compact ? "text-[11px]" : "text-xs"}`}>
      {/* LEFT: Previous Cycle (Record only, Passed, no Overdue, no days left, no reminders) */}
      <div className="border border-dashed border-[#000000] bg-[#FFFFFF] p-2 space-y-1">
        <div className="flex items-center justify-between gap-1 flex-wrap">
          <span className="font-bold">{prevLabel}</span>
          <span className="border border-[#000000] px-1.5 py-0.5 font-bold">
            {prevDate ? "Passed" : "Not found"}
          </span>
        </div>
        <div className="font-semibold">{prevDate || "Not found"}</div>
      </div>

      {/* RIGHT: Upcoming Cycle (Official+Verified, Expected, Passed if < today, or Not found) */}
      <div className="border border-[#000000] bg-[#FFFFFF] p-2 space-y-1">
        <div className="flex items-center justify-between gap-1 flex-wrap">
          <span className="font-bold">{upLabel}</span>
          <div className="flex items-center gap-1 flex-wrap">
            {upDate ? (
              <>
                <span className="border border-[#000000] bg-[#C9A227] px-1.5 py-0.5 font-bold">
                  {upStatus}
                </span>
                {cycleDates?.upcoming_is_official && (
                  <StatusBadge status={cycleDates.upcoming_is_verified ? "Verified" : "Not verified"} />
                )}
              </>
            ) : (
              <span className="border border-[#000000] px-1.5 py-0.5 font-bold">Not found</span>
            )}
          </div>
        </div>
        <div className="font-bold">{upDate || "Not found"}</div>
        {upDate && cycleDates?.days_left !== null && cycleDates?.days_left !== undefined && (
          <div className="font-semibold">
            {cycleDates.days_left === 0 ? "Today" : `${cycleDates.days_left}d left`}
            {cycleDates.ist_datetime ? ` · ${cycleDates.ist_datetime}` : ""}
          </div>
        )}
        {upDate && cycleDates?.reminder_days && cycleDates.reminder_days.length > 0 && (
          <div className="inline-flex items-center gap-1 border border-[#000000] bg-[#C9A227] px-1.5 py-0.5 font-bold">
            <Bell className="w-3 h-3" aria-hidden="true" />
            <span>{cycleDates.reminder_days.join("/")}d</span>
          </div>
        )}
        {cycleDates?.upcoming_is_expected && cycleDates.upcoming_reason && !compact && (
          <div>{cycleDates.upcoming_reason}</div>
        )}
        {cycleDates?.source_url && (
          <div>
            <a
              href={cycleDates.source_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 underline font-bold"
            >
              Source <ExternalLink className="w-3 h-3" aria-hidden="true" />
            </a>
            {cycleDates.source_tag && (
              <span className="ml-2 font-semibold">({cycleDates.source_tag})</span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
