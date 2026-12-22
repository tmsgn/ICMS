import type { ExamSetupResponse } from "../../api/client";

export interface ExamSlotDraft {
  code: string;
  label: string;
  sort_order: number;
  start_time: string;
  duration_minutes: string;
}

export interface InvigilatorDraft {
  name: string;
  available_days: string[];
}

export interface ExamItemDraft {
  code: string;
  course_code: string;
  course_name: string;
  section_codes_text: string;
  common_group: string;
  invigilators: string[];
  min_capacity: number;
  allowed_slots: string[];
  fixed_day: string;
  fixed_slot_code: string;
}

export interface ExamSetupDraft {
  exam_days: string[];
  slots: ExamSlotDraft[];
  invigilators: InvigilatorDraft[];
  exams: ExamItemDraft[];
}

export const MID_EXAM_PRESET_SLOTS: ExamSlotDraft[] = [
  { code: "S1", label: "Morning 1 (2:30-4:00 EC)", sort_order: 1, start_time: "2:30", duration_minutes: "90" },
  { code: "S2", label: "Morning 2 (4:00-5:30 EC)", sort_order: 2, start_time: "4:00", duration_minutes: "90" },
  { code: "S3", label: "Afternoon (8:00-9:30 EC)", sort_order: 3, start_time: "8:00", duration_minutes: "90" },
];

export const FINAL_EXAM_PRESET_SLOTS: ExamSlotDraft[] = [
  { code: "AM", label: "Morning (2:30-5:30 EC)", sort_order: 1, start_time: "2:30", duration_minutes: "180" },
  { code: "PM", label: "Afternoon (8:00-11:00 EC)", sort_order: 2, start_time: "8:00", duration_minutes: "180" },
];

export const EMPTY_DRAFT: ExamSetupDraft = {
  exam_days: [],
  slots: FINAL_EXAM_PRESET_SLOTS.map((s) => ({ ...s })),
  invigilators: [],
  exams: [],
};

export function setupResponseToDraft(res: ExamSetupResponse): ExamSetupDraft {
  return {
    exam_days: res.exam_days.length > 0 ? [...res.exam_days] : [],
    slots:
      res.slots.length > 0
        ? res.slots.map((s) => ({
            code: s.code,
            label: s.label,
            sort_order: s.sort_order,
            start_time: s.start_time ?? "",
            duration_minutes: s.duration_minutes != null ? String(s.duration_minutes) : "",
          }))
        : FINAL_EXAM_PRESET_SLOTS.map((s) => ({ ...s })),
    invigilators: res.invigilators.map((i) => ({
      name: i.name,
      available_days: [...i.available_days],
    })),
    exams: res.exams.map((ex) => ({
      code: ex.code,
      course_code: ex.course_code,
      course_name: ex.course_name,
      section_codes_text: ex.section_codes.join(", "),
      common_group: ex.common_group || "",
      invigilators: [...ex.invigilators],
      min_capacity: ex.min_capacity,
      allowed_slots: [...(ex.allowed_slots ?? [])],
      fixed_day: ex.fixed_day ?? "",
      fixed_slot_code: ex.fixed_slot_code ?? "",
    })),
  };
}

export function draftToPayload(draft: ExamSetupDraft) {
  const validDays = draft.exam_days.map((d) => d.trim()).filter(Boolean);
  const validSlotCodes = new Set(draft.slots.map((s) => s.code.trim()).filter(Boolean));
  return {
    exam_days: validDays,
    slots: draft.slots.map((s, idx) => ({
      code: s.code.trim(),
      label: s.label.trim(),
      sort_order: Number.isFinite(Number(s.sort_order)) ? Number(s.sort_order) : idx,
      start_time: s.start_time.trim() || null,
      duration_minutes: s.duration_minutes.trim() ? Number(s.duration_minutes.trim()) : null,
    })),
    invigilators: draft.invigilators
      .filter((inv) => inv.name.trim())
      .map((inv) => ({
        name: inv.name.trim(),
        available_days: inv.available_days.filter((d) => validDays.includes(d)),
      })),
    exams: draft.exams.map((ex) => {
      const fixedDay = ex.fixed_day.trim();
      const fixedSlot = ex.fixed_slot_code.trim();
      return {
        code: ex.code.trim(),
        course_code: ex.course_code.trim(),
        course_name: ex.course_name.trim(),
        section_codes: ex.section_codes_text
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        common_group: ex.common_group.trim(),
        invigilators: ex.invigilators,
        min_capacity: Number.isFinite(Number(ex.min_capacity)) ? Number(ex.min_capacity) : 0,
        allowed_slots: ex.allowed_slots.filter((c) => validSlotCodes.has(c)),
        fixed_day: fixedDay || null,
        fixed_slot_code: fixedSlot || null,
      };
    }),
  };
}

export function validateDraft(draft: ExamSetupDraft): string[] {
  const issues: string[] = [];
  const days = draft.exam_days.map((d) => d.trim()).filter(Boolean);
  if (days.length === 0) issues.push("Add at least one exam day.");
  if (draft.slots.length === 0) issues.push("Add at least one exam slot.");
  draft.slots.forEach((s, i) => {
    if (!s.code.trim() || !s.label.trim()) {
      issues.push(`Slot #${i + 1} needs both a code and a time label.`);
    }
  });
  if (draft.exams.length === 0) issues.push("Add at least one exam.");
  draft.exams.forEach((ex, i) => {
    if (!ex.code.trim()) issues.push(`Exam #${i + 1} is missing an exam code.`);
    if (!ex.course_code.trim() || !ex.course_name.trim()) {
      issues.push(`Exam #${i + 1} needs both a course code and course name.`);
    }
    const secs = ex.section_codes_text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (secs.length === 0) issues.push(`Exam #${i + 1} needs at least one section code.`);
    if (!Number.isFinite(ex.min_capacity) || ex.min_capacity < 0) {
      issues.push(`Exam #${i + 1} minimum capacity must be 0 (auto from enrollment) or higher.`);
    }
  });
  return issues;
}

export function validateExamItem(ex: ExamItemDraft): string[] {
  const issues: string[] = [];
  if (!ex.code.trim()) issues.push("Exam code is required.");
  if (!ex.course_code.trim()) issues.push("Course code is required.");
  if (!ex.course_name.trim()) issues.push("Course name is required.");
  const secs = ex.section_codes_text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  if (secs.length === 0) issues.push("Enter at least one section code.");
  if (!Number.isFinite(ex.min_capacity) || ex.min_capacity < 0) {
    issues.push("Minimum capacity must be 0 (auto from enrollment) or higher.");
  }
  return issues;
}

/** Extract department prefix and year number heuristically from a section code like "CS-2A" or "SE-Y3-G1". */
export function parseSectionMeta(sectionCodesText: string): { departments: string[]; years: string[] } {
  const codes = sectionCodesText
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const departments = new Set<string>();
  const years = new Set<string>();
  for (const code of codes) {
    const mDash = code.match(/^([A-Za-z][A-Za-z0-9 &/]*?)[-_\s]+(?:Y(?:ear)?[-_\s]*)?(\d)/i);
    if (mDash) {
      departments.add(mDash[1].trim());
      years.add(mDash[2]);
    } else {
      const prefix = code.split(/[-_\s]/)[0];
      if (prefix) departments.add(prefix);
    }
  }
  return {
    departments: Array.from(departments),
    years: Array.from(years),
  };
}
