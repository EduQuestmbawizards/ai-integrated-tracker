import type { CollegeItem } from "./types";

export interface CollegeGroup<T> {
  key: string;
  label: string;
  college: CollegeItem | null;
  items: T[];
}

export function groupItemsByCollege<T extends { college_id?: string | null }>(
  items: T[],
  colleges: CollegeItem[],
  activeCollegeId: string
): CollegeGroup<T>[] {
  const collegeMap = new Map<string, CollegeItem>();
  for (const c of colleges) collegeMap.set(c.id, c);

  if (activeCollegeId === "general") {
    const genItems = items.filter((i) => !i.college_id);
    return genItems.length > 0
      ? [{ key: "general", label: "General", college: null, items: genItems }]
      : [];
  }

  if (activeCollegeId) {
    const col = collegeMap.get(activeCollegeId) || null;
    const filtered = items.filter((i) => i.college_id === activeCollegeId);
    return filtered.length > 0
      ? [
          {
            key: activeCollegeId,
            label: col ? col.canonical_name : "Selected University",
            college: col,
            items: filtered,
          },
        ]
      : [];
  }

  const groups: CollegeGroup<T>[] = [];
  for (const c of colleges) {
    const cItems = items.filter((i) => i.college_id === c.id);
    if (cItems.length > 0) {
      groups.push({ key: c.id, label: c.canonical_name, college: c, items: cItems });
    }
  }
  const generalItems = items.filter((i) => !i.college_id || !collegeMap.has(i.college_id));
  if (generalItems.length > 0) {
    groups.push({ key: "general", label: "General", college: null, items: generalItems });
  }
  return groups;
}
