"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { authApi, studentsApi } from "@/lib/api";
import type { StudentProfile, User } from "@/lib/types";

const STORAGE_KEY = "unitracker_active_student_id";

export function useActiveStudent(redirectIfEmpty = true) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [students, setStudents] = useState<StudentProfile[]>([]);
  const [activeStudent, setActiveStudent] = useState<StudentProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [me, list] = await Promise.all([authApi.me(), studentsApi.list()]);
      setUser(me);
      setStudents(list);
      if (list.length === 0) {
        setActiveStudent(null);
        if (redirectIfEmpty) {
          router.replace("/onboarding");
        }
      } else {
        const savedId =
          typeof window !== "undefined" ? window.localStorage.getItem(STORAGE_KEY) : null;
        const found = list.find((s) => s.id === savedId) || list[0];
        setActiveStudent(found);
      }
    } catch {
      router.replace("/login");
    } finally {
      setLoading(false);
    }
  }, [redirectIfEmpty, router]);

  useEffect(() => {
    load();
  }, [load]);

  const selectStudent = useCallback(
    (id: string) => {
      const found = students.find((s) => s.id === id) || null;
      setActiveStudent(found);
      if (found && typeof window !== "undefined") {
        window.localStorage.setItem(STORAGE_KEY, found.id);
      }
    },
    [students]
  );

  return { user, students, activeStudent, selectStudent, loading, error, reload: load };
}
