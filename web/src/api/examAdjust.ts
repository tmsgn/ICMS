/**
 * API helpers for manual exam placement adjustments (Move / Swap)
 * and fetching term rooms for the exam move modal.
 */

import { apiRequest } from "./client";

export interface ExamRoomOption {
  id: number;
  code: string;
  building: string;
  capacity: number;
  room_type: string;
  display_name: string;
}

export interface ExamMovePayload {
  exam_code: string;
  target_day: string;
  target_slot_code: string;
  target_room_code: string;
  move_common_group?: boolean;
  allow_rest_day_exception?: boolean;
  allow_time_exception?: boolean;
  exception_reason?: string;
}

export interface ExamSwapPayload {
  exam_code_a: string;
  exam_code_b: string;
  allow_rest_day_exception?: boolean;
  allow_time_exception?: boolean;
  exception_reason?: string;
}

export interface ExamAdjustViolation {
  kind: string;
  rule_label?: string;
  message: string;
  display_message?: string;
}

export interface ExamAdjustResponse {
  ok: boolean;
  version_id: number;
  display_message: string;
  violation_kinds: string[];
  violations: ExamAdjustViolation[];
}

export function listExamRooms(termId: number): Promise<ExamRoomOption[]> {
  return apiRequest<ExamRoomOption[]>(`/timetable/terms/${termId}/rooms`);
}

export function moveExamPlacement(
  versionId: number,
  payload: ExamMovePayload
): Promise<ExamAdjustResponse> {
  return apiRequest<ExamAdjustResponse>(
    `/timetable/versions/${versionId}/exams/move`,
    {
      method: "POST",
      body: payload,
    }
  );
}

export function swapExamPlacements(
  versionId: number,
  payload: ExamSwapPayload
): Promise<ExamAdjustResponse> {
  return apiRequest<ExamAdjustResponse>(
    `/timetable/versions/${versionId}/exams/swap`,
    {
      method: "POST",
      body: payload,
    }
  );
}
