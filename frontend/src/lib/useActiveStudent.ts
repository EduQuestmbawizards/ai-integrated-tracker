"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { authApi, studentsApi, trackerApi } from "@/lib/api";
import type { CollegeItem, StudentProfile, User } from "@/lib/types";

const STORAGE_KEY = "unitracker_active_student_id";
const COLLEGE_STORAGE_KEY = "unitracker_active_college_id";

export function useActiveStudent(redirectIfEmpty = true) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [students, setStudents] = useState<StudentProfile[]>([]);
  const [activeStudent, setActiveStudent] = useState<StudentProfile | null>(null);
  const [colleges, setColleges] = useState<CollegeItem[]>([]);
  const [activeCollegeId, setActiveCollegeId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadCollegesForStudent = useCallback(async (studentId: string) => {
    try {
      const cList = await trackerApi.listColleges(studentId);
      setColleges(cList);
      if (typeof window !== "undefined") {
        const params = new URLSearchParams(window.location.search);
        const urlCid = params.get("college_id");
        const storedCid = window.localStorage.getItem(COLLEGE_STORAGE_KEY) || "";
        const desired = urlCid !== null ? urlCid : storedCid;
        const valid =
          desired === "" ||
          desired === "general" ||
          cList.some((c) => c.id === desired);
        setActiveCollegeId(valid ? desired : "");
      }
    } catch {
      setColleges([]);
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [me, list] = await Promise.all([authApi.me(), studentsApi.list()]);
      setUser(me);
      if (
        me.role === "Admin" &&
        typeof window !== "undefined" &&
        !window.location.pathname.startsWith("/admin")
      ) {
        router.replace("/admin");
        return;
      }
      setStudents(list);
      if (list.length === 0) {
        setActiveStudent(null);
        setColleges([]);
        if (redirectIfEmpty && me.role !== "Admin") {
          router.replace("/onboarding");
        }
      } else {
        const savedId =
          typeof window !== "undefined" ? window.localStorage.getItem(STORAGE_KEY) : null;
        const found = list.find((s) => s.id === savedId) || list[0];
        setActiveStudent(found);
        await loadCollegesForStudent(found.id);
      }
    } catch {
      router.replace("/login");
    } finally {
      setLoading(false);
    }
  }, [redirectIfEmpty, router, loadCollegesForStudent]);

  useEffect(() => {
    load();
  }, [load]);

  const selectStudent = useCallback(
    (id: string) => {
      const found = students.find((s) => s.id === id) || null;
      setActiveStudent(found);
      setActiveCollegeId("");
      if (found && typeof window !== "undefined") {
        window.localStorage.setItem(STORAGE_KEY, found.id);
        window.localStorage.removeItem(COLLEGE_STORAGE_KEY);
        const url = new URL(window.location.href);
        url.searchParams.delete("college_id");
        window.history.replaceState({}, "", url.toString());
        loadCollegesForStudent(found.id);
      }
    },
    [students, loadCollegesForStudent]
  );

  const selectCollege = useCallback((collegeId: string) => {
    setActiveCollegeId(collegeId);
    if (typeof window !== "undefined") {
      if (collegeId) {
        window.localStorage.setItem(COLLEGE_STORAGE_KEY, collegeId);
      } else {
        window.localStorage.removeItem(COLLEGE_STORAGE_KEY);
      }
      const url = new URL(window.location.href);
      if (collegeId) {
        url.searchParams.set("college_id", collegeId);
      } else {
        url.searchParams.delete("college_id");
      }
      window.history.replaceState({}, "", url.toString());
    }
  }, []);

  return {
    user,
    students,
    activeStudent,
    selectStudent,
    colleges,
    activeCollegeId,
    selectCollege,
    reloadColleges: () =>
      activeStudent ? loadCollegesForStudent(activeStudent.id) : Promise.resolve(),
    loading,
    error,
    reload: load,
  };
}
