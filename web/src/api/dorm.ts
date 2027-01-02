// Dorm module API helpers: one function per /dorm route (TEAM.md: module helpers live here,
// not in client.ts). The backend returns plain JSON objects, typed by hand below.
import { apiRequest } from "./client";

export type Sex = "M" | "F";
export type CycleStatus = "draft" | "generated" | "approved" | "published" | "closed";
export type BedStatus = "unavailable" | "vacant" | "assigned" | "verified";
export type VerifyResult = "present" | "absent" | "discrepancy";

export interface ImportIssue {
  row: number;
  column: string;
  message: string;
}

export interface ImportPreview {
  batch_id: number;
  filename: string;
  status: string;
  counts: Record<string, number>;
  errors: ImportIssue[];
  duplicates: { row: number; key: string; first_row: number; message: string }[];
  changed_values: { row: number; key: string; changes: Record<string, { old: unknown; new: unknown }> }[];
  resets_allocation?: boolean;
}

export interface ImportResult {
  batch_id: number;
  status: string;
  counts: Record<string, number | boolean>;
}

export interface Bed {
  id: number;
  label: string;
  is_available: boolean;
}

export interface Room {
  id: number;
  code: string;
  floor: string | null;
  capacity: number;
  is_available: boolean;
  beds: Bed[];
}

export interface Block {
  id: number;
  code: string;
  name: string;
  sex: Sex;
  is_active: boolean;
  rooms: Room[];
  beds_total: number;
  beds_usable: number;
  proctor_count: number;
}

export interface Proctor {
  user_id: number;
  username: string;
  full_name: string | null;
  phone: string | null;
  is_active: boolean;
  blocks: { id: number; code: string }[];
  last_verified_at: string | null;
}

export interface CycleSettings {
  batch_order: string[];
  department_order: string[];
  fresh_block_per_batch: boolean;
  allow_batch_overflow: boolean;
}

export interface Cycle {
  id: number;
  name: string;
  academic_year: string;
  semester: string;
  status: CycleStatus;
  settings: CycleSettings;
  student_count: number;
  regular_count: number;
  excluded_count: number;
  placed_count: number;
  last_run_at: string | null;
  settings_changed_since_run: boolean;
  approved_at: string | null;
  published_at: string | null;
}

export interface CycleStudent {
  cycle_student_id: number;
  student_id: string;
  full_name: string | null;
  sex: Sex;
  batch: string;
  department: string;
  status: "regular" | "excluded";
}

export interface Occupant {
  cycle_student_id: number;
  student_id: string;
  full_name: string | null;
  sex: Sex;
  department: string;
  batch: string;
}

export interface Verification {
  result: VerifyResult;
  note: string | null;
  verified_at: string | null;
}

export interface ReviewBed {
  id: number;
  label: string;
  status: BedStatus;
  basis: string | null;
  student: Occupant | null;
  verification: Verification | null;
}

export interface ReviewRoom {
  id: number;
  code: string;
  floor: string | null;
  capacity: number;
  is_available: boolean;
  usable_beds: number;
  assigned: number;
  departments: string[];
  batches: string[];
  basis_set: string[];
  beds: ReviewBed[];
}

export interface ReviewBlock {
  id: number;
  code: string;
  name: string;
  sex: Sex;
  is_active: boolean;
  rooms: ReviewRoom[];
}

export interface Finding {
  code: string;
  message: string;
  room_id?: number | null;
  bed_id?: number | null;
  cycle_student_id?: number | null;
  block_id?: number | null;
  count?: number;
}

export interface AllocationView {
  cycle: Cycle;
  summary: { students: number; placed: number; unplaced: number; violations: number; warnings: number };
  violations: Finding[];
  warnings: Finding[];
  blocks: ReviewBlock[];
}

export interface UnplacedStudent {
  cycle_student_id: number;
  student_id: string;
  full_name: string | null;
  sex: Sex;
  batch: string;
  department: string;
  reason: string;
}

export interface ProgressRow {
  block_id: number;
  code: string;
  sex: Sex;
  assigned: number;
  verified: number;
  absent: number;
  discrepancy: number;
  unchecked: number;
}

export interface ProctorBlockSummary {
  id: number;
  code: string;
  name: string;
  sex: Sex;
  rooms_count: number;
  beds_assigned: number;
  verified: number;
  absent: number;
  discrepancy: number;
  unchecked: number;
}

export interface ProctorBed {
  id: number;
  label: string;
  status: BedStatus;
  student: Occupant | null;
  latest: Verification | null;
}

export interface ProctorBlockDetail {
  cycle: Cycle | null;
  block: { id: number; code: string; name: string; sex: Sex };
  rooms: { id: number; code: string; floor: string | null; beds: ProctorBed[] }[];
}

function upload(file: File): FormData {
  const fd = new FormData();
  fd.append("file", file);
  return fd;
}

const post = <T>(path: string, body?: unknown) => apiRequest<T>(path, { method: "POST", body });
const blob = (path: string) => apiRequest<Blob>(path, { responseType: "blob" });

// ------------------------------------------------------------------ inventory

export const listBlocks = () => apiRequest<Block[]>("/dorm/blocks");
export const downloadInventoryTemplate = () => blob("/dorm/inventory/template");
export const previewInventory = (file: File) =>
  apiRequest<ImportPreview>("/dorm/inventory/import/preview", { method: "POST", formData: upload(file) });
export const confirmInventory = (batchId: number, allowDelete = false) =>
  post<ImportResult>(`/dorm/inventory/import/${batchId}/confirm?allow_delete=${allowDelete}`);
export const cancelInventory = (batchId: number) => post<unknown>(`/dorm/inventory/import/${batchId}/cancel`);
export const setRoomAvailable = (roomId: number, isAvailable: boolean) =>
  apiRequest<unknown>(`/dorm/rooms/${roomId}`, { method: "PATCH", body: { is_available: isAvailable } });
export const setBedAvailable = (bedId: number, isAvailable: boolean) =>
  apiRequest<unknown>(`/dorm/beds/${bedId}`, { method: "PATCH", body: { is_available: isAvailable } });

// ------------------------------------------------------------------ proctors

export interface ProctorInput {
  username: string;
  full_name: string;
  phone?: string | null;
  block_ids: number[];
}

export const listProctors = () => apiRequest<Proctor[]>("/dorm/proctors");
export const createProctor = (body: ProctorInput) =>
  post<{ proctor: Proctor; temporary_password: string }>("/dorm/proctors", body);
export const updateProctor = (
  userId: number,
  body: Partial<{ full_name: string; phone: string | null; block_ids: number[] }>
) => apiRequest<Proctor>(`/dorm/proctors/${userId}`, { method: "PATCH", body });
export const resetProctorPassword = (userId: number) =>
  post<{ temporary_password: string }>(`/dorm/proctors/${userId}/reset-password`);
export const deactivateProctor = (userId: number) => post<Proctor>(`/dorm/proctors/${userId}/deactivate`);
export const reactivateProctor = (userId: number) => post<Proctor>(`/dorm/proctors/${userId}/reactivate`);

// ------------------------------------------------------------------ cycles and students

export const listCycles = () => apiRequest<Cycle[]>("/dorm/cycles");
export const getCycle = (cycleId: number) => apiRequest<Cycle>(`/dorm/cycles/${cycleId}`);
export const createCycle = (body: { name: string; academic_year: string; semester: string }) =>
  post<Cycle>("/dorm/cycles", body);
export const updateCycleSettings = (cycleId: number, body: Partial<CycleSettings>) =>
  apiRequest<Cycle>(`/dorm/cycles/${cycleId}/settings`, { method: "PATCH", body });
export const listCycleStudents = (cycleId: number) => apiRequest<CycleStudent[]>(`/dorm/cycles/${cycleId}/students`);
export const downloadStudentsTemplate = () => blob("/dorm/students/template");
export const previewStudents = (cycleId: number, file: File) =>
  apiRequest<ImportPreview>(`/dorm/cycles/${cycleId}/students/import/preview`, {
    method: "POST",
    formData: upload(file),
  });
export const confirmStudents = (cycleId: number, batchId: number) =>
  post<ImportResult>(`/dorm/cycles/${cycleId}/students/import/${batchId}/confirm`);
export const cancelStudents = (cycleId: number, batchId: number) =>
  post<unknown>(`/dorm/cycles/${cycleId}/students/import/${batchId}/cancel`);

// ------------------------------------------------------------------ allocation

export const generateAllocation = (cycleId: number) => post<Cycle>(`/dorm/cycles/${cycleId}/generate`);
export const getAllocation = (cycleId: number) => apiRequest<AllocationView>(`/dorm/cycles/${cycleId}/allocation`);
export const listUnplaced = (cycleId: number) => apiRequest<UnplacedStudent[]>(`/dorm/cycles/${cycleId}/unplaced`);
export const moveStudent = (cycleId: number, cycleStudentId: number, bedId: number) =>
  post<AllocationView>(`/dorm/cycles/${cycleId}/move`, { cycle_student_id: cycleStudentId, bed_id: bedId });
export const swapStudents = (cycleId: number, firstId: number, secondId: number) =>
  post<AllocationView>(`/dorm/cycles/${cycleId}/swap`, { first_id: firstId, second_id: secondId });
export const unassignStudent = (cycleId: number, cycleStudentId: number) =>
  post<AllocationView>(`/dorm/cycles/${cycleId}/unassign`, { cycle_student_id: cycleStudentId });
export const assignStudent = (cycleId: number, cycleStudentId: number, bedId: number) =>
  post<AllocationView>(`/dorm/cycles/${cycleId}/assign`, { cycle_student_id: cycleStudentId, bed_id: bedId });

// ------------------------------------------------------------------ lifecycle, progress, exports

export const approveCycle = (cycleId: number) => post<Cycle>(`/dorm/cycles/${cycleId}/approve`);
export const reopenCycle = (cycleId: number) => post<Cycle>(`/dorm/cycles/${cycleId}/reopen`);
export const publishCycle = (cycleId: number, closePrevious = false) =>
  post<Cycle>(`/dorm/cycles/${cycleId}/publish?close_previous=${closePrevious}`);
export const closeCycle = (cycleId: number) => post<Cycle>(`/dorm/cycles/${cycleId}/close`);
export const getVerificationProgress = (cycleId: number) =>
  apiRequest<ProgressRow[]>(`/dorm/cycles/${cycleId}/verification-progress`);
export const downloadPortalExport = (cycleId: number) => blob(`/dorm/cycles/${cycleId}/export/portal`);
export const downloadUnplacedExport = (cycleId: number) => blob(`/dorm/cycles/${cycleId}/export/unplaced`);
export const downloadNoticeBoard = (cycleId: number) => blob(`/dorm/cycles/${cycleId}/export/notice-board`);

// ------------------------------------------------------------------ proctor (own blocks only)

export const listMyBlocks = () =>
  apiRequest<{ cycle: Cycle | null; blocks: ProctorBlockSummary[] }>("/dorm/proctor/blocks");
export const getMyBlock = (blockId: number) => apiRequest<ProctorBlockDetail>(`/dorm/proctor/blocks/${blockId}`);
export const verifyBed = (bedId: number, result: VerifyResult, note?: string | null) =>
  post<ProctorBed>(`/dorm/proctor/beds/${bedId}/verify`, { result, note: note || null });
export const downloadMyNoticeBoard = () => blob("/dorm/proctor/notice-board");
