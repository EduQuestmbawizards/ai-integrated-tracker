import { AlertTriangle, CheckCircle2, Circle, Clock, MinusCircle } from "lucide-react";

interface StatusBadgeProps {
  status: string;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const s = status.trim();

  if (s === "Done" || s === "Confirmed" || s === "Submitted" || s === "Verified" || s === "Accepted") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 text-xs font-bold border-2 border-[#000000] bg-[#C9A227] text-[#000000] whitespace-nowrap">
        <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
        <span>{s}</span>
      </span>
    );
  }

  if (s === "Blocked" || s === "Overdue" || s === "Rejected" || s === "Not verified") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 text-xs font-bold border-2 border-[#000000] bg-[#000000] text-[#FFFFFF] whitespace-nowrap">
        <AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />
        <span>{s}</span>
      </span>
    );
  }

  if (s === "In progress" || s === "Waitlisted" || s === "Deferred") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 text-xs font-bold border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] whitespace-nowrap">
        <Clock className="w-3.5 h-3.5" aria-hidden="true" />
        <span>{s}</span>
      </span>
    );
  }

  if (s === "Dropped" || s === "N/A" || s === "Closed for this cycle") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 text-xs font-medium border border-dashed border-[#000000] bg-[#FFFFFF] text-[#000000] whitespace-nowrap">
        <MinusCircle className="w-3.5 h-3.5" aria-hidden="true" />
        <span>{s}</span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 text-xs font-semibold border border-[#000000] bg-[#FFFFFF] text-[#000000] whitespace-nowrap">
      <Circle className="w-3 h-3" aria-hidden="true" />
      <span>{s}</span>
    </span>
  );
}
