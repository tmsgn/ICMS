/**
 * Typed API client for the ICMS FastAPI backend.
 * Uses OpenAPI-generated types in ./schema.d.ts and VITE_API_URL.
 */

export const API_BASE_URL: string = (
  import.meta.env.VITE_API_URL || "http://127.0.0.1:8000"
)
  .trim()
  .replace(/\/+$/, "");

const TOKEN_STORAGE_KEY = "icms_access_token";

let memoryToken: string | null = null;
let onUnauthorizedHandler: (() => void) | null = null;

export function setOnUnauthorized(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler;
}

export function getToken(): string | null {
  if (memoryToken) return memoryToken;
  try {
    const stored = window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
    if (stored) {
      memoryToken = stored;
      return stored;
    }
  } catch {
    // sessionStorage may be blocked in restricted browser contexts
  }
  return null;
}

export function setToken(token: string | null): void {
  memoryToken = token;
  try {
    if (token) {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function extractMessage(body: unknown, fallback: string): string {
  if (typeof body === "string" && body.trim()) return body;
  if (body && typeof body === "object") {
    const d = (body as { detail?: unknown }).detail;
    if (typeof d === "string") return d;
    if (d && typeof d === "object" && "message" in d && typeof (d as { message: unknown }).message === "string") {
      return (d as { message: string }).message;
    }
  }
  return fallback;
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  formData?: FormData;
  auth?: boolean;
  responseType?: "json" | "blob";
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const { method = "GET", body, formData, auth = true, responseType = "json" } = options;
  const headers: Record<string, string> = {};
  if (auth) {
    const token = getToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }
  let fetchBody: BodyInit | undefined;
  if (formData) {
    fetchBody = formData;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    fetchBody = JSON.stringify(body);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: fetchBody,
  });

  if (response.status === 401 && auth) {
    setToken(null);
    if (onUnauthorizedHandler) {
      onUnauthorizedHandler();
    }
  }

  if (!response.ok) {
    let parsed: unknown = null;
    try {
      parsed = await response.json();
    } catch {
      try {
        parsed = await response.text();
      } catch {
        parsed = null;
      }
    }
    const detail = parsed && typeof parsed === "object" && "detail" in parsed
      ? (parsed as { detail: unknown }).detail
      : parsed;
    throw new ApiError(
      response.status,
      extractMessage(parsed, `Request failed (${response.status})`),
      detail
    );
  }

  if (responseType === "blob") {
    return (await response.blob()) as unknown as T;
  }
  return (await response.json()) as T;
}

// ------------------------------------------------------------------ Typed endpoint helpers

export type UserRole =
  | "admin"
  | "timetable_officer"
  | "dorm_officer"
  | "cafeteria_officer"
  | "cafeteria_gate"
  | "dorm_proctor";

export interface AuthUser {
  id: number;
  username: string;
  role: UserRole;
  faculty_id?: number | null;
  faculty_code?: string | null;
  faculty_name?: string | null;
}

export interface FacultySummary {
  id: number;
  code: string;
  name: string;
  short_name: string | null;
  is_active: boolean;
}

export interface PublicFacultyInfo {
  code: string;
  name: string;
  short_name: string | null;
}

export interface PublicFacultySummary {
  code: string;
  name: string;
  short_name: string | null;
  departments_count: number;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export interface TermSummary {
  id: number;
  name: string;
  academic_year: string;
  semester: string;
  working_days: number[];
  faculty_id?: number;
  faculty_code?: string;
  faculty_name?: string;
}

export interface TermSettings {
  working_days?: number[];
  solver_time_limit_seconds: number;
  w_gap: number;
  w_day_length: number;
  w_home_room: number;
  w_extra_room: number;
  w_room_switch: number;
  w_afternoon: number;
  w_start: number;
  band_mode: boolean;
  allow_single_period_in_band_mode?: boolean;
  allow_cross_band_sessions?: boolean;
  one_lab_per_half_day: boolean;
  random_seed: number | null;
  exam_duration_minutes?: number;
  w_exam_room_stability?: number;
  min_rest_days?: number;
  min_rest_days_hard?: boolean;
  seating_ratio?: number;
  use_ethiopian_clock?: boolean;
}

export interface TermSettingsResponse {
  term_id: number;
  settings: TermSettings;
  defaults: TermSettings;
}

export interface GenerationCompleteness {
  required_sessions: number;
  scheduled_sessions: number;
  unplaced_sessions: number;
  required_periods: number;
  scheduled_periods: number;
}

export interface ImportIssue {
  sheet?: string;
  row: number;
  column: string;
  message: string;
}

export interface ImportSettingChange {
  key: string;
  label: string;
  current_value: unknown;
  new_value: unknown;
}

export interface LecturerMatchCandidateItem {
  campus_lecturer_id: number;
  canonical_name: string;
  title: string;
  staff_id: string | null;
  faculties: string[];
  score: number;
  reason: string;
}

export interface LecturerMatchGroup {
  incoming_name: string;
  staff_id: string | null;
  candidates: LecturerMatchCandidateItem[];
}

export interface LecturerResolution {
  action: "link" | "create_new";
  campus_lecturer_id?: number;
}

export type LecturerResolutionsMap = Record<string, LecturerResolution>;

export interface TermImportPreviewResponse {
  batch_id: number;
  term_id: number;
  status: string;
  ok: boolean;
  counts: {
    errors: number;
    warnings: number;
    sections: number;
    courses: number;
    teachers: number;
    rooms: number;
    offerings: number;
  };
  errors: ImportIssue[];
  warnings: ImportIssue[];
  settings_changes?: ImportSettingChange[];
  duplicates?: Array<{ row: number; key: string; message: string }>;
  changed_values?: Array<{ row: number; changes: Record<string, { old: unknown; new: unknown }> }>;
  looks_like_exam_sheet?: boolean;
  lecturer_match_candidates?: LecturerMatchGroup[];
}

export interface ImportBatchItem {
  batch_id: number;
  kind: string;
  filename: string;
  uploaded_by: number | null;
  status: string;
  counts: Record<string, number>;
  created_at: string | null;
  committed_at: string | null;
}

export interface JobStatusResponse {
  job_id: number;
  term_id: number;
  schedule_type: "class" | "exam";
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  seed: number | null;
  version_id: number | null;
  diagnostics: string[];
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  completeness?: GenerationCompleteness | null;
}

export interface VersionSummaryMetrics {
  required_sessions?: number;
  scheduled_sessions?: number;
  unplaced_sessions?: number;
  required_periods?: number;
  scheduled_periods?: number;
  group_days_over_8_periods?: number;
  days_starting_after_first_band?: number;
  group_days_with_L_5?: number;
  total_gaps?: number;
  total_leading_empty_periods?: number;
  group_days_with_2plus_afternoon_nonlab?: number;
  group_days_with_exactly_1_afternoon_nonlab?: number;
  sections_using_more_than_one_room?: number;
  non_home_room_sessions?: number;
  mid_half_day_room_switches?: number;
  section_half_days_with_multiple_lab_blocks?: number;
}

export interface VersionSummary {
  id: number;
  term_id: number;
  schedule_type: "class" | "exam";
  version_number: number;
  status: "draft" | "published";
  seed: number | null;
  solver_status: string;
  objective_value: number | null;
  manually_edited: boolean;
  published_at: string | null;
  violations_count?: number;
  metrics?: VersionSummaryMetrics;
}

export interface ReservedSlotInfo {
  day: number;
  start: number;
  end: number;
  label: string;
}

export interface VersionResourcesResponse {
  version_id: number;
  term_id: number;
  sections: Array<{
    key: string;
    code: string;
    display_name: string;
    department: string;
    program: string;
    year: number;
    home_rooms?: string[];
    reserved_slots?: ReservedSlotInfo[];
  }>;
  teachers: Array<{
    key: string;
    name: string;
    title: string;
  }>;
  rooms: Array<{
    key: string;
    code: string;
    display_name: string;
    building: string;
    room_type: string;
    room_types?: string[];
    capacity: number;
  }>;
}

export interface OfficerGridEntry {
  session_code: string;
  occurrence: number;
  day: number;
  day_name: string;
  start: number;
  end: number;
  start_block: string | null;
  end_block: string | null;
  start_label: string;
  end_label: string;
  rowspan: number;
  course_code: string;
  course_name: string;
  session_type: string;
  group: string | null;
  pair_key?: string | null;
  parallel_lab_key?: string | null;
  teacher_roles?: Record<string, string>;
  instructor_attends_lab?: boolean;
  is_lab_pair?: boolean;
  is_combined?: boolean;
  teachers: string[];
  sections: string[];
  section_codes: string[];
  room: string;
  room_display: string;
  lines: string[];
  manually_edited: boolean;
}

export interface OfficerGridCell {
  type: "time" | "empty" | "lunch" | "reserved" | "session";
  code?: string;
  label?: string;
  time?: string;
  day?: number;
  start_block?: string;
  rowspan?: number;
  colspan?: number;
  lines?: string[];
  entries?: OfficerGridEntry[];
}

export interface OfficerGridResponse {
  version_id: number;
  term_id: number;
  term_name: string;
  version_number: number;
  status: "draft" | "published";
  manually_edited: boolean;
  last_modified?: string;
  can_undo?: boolean;
  can_redo?: boolean;
  kind: "section" | "teacher" | "room";
  key: string;
  label: string;
  days: string[];
  day_numbers?: number[];
  rows: OfficerGridCell[][];
  cells: OfficerGridEntry[];
}

export interface QualityDeltaInfo {
  idle_periods_delta: number;
  long_days_delta: number;
  room_changes_delta: number;
  leaves_home_room: boolean;
  uses_home_room: boolean;
  summary: string[];
}

export interface ValidRoomOptionInfo {
  room_code: string;
  room_display: string;
  is_home_room: boolean;
  is_current_room: boolean;
  quality_delta: QualityDeltaInfo;
}

export interface SwapCandidateInfo extends ClassPlacement {
  quality_delta: QualityDeltaInfo;
}

export interface SlotFeasibilityInfo {
  day: number;
  day_name: string;
  start_block: string;
  start_minute: number;
  end_minute: number;
  time_label: string;
  primary_start_block: string;
  partner_start_block: string | null;
  is_current: boolean;
  valid: boolean;
  valid_rooms: ValidRoomOptionInfo[];
  blocking_reasons: ViolationItem[];
  swap_candidates: SwapCandidateInfo[];
}

export interface FeasibleMovesResponse {
  version_id: number;
  last_modified: string;
  locked: boolean;
  lock_reason: string | null;
  session_code: string;
  occurrence: number;
  course_name: string;
  session_type: string;
  is_lab_pair: boolean;
  partner_session_code: string | null;
  is_combined: boolean;
  unit_description: string | null;
  has_any_valid_move: boolean;
  has_any_valid_swap: boolean;
  blocking_summary: Array<{ kind: string; rule_label: string; count: number }>;
  slots: SlotFeasibilityInfo[];
  compute_ms: number;
}

export interface EditHistoryEntry {
  seq: number;
  op: string;
  summary: string;
  actor_id: number | null;
  timestamp: string | null;
  active: boolean;
}

export interface VersionHistoryResponse {
  version_id: number;
  last_modified: string;
  can_undo: boolean;
  can_redo: boolean;
  cursor: number;
  history_limit?: number;
  history_trimmed?: boolean;
  trimmed_count?: number;
  edit_history: EditHistoryEntry[];
}

export interface ClassPlacement {
  session_code: string;
  occurrence: number;
  day: number;
  start: number;
  end: number;
  room_code: string;
  course_code?: string;
  course_name?: string;
  session_type?: string;
  group?: string | null;
  pair_key?: string | null;
  is_combined?: boolean;
  sections?: string[];
  teachers?: string[];
  day_name?: string;
  time_label?: string;
  room_display?: string;
  display_label?: string;
}

export type ExamKind = "mid" | "final";

export interface ExamSlotSummary {
  code: string;
  label: string;
  order: number;
  is_exception_only?: boolean;
}

export interface CrossYearCommonGroup {
  common_group: string;
  is_common_group?: boolean;
  exam_codes: string[];
  course_codes: string[];
  course_names: string[];
  years: number[];
  sections_by_year: Record<string, string[]>;
  usual_times_by_year: Record<string, string | null>;
  distinct_usual_times: string[];
  has_time_conflict: boolean;
  chosen_slot_codes: string[];
  chosen_slot_code: string | null;
  needs_officer_choice: boolean;
}

export interface ExamMovedRoomItem {
  exam_code: string;
  course_code: string;
  course_name: string;
  day: string;
  slot_code: string;
  slot_label: string;
  time: string;
  room_code: string;
  primary_room: string;
  reason_code: string;
  reason: string;
}

export interface ExamSectionRoomSummary {
  section_code: string;
  section_display: string;
  year: number;
  primary_room: string;
  rooms: string[];
  room_count: number;
  exam_count: number;
  moved_exams: ExamMovedRoomItem[];
}

export interface ExamRoomSummary {
  sections_total: number;
  sections_single_room: number;
  sections_moved: number;
  section_rooms: ExamSectionRoomSummary[];
}

export interface ExamRestDayExceptionItem {
  section_code: string;
  section_display: string;
  year: number;
  first_exam_code: string;
  first_course: string;
  first_day: string;
  second_exam_code: string;
  second_course: string;
  second_day: string;
  free_days: number;
  required_free_days: number;
  reason: string;
}

export interface ExamUnusualTimeExceptionItem {
  exam_code: string;
  course_code: string;
  course_name: string;
  section_codes: string[];
  years: number[];
  common_group: string;
  day: string;
  slot_code: string;
  time: string;
  usual_times: string[];
  is_exception_slot: boolean;
  reason: string;
}

export interface ExamEarlyDateExceptionItem {
  exam_code: string;
  course_code: string;
  course_name: string;
  section_codes: string[];
  common_group: string;
  day: string;
  slot_code: string;
  time: string;
  period_start: string;
  days_early: number;
  reason: string;
}

export interface ExamExceptionsReport {
  rest_day_exceptions: ExamRestDayExceptionItem[];
  unusual_time_exceptions: ExamUnusualTimeExceptionItem[];
  early_date_exceptions?: ExamEarlyDateExceptionItem[];
  total_count: number;
}

export interface ExamPlacement {
  exam_code: string;
  course_code?: string;
  course_name?: string;
  section_codes?: string[];
  common_group?: string;
  invigilators?: string[];
  rest_day_exception?: boolean;
  rest_day_exception_reason?: string;
  is_early_exception?: boolean;
  day: string;
  slot_code: string;
  slot_label?: string;
  room_code: string;
}

export interface TermRoom {
  id: number;
  code: string;
  building: string;
  capacity: number;
  room_type: string;
  room_types?: string[];
  display_name: string;
  canonical_code?: string;
  campus_room_id?: number | null;
}

export interface TermRoomUpsertPayload {
  code: string;
  building?: string;
  capacity: number;
  room_type?: string;
  room_types?: string[] | null;
  display_name?: string;
}

export interface ExamSetupResponse {
  term_id: number;
  exam_kind?: ExamKind;
  has_setup: boolean;
  exam_days: string[];
  exam_duration_minutes?: number;
  min_rest_days?: number;
  min_rest_days_hard?: boolean;
  year_usual_slots?: Record<string, string>;
  program_year_usual_slots?: Record<string, string>;
  programs?: string[];
  cross_year_common_groups?: CrossYearCommonGroup[];
  slots: Array<{
    code: string;
    label: string;
    sort_order: number;
    start_time?: string | null;
    start_minute?: number | null;
    duration_minutes?: number | null;
    is_exception_only?: boolean;
  }>;
  invigilators: Array<{ name: string; available_days: string[] }>;
  exams: Array<{
    code: string;
    course_code: string;
    course_name: string;
    section_codes: string[];
    common_group: string;
    invigilators: string[];
    min_capacity: number;
    allowed_slots?: string[];
    fixed_day?: string | null;
    fixed_slot_code?: string | null;
    rest_day_exception?: boolean;
    rest_day_exception_reason?: string;
  }>;
}

export interface ViolationItem {
  kind: string;
  rule_label?: string;
  message: string;
  display_message?: string;
}

export interface VersionDetail extends VersionSummary {
  last_modified?: string;
  can_undo?: boolean;
  can_redo?: boolean;
  history_limit?: number;
  history_trimmed?: boolean;
  trimmed_count?: number;
  edit_history?: EditHistoryEntry[];
  metrics: {
    group_days_over_8_periods?: number;
    days_starting_after_first_band?: number;
    total_gaps?: number;
    sections_using_more_than_one_room?: number;
    section_half_days_with_multiple_lab_blocks?: number;
    rooms_per_section?: Array<{
      section: string;
      display_name: string;
      rooms: string[];
      distinct_rooms: number;
      home_room: string | null;
      uses_home_room: boolean;
    }>;
  };
  placements: ClassPlacement[] | ExamPlacement[];
  violations: ViolationItem[];
  exam_kind?: ExamKind | null;
  exam_duration_minutes?: number;
  min_rest_days?: number;
  min_rest_days_hard?: boolean;
  year_usual_slots?: Record<string, string>;
  program_year_usual_slots?: Record<string, string>;
  exam_days?: string[];
  normal_exam_days?: string[];
  exam_slots?: ExamSlotSummary[];
  room_summary?: ExamRoomSummary;
  exceptions?: ExamExceptionsReport;
}

export interface ExamImportBatchSummary {
  batch_id: number;
  term_id: number;
  kind: string;
  filename: string;
  uploaded_by: number | null;
  status: string;
  counts: Record<string, number>;
  created_at: string | null;
  committed_at: string | null;
}

export interface ExamWorkbookPreviewResponse {
  batch_id: number;
  term_id: number;
  status: string;
  ok: boolean;
  counts: {
    errors: number;
    warnings: number;
    days: number;
    slots: number;
    exams: number;
    invigilators: number;
  };
  errors: ImportIssue[];
  warnings: ImportIssue[];
  exam_days: string[];
}

export interface ExamFromOfferingsPreviewResponse {
  term_id: number;
  exam_kind?: ExamKind;
  counts: {
    exams: number;
    sections: number;
    common_groups: number;
  };
  cross_year_common_groups?: CrossYearCommonGroup[];
  exams: Array<{
    code: string;
    department: string;
    year: number;
    section_codes: string[];
    course_code: string;
    course_name: string;
    common_group: string;
    min_capacity: number;
    grouping_reason?: "same_code" | "same_title" | null;
    suggested_exclude?: boolean;
  }>;
}

export interface ConfirmExamsFromOfferingsPayload {
  excluded_codes?: string[];
  common_group_overrides?: Record<string, string>;
  allowed_slots_overrides?: Record<string, string[]>;
  fixed_day_overrides?: Record<string, string | null>;
  fixed_slot_overrides?: Record<string, string | null>;
  common_group_slot_choices?: Record<string, string>;
}

export interface BduExamSheetValidationResponse {
  term_id: number;
  exam_kind?: ExamKind;
  filename: string;
  ok: boolean;
  rows_parsed: number;
  schedule_year?: number | null;
  exam_duration_minutes?: number;
  counts: {
    rows_parsed: number;
    violations: number;
    errors: number;
    warnings: number;
    unchecked_rows?: number;
    suggested_sections: number;
    suggested_rooms: number;
  };
  violations: Array<{
    kind: string;
    rule_label: string;
    message: string;
    rows: number[];
  }>;
  issues: Array<{
    severity: "error" | "warning";
    row: number;
    rows?: number[];
    count?: number;
    column: string;
    kind: string;
    rule_label: string;
    message: string;
  }>;
  unchecked_rows?: Array<{
    row: number;
    section: string;
    course_code: string;
    course_title: string;
    raw_date: string;
    reason: string;
  }>;
  excel_datetime_rows?: number[];
  room_capacity_checked?: boolean;
  room_capacity_note?: string | null;
  suggested_sections: Array<{
    code: string;
    label?: string;
    department: string;
    year: number | null;
    section: string;
    first_row: number;
  }>;
  suggested_rooms: Array<{
    code: string;
    normalized_code: string;
    first_row: number;
  }>;
  draft_version_id: number | null;
}

export type ExamPdfLayout = "full" | "bdu" | "master" | "sections";
export type ExamExcelLayout = "master" | "bdu";

export interface PublicExamRow {
  date: string;
  date_display: string;
  weekday: string;
  time: string;
  slot_label: string;
  course_code: string;
  course_title: string;
  room: string;
  is_early_exception?: boolean;
}

export interface PublicSectionExams {
  term_name: string;
  academic_year: string;
  semester: string;
  exam_kind?: ExamKind;
  available_exam_kinds?: ExamKind[];
  faculty?: PublicFacultyInfo;
  department: { code: string; name: string };
  section: { code: string; display_name: string; program: string; year: number };
  exams: PublicExamRow[];
  published_at: string | null;
}

export interface PublicDepartment {
  id: number;
  code: string;
  name: string;
  faculty?: PublicFacultyInfo;
  exam_kind?: ExamKind;
  available_exam_kinds?: ExamKind[];
  sections: Array<{
    code: string;
    display_name: string;
    program: string;
    year: number;
  }>;
}

export interface PublicGridCell {
  type: "time" | "empty" | "lunch" | "reserved" | "session";
  label?: string;
  time?: string;
  day?: number;
  start_block?: string;
  rowspan?: number;
  colspan?: number;
  lines?: string[];
}

export interface PublicSectionTimetable {
  term_name: string;
  faculty?: PublicFacultyInfo;
  department: { code: string; name: string };
  section: { code: string; display_name: string; program: string; year: number };
  days: string[];
  rows: PublicGridCell[][];
  published_at: string | null;
}

function buildQuery(params: Record<string, string | number | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      qs.set(k, String(v));
    }
  }
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export const api = {
  login: (username: string, password: string) =>
    apiRequest<LoginResponse>("/auth/login", {
      method: "POST",
      body: { username, password },
      auth: false,
    }),

  me: () => apiRequest<AuthUser>("/auth/me"),

  listFaculties: () => apiRequest<FacultySummary[]>("/timetable/faculties"),

  createFaculty: (payload: { code: string; name: string; short_name?: string | null }) =>
    apiRequest<FacultySummary>("/timetable/faculties", { method: "POST", body: payload }),

  listTerms: (facultyId?: number | null) =>
    apiRequest<TermSummary[]>(`/timetable/terms${buildQuery({ faculty_id: facultyId })}`),

  createTerm: (payload: {
    name: string;
    academic_year: string;
    semester: string;
    working_days?: number[];
    faculty_id?: number | null;
  }) => apiRequest<TermSummary>("/timetable/terms", { method: "POST", body: payload }),

  downloadTemplate: () =>
    apiRequest<Blob>("/timetable/template", { responseType: "blob" }),

  previewTermWorkbook: (termId: number, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiRequest<TermImportPreviewResponse>(`/timetable/terms/${termId}/import/preview`, {
      method: "POST",
      formData: fd,
    });
  },

  confirmTermWorkbook: (
    termId: number,
    batchId: number,
    allowDelete = false,
    lecturerResolutions?: LecturerResolutionsMap
  ) =>
    apiRequest<{ batch_id: number; term_id: number; status: string; counts: Record<string, number> }>(
      `/timetable/terms/${termId}/import/${batchId}/confirm?allow_delete=${allowDelete}`,
      lecturerResolutions !== undefined
        ? {
            method: "POST",
            body: {
              allow_delete: allowDelete,
              lecturer_resolutions: lecturerResolutions,
            },
          }
        : { method: "POST" }
    ),

  cancelTermWorkbook: (termId: number, batchId: number) =>
    apiRequest<{ batch_id: number; term_id: number; status: string }>(
      `/timetable/terms/${termId}/import/${batchId}/cancel`,
      { method: "POST" }
    ),

  listTermImportBatches: (termId: number) =>
    apiRequest<Array<ImportBatchItem & { term_id: number }>>(
      `/timetable/terms/${termId}/import/batches`
    ),

  listWorkbookBatches: () =>
    apiRequest<ImportBatchItem[]>("/imports/timetable_workbook/batches"),

  startGeneration: (termId: number, timeLimitSeconds?: number, randomSeed?: number) =>
    apiRequest<{ job_id: number; status: string; seed: number }>(
      `/timetable/terms/${termId}/generate`,
      {
        method: "POST",
        body: {
          time_limit_seconds: timeLimitSeconds ?? null,
          random_seed: randomSeed ?? null,
        },
      }
    ),

  startRegeneration: (termId: number, timeLimitSeconds?: number) =>
    apiRequest<{ job_id: number; status: string; seed: number }>(
      `/timetable/terms/${termId}/regenerate`,
      {
        method: "POST",
        body: { time_limit_seconds: timeLimitSeconds ?? null },
      }
    ),

  getJob: (jobId: number) => apiRequest<JobStatusResponse>(`/timetable/jobs/${jobId}`),

  cancelJob: (jobId: number) =>
    apiRequest<{ job_id: number; status: string }>(`/timetable/jobs/${jobId}/cancel`, {
      method: "POST",
    }),

  getTermSettings: (termId: number) =>
    apiRequest<TermSettingsResponse>(`/timetable/terms/${termId}/settings`),

  updateTermSettings: (termId: number, patch: Partial<TermSettings>) =>
    apiRequest<TermSettingsResponse>(`/timetable/terms/${termId}/settings`, {
      method: "PATCH",
      body: patch,
    }),

  listVersions: (
    termId: number,
    scheduleType: "class" | "exam" = "class",
    examKind?: ExamKind
  ) =>
    apiRequest<VersionSummary[]>(
      `/timetable/terms/${termId}/versions${buildQuery({
        schedule_type: scheduleType,
        exam_kind: scheduleType === "exam" ? examKind : undefined,
      })}`
    ),

  getVersion: (versionId: number) =>
    apiRequest<VersionDetail>(`/timetable/versions/${versionId}`),

  getVersionResources: (versionId: number) =>
    apiRequest<VersionResourcesResponse>(`/timetable/versions/${versionId}/resources`),

  getVersionGrid: (
    versionId: number,
    kind: "section" | "teacher" | "room",
    key: string
  ) =>
    apiRequest<OfficerGridResponse>(
      `/timetable/versions/${versionId}/grid?kind=${encodeURIComponent(kind)}&key=${encodeURIComponent(key)}`
    ),

  getFeasibleMoves: (versionId: number, placementRef: string) =>
    apiRequest<FeasibleMovesResponse>(
      `/timetable/versions/${versionId}/sessions/${encodeURIComponent(placementRef)}/feasible-moves`
    ),

  getVersionHistory: (versionId: number) =>
    apiRequest<VersionHistoryResponse>(`/timetable/versions/${versionId}/history`),

  moveSession: (
    versionId: number,
    payload: {
      session_code: string;
      occurrence: number;
      day: number;
      start_block: string;
      room_code: string;
      move_pair?: boolean;
      partner_start_block?: string | null;
      expected_last_modified?: string | null;
    }
  ) =>
    apiRequest<{
      ok: boolean;
      version_id: number;
      moved_pair?: boolean;
      display_message?: string;
      last_modified?: string;
      can_undo?: boolean;
      can_redo?: boolean;
      edit_history?: EditHistoryEntry[];
      violation_kinds: string[];
      violations: ViolationItem[];
    }>(`/timetable/versions/${versionId}/move`, { method: "POST", body: payload }),

  swapSessions: (
    versionId: number,
    payload: {
      first_session_code: string;
      first_occurrence: number;
      second_session_code: string;
      second_occurrence: number;
      expected_last_modified?: string | null;
    }
  ) =>
    apiRequest<{
      ok: boolean;
      version_id: number;
      display_message?: string;
      last_modified?: string;
      can_undo?: boolean;
      can_redo?: boolean;
      edit_history?: EditHistoryEntry[];
      violation_kinds: string[];
      violations: ViolationItem[];
    }>(`/timetable/versions/${versionId}/swap`, { method: "POST", body: payload }),

  undoVersionEdit: (versionId: number, expectedLastModified?: string | null) =>
    apiRequest<{
      ok: boolean;
      version_id: number;
      display_message?: string;
      last_modified?: string;
      can_undo?: boolean;
      can_redo?: boolean;
      edit_history?: EditHistoryEntry[];
    }>(`/timetable/versions/${versionId}/undo`, {
      method: "POST",
      body: { expected_last_modified: expectedLastModified ?? null },
    }),

  redoVersionEdit: (versionId: number, expectedLastModified?: string | null) =>
    apiRequest<{
      ok: boolean;
      version_id: number;
      display_message?: string;
      last_modified?: string;
      can_undo?: boolean;
      can_redo?: boolean;
      edit_history?: EditHistoryEntry[];
    }>(`/timetable/versions/${versionId}/redo`, {
      method: "POST",
      body: { expected_last_modified: expectedLastModified ?? null },
    }),

  publishVersion: (versionId: number) =>
    apiRequest<{ id: number; status: string; version_number: number }>(
      `/timetable/versions/${versionId}/publish`,
      { method: "POST" }
    ),

  unpublishVersion: (versionId: number) =>
    apiRequest<{ id: number; status: string; version_number: number }>(
      `/timetable/versions/${versionId}/unpublish`,
      { method: "POST" }
    ),

  exportClassPdf: (
    versionId: number,
    scope: "full" | "sections" | "teachers" | "rooms" = "full"
  ) =>
    apiRequest<Blob>(`/timetable/versions/${versionId}/export/pdf?scope=${scope}`, {
      responseType: "blob",
    }),

  exportClassExcel: (versionId: number) =>
    apiRequest<Blob>(`/timetable/versions/${versionId}/export/excel`, { responseType: "blob" }),

  downloadExamTemplate: () =>
    apiRequest<Blob>("/timetable/exams/template", { responseType: "blob" }),

  listExamImportBatches: (termId: number) =>
    apiRequest<ExamImportBatchSummary[]>(`/timetable/terms/${termId}/exams/import/batches`),

  previewExamWorkbook: (termId: number, file: File, examKind: ExamKind = "mid") => {
    const fd = new FormData();
    fd.append("file", file);
    return apiRequest<ExamWorkbookPreviewResponse>(
      `/timetable/terms/${termId}/exams/import/preview${buildQuery({ exam_kind: examKind })}`,
      { method: "POST", formData: fd }
    );
  },

  confirmExamWorkbook: (
    termId: number,
    batchId: number,
    allowDelete = false,
    examKind?: ExamKind
  ) =>
    apiRequest<{
      batch_id: number;
      term_id: number;
      exam_kind?: ExamKind;
      status: string;
      counts: Record<string, number>;
      warnings: string[];
    }>(
      `/timetable/terms/${termId}/exams/import/${batchId}/confirm${buildQuery({
        allow_delete: allowDelete ? "true" : undefined,
        exam_kind: examKind,
      })}`,
      { method: "POST" }
    ),

  cancelExamWorkbook: (termId: number, batchId: number) =>
    apiRequest<{ batch_id: number; term_id: number; status: string }>(
      `/timetable/terms/${termId}/exams/import/${batchId}/cancel`,
      { method: "POST" }
    ),

  listTermRooms: (termId: number) =>
    apiRequest<TermRoom[]>(`/timetable/terms/${termId}/rooms`),

  upsertTermRoom: (termId: number, payload: TermRoomUpsertPayload) =>
    apiRequest<TermRoom>(`/timetable/terms/${termId}/rooms`, {
      method: "POST",
      body: payload,
    }),

  deleteTermRoom: (termId: number, roomId: number) =>
    apiRequest<{ deleted: boolean; room_id: number }>(
      `/timetable/terms/${termId}/rooms/${roomId}`,
      { method: "DELETE" }
    ),

  previewExamsFromOfferings: (termId: number, examKind: ExamKind = "mid") =>
    apiRequest<ExamFromOfferingsPreviewResponse>(
      `/timetable/terms/${termId}/exams/from-offerings/preview${buildQuery({ exam_kind: examKind })}`,
      { method: "POST" }
    ),

  confirmExamsFromOfferings: (
    termId: number,
    payload?: ConfirmExamsFromOfferingsPayload,
    allowDelete = false,
    examKind: ExamKind = "mid"
  ) =>
    apiRequest<{
      term_id: number;
      exam_kind?: ExamKind;
      counts: Record<string, number>;
      warnings: string[];
    }>(
      `/timetable/terms/${termId}/exams/from-offerings/confirm${buildQuery({
        allow_delete: allowDelete ? "true" : undefined,
        exam_kind: examKind,
      })}`,
      {
        method: "POST",
        body: payload ?? {},
      }
    ),

  validateBduExamSheet: (
    termId: number,
    file: File,
    saveDraft = false,
    durationMinutes?: number,
    examKind: ExamKind = "mid",
    periodStart?: string,
    periodEnd?: string
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    const params = new URLSearchParams();
    if (saveDraft) params.set("save_as_draft", "true");
    if (durationMinutes != null && Number.isFinite(durationMinutes)) {
      params.set("duration_minutes", String(durationMinutes));
    }
    if (examKind) params.set("exam_kind", examKind);
    if (periodStart && periodStart.trim()) params.set("period_start", periodStart.trim());
    if (periodEnd && periodEnd.trim()) params.set("period_end", periodEnd.trim());
    const qs = params.toString();
    return apiRequest<BduExamSheetValidationResponse>(
      `/timetable/terms/${termId}/exams/validate-sheet${qs ? `?${qs}` : ""}`,
      { method: "POST", formData: fd }
    );
  },

  getExamSetup: (termId: number, examKind: ExamKind = "mid") =>
    apiRequest<ExamSetupResponse>(
      `/timetable/terms/${termId}/exams/setup${buildQuery({ exam_kind: examKind })}`
    ),

  setupExams: (
    termId: number,
    payload: {
      exam_kind?: ExamKind;
      exam_days: string[];
      exam_duration_minutes?: number;
      min_rest_days?: number;
      min_rest_days_hard?: boolean;
      year_usual_slots?: Record<string, string>;
      program_year_usual_slots?: Record<string, string>;
      slots: Array<{
        code: string;
        label: string;
        sort_order: number;
        start_time?: string | null;
        duration_minutes?: number | null;
        is_exception_only?: boolean;
      }>;
      invigilators: Array<{ name: string; available_days: string[] }>;
      exams: Array<{
        code: string;
        course_code: string;
        course_name: string;
        section_codes: string[];
        common_group: string;
        invigilators: string[];
        min_capacity: number;
        allowed_slots?: string[];
        fixed_day?: string | null;
        fixed_slot_code?: string | null;
        rest_day_exception?: boolean;
        rest_day_exception_reason?: string;
      }>;
    },
    examKind?: ExamKind
  ) =>
    apiRequest<{
      term_id: number;
      exam_kind?: ExamKind;
      exams: number;
      slots: number;
      warnings?: string[];
    }>(
      `/timetable/terms/${termId}/exams/setup${buildQuery({
        exam_kind: examKind ?? payload.exam_kind,
      })}`,
      { method: "POST", body: payload }
    ),

  setCommonGroupExamTime: (
    termId: number,
    payload: { common_group: string; slot_code: string; exam_kind?: ExamKind }
  ) =>
    apiRequest<{
      term_id: number;
      exam_kind: ExamKind;
      common_group: string;
      slot_code: string;
      updated_exams: number;
    }>(
      `/timetable/terms/${termId}/exams/common-group-time${buildQuery({
        exam_kind: payload.exam_kind,
      })}`,
      { method: "POST", body: payload }
    ),

  startExamGeneration: (
    termId: number,
    timeLimitSeconds?: number,
    examKind: ExamKind = "mid"
  ) =>
    apiRequest<{ job_id: number; exam_kind?: ExamKind; status: string; seed: number }>(
      `/timetable/terms/${termId}/exams/generate${buildQuery({ exam_kind: examKind })}`,
      {
        method: "POST",
        body: { time_limit_seconds: timeLimitSeconds ?? 60, exam_kind: examKind },
      }
    ),

  exportExamPdf: (versionId: number, layout: ExamPdfLayout = "full") =>
    apiRequest<Blob>(
      `/timetable/versions/${versionId}/export/exam-pdf?layout=${encodeURIComponent(layout)}`,
      { responseType: "blob" }
    ),

  exportExamExcel: (versionId: number, layout: ExamExcelLayout = "master") =>
    apiRequest<Blob>(
      `/timetable/versions/${versionId}/export/exam-excel?layout=${encodeURIComponent(layout)}`,
      { responseType: "blob" }
    ),

  // Public unauthenticated endpoints
  listPublicFaculties: () =>
    apiRequest<PublicFacultySummary[]>("/public/timetable/faculties", { auth: false }),

  listPublicExamFaculties: (examKind?: ExamKind) =>
    apiRequest<Array<PublicFacultySummary & { available_exam_kinds?: ExamKind[] }>>(
      `/public/timetable/exams/faculties${buildQuery({ exam_kind: examKind })}`,
      { auth: false }
    ),

  listPublicDepartments: (facultyCode?: string, termId?: number) =>
    apiRequest<PublicDepartment[]>(
      `/public/timetable/departments${buildQuery({ faculty_code: facultyCode, term_id: termId })}`,
      { auth: false }
    ),

  getPublicSectionTimetable: (
    departmentCode: string,
    sectionCode: string,
    facultyCode?: string,
    termId?: number
  ) =>
    apiRequest<PublicSectionTimetable>(
      `/public/timetable/departments/${encodeURIComponent(departmentCode)}/sections/${encodeURIComponent(sectionCode)}${buildQuery({ faculty_code: facultyCode, term_id: termId })}`,
      { auth: false }
    ),

  listPublicExamDepartments: (facultyCode?: string, termId?: number, examKind?: ExamKind) =>
    apiRequest<PublicDepartment[]>(
      `/public/timetable/exams/departments${buildQuery({
        faculty_code: facultyCode,
        term_id: termId,
        exam_kind: examKind,
      })}`,
      { auth: false }
    ),

  getPublicSectionExams: (
    departmentCode: string,
    sectionCode: string,
    facultyCode?: string,
    termId?: number,
    examKind?: ExamKind
  ) =>
    apiRequest<PublicSectionExams>(
      `/public/timetable/exams/departments/${encodeURIComponent(departmentCode)}/sections/${encodeURIComponent(sectionCode)}${buildQuery({
        faculty_code: facultyCode,
        term_id: termId,
        exam_kind: examKind,
      })}`,
      { auth: false }
    ),
};
