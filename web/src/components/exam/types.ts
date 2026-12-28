import type { ExamKind, ExamSetupResponse } from "../../api/client";

export interface ExamSlotDraft {
  code: string;
  label: string;
  sort_order: number;
  start_time: string;
  duration_minutes: string;
  is_exception_only: boolean;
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
  rest_day_exception: boolean;
  rest_day_exception_reason: string;
}

export interface ProgramYearOverrideDraft {
  program: string;
  year: string;
  time: string;
}

export interface ExamSetupDraft {
  exam_kind: ExamKind;
  exam_days: string[];
  exam_duration_minutes: number;
  min_rest_days: number;
  min_rest_days_hard: boolean;
  year_usual_slots: Record<string, string>;
  program_year_overrides: ProgramYearOverrideDraft[];
  slots: ExamSlotDraft[];
  invigilators: InvigilatorDraft[];
  exams: ExamItemDraft[];
}

export const DEFAULT_YEAR_USUAL_SLOTS: Record<string, string> = {
  "2": "8:00",
  "3+": "2:30",
};

export const MID_EXAM_PRESET_SLOTS: ExamSlotDraft[] = [
  { code: "AM", label: "Morning (2:30-4:00 EC)", sort_order: 1, start_time: "2:30", duration_minutes: "90", is_exception_only: false },
  { code: "EX4", label: "Late Morning Exception (4:00-5:30 EC)", sort_order: 2, start_time: "4:00", duration_minutes: "90", is_exception_only: true },
  { code: "PM", label: "Afternoon (8:00-9:30 EC)", sort_order: 3, start_time: "8:00", duration_minutes: "90", is_exception_only: false },
];

export const FINAL_EXAM_PRESET_SLOTS: ExamSlotDraft[] = [
  { code: "AM", label: "Morning (2:30-5:30 EC)", sort_order: 1, start_time: "2:30", duration_minutes: "180", is_exception_only: false },
  { code: "EX4", label: "Late Morning Exception (4:00-7:00 EC)", sort_order: 2, start_time: "4:00", duration_minutes: "180", is_exception_only: true },
  { code: "PM", label: "Afternoon (8:00-11:00 EC)", sort_order: 3, start_time: "8:00", duration_minutes: "180", is_exception_only: false },
];

export function emptyDraftForKind(kind: ExamKind = "mid"): ExamSetupDraft {
  const isFinal = kind === "final";
  return {
    exam_kind: kind,
    exam_days: [],
    exam_duration_minutes: isFinal ? 180 : 90,
    min_rest_days: isFinal ? 1 : 0,
    min_rest_days_hard: isFinal,
    year_usual_slots: { ...DEFAULT_YEAR_USUAL_SLOTS },
    program_year_overrides: [],
    slots: (isFinal ? FINAL_EXAM_PRESET_SLOTS : MID_EXAM_PRESET_SLOTS).map((s) => ({ ...s })),
    invigilators: [],
    exams: [],
  };
}

export const EMPTY_DRAFT: ExamSetupDraft = emptyDraftForKind("mid");

export function setupResponseToDraft(
  res: ExamSetupResponse,
  fallbackKind: ExamKind = "mid"
): ExamSetupDraft {
  const kind: ExamKind = res.exam_kind ?? fallbackKind;
  const isFinal = kind === "final";
  const presetSlots = isFinal ? FINAL_EXAM_PRESET_SLOTS : MID_EXAM_PRESET_SLOTS;
  return {
    exam_kind: kind,
    exam_days: res.exam_days.length > 0 ? [...res.exam_days] : [],
    exam_duration_minutes: res.exam_duration_minutes ?? (isFinal ? 180 : 90),
    min_rest_days: res.min_rest_days ?? (isFinal ? 1 : 0),
    min_rest_days_hard: res.min_rest_days_hard ?? isFinal,
    year_usual_slots:
      res.year_usual_slots && Object.keys(res.year_usual_slots).length > 0
        ? { ...res.year_usual_slots }
        : { ...DEFAULT_YEAR_USUAL_SLOTS },
    program_year_overrides: Object.entries(res.program_year_usual_slots ?? {})
      .filter(([k, v]) => k.includes(":") && v.trim())
      .map(([k, v]) => {
        const idx = k.lastIndexOf(":");
        return {
          program: k.slice(0, idx).trim(),
          year: k.slice(idx + 1).trim(),
          time: v.trim(),
        };
      }),
    slots:
      res.slots.length > 0
        ? res.slots.map((s) => ({
            code: s.code,
            label: s.label,
            sort_order: s.sort_order,
            start_time: s.start_time ?? "",
            duration_minutes: s.duration_minutes != null ? String(s.duration_minutes) : "",
            is_exception_only: Boolean(s.is_exception_only ?? s.start_time === "4:00"),
          }))
        : presetSlots.map((s) => ({ ...s })),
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
      rest_day_exception: Boolean(ex.rest_day_exception),
      rest_day_exception_reason: ex.rest_day_exception_reason ?? "",
    })),
  };
}

export function draftToPayload(draft: ExamSetupDraft) {
  const validDays = draft.exam_days.map((d) => d.trim()).filter(Boolean);
  const validSlotCodes = new Set(draft.slots.map((s) => s.code.trim()).filter(Boolean));
  const cleanYearSlots: Record<string, string> = {};
  for (const [k, v] of Object.entries(draft.year_usual_slots || {})) {
    if (k.trim() && v.trim()) {
      cleanYearSlots[k.trim()] = v.trim();
    }
  }
  const cleanProgramYearSlots: Record<string, string> = {};
  for (const row of draft.program_year_overrides || []) {
    const prog = row.program.trim();
    const yr = row.year.trim();
    const tm = row.time.trim();
    if (prog && yr && tm) {
      cleanProgramYearSlots[`${prog}:${yr}`] = tm;
    }
  }
  return {
    exam_kind: draft.exam_kind,
    exam_days: validDays,
    exam_duration_minutes: draft.exam_duration_minutes,
    min_rest_days: draft.min_rest_days,
    min_rest_days_hard: draft.min_rest_days_hard,
    year_usual_slots: cleanYearSlots,
    program_year_usual_slots: cleanProgramYearSlots,
    slots: draft.slots.map((s, idx) => ({
      code: s.code.trim(),
      label: s.label.trim(),
      sort_order: Number.isFinite(Number(s.sort_order)) ? Number(s.sort_order) : idx,
      start_time: s.start_time.trim() || null,
      duration_minutes: s.duration_minutes.trim() ? Number(s.duration_minutes.trim()) : null,
      is_exception_only: Boolean(s.is_exception_only),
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
        rest_day_exception: Boolean(ex.rest_day_exception),
        rest_day_exception_reason: ex.rest_day_exception_reason.trim(),
      };
    }),
  };
}

export function validateDraft(draft: ExamSetupDraft): string[] {
  const issues: string[] = [];
  const days = draft.exam_days.map((d) => d.trim()).filter(Boolean);
  if (days.length === 0) issues.push("Add at least one exam day.");
  if (draft.slots.length === 0) issues.push("Add at least one exam slot.");
  (draft.program_year_overrides || []).forEach((ov, i) => {
    const hasAny = ov.program.trim() || ov.year.trim() || ov.time.trim();
    if (hasAny && (!ov.program.trim() || !ov.year.trim() || !ov.time.trim())) {
      issues.push(
        `Program override #${i + 1} needs Program, Year, and Usual Time (or remove the row).`
      );
    }
  });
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
