import React, { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertCircle, ArrowLeftRight, Move, Search, X } from "lucide-react";
import { ApiError, type ExamPlacement, type ExamSlotSummary } from "../api/client";
import {
  listExamRooms,
  moveExamPlacement,
  swapExamPlacements,
  type ExamAdjustResponse,
  type ExamAdjustViolation,
} from "../api/examAdjust";
import {
  buildRoomDisplayMap,
  formatRoomOptionLabel,
} from "../utils/roomDisplay";

type ModalMode = "move" | "swap";

export interface ExamMoveModalProps {
  versionId: number;
  termId: number;
  exam: ExamPlacement;
  allPlacements: ExamPlacement[];
  examDays: string[];
  examSlots: ExamSlotSummary[];
  onClose: () => void;
  onSuccess: (displayMessage: string) => void;
}

const FALLBACK_EXAM_RULE_LABELS: Record<string, string> = {
  room_clash: "Room double-booked",
  room_time_overlap: "Room time overlap",
  external_room_clash: "Room booked by another faculty",
  external_teacher_clash: "Instructor booked by another faculty",
  external_invigilator_clash: "Invigilator booked by another faculty",
  room: "Unknown room",
  room_capacity: "Room capacity too small",
  invigilator_clash: "Invigilator double-booked",
  invigilator_availability: "Invigilator unavailable",
  section_clash: "Section double-booked",
  section_daily_limit: "Section exceeds daily exam limit",
  common_course_sync: "Common-course exams not synchronized",
  fixed_slot: "Exam moved from pinned date/shift",
  allowed_slot: "Outside allowed shift",
  min_rest_days: "Insufficient rest days between exams",
};

function getRuleLabel(kind: string, explicit?: string): string {
  if (explicit && explicit.trim()) return explicit;
  const norm = kind.trim().toLowerCase();
  return (
    FALLBACK_EXAM_RULE_LABELS[norm] ??
    norm.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase())
  );
}

function formatExamTitle(ex: ExamPlacement): string {
  if (ex.course_code && ex.course_name) {
    return `${ex.course_code} — ${ex.course_name}`;
  }
  return ex.course_name || ex.course_code || ex.exam_code;
}

function extractApiError(err: unknown): {
  message: string;
  violations: ExamAdjustViolation[];
} {
  if (err instanceof ApiError) {
    if (err.detail && typeof err.detail === "object") {
      const d = err.detail as {
        message?: string;
        display_message?: string;
        violations?: ExamAdjustViolation[];
      };
      return {
        message: d.display_message || d.message || err.message,
        violations: Array.isArray(d.violations) ? d.violations : [],
      };
    }
    return { message: err.message, violations: [] };
  }
  return {
    message: err instanceof Error ? err.message : "Could not adjust exam placement.",
    violations: [],
  };
}

export function ExamMoveModal({
  versionId,
  termId,
  exam,
  allPlacements,
  examDays,
  examSlots,
  onClose,
  onSuccess,
}: ExamMoveModalProps) {
  const hasCommonGroup = Boolean(exam.common_group && exam.common_group.trim());

  const [mode, setMode] = useState<ModalMode>("move");
  const [targetDay, setTargetDay] = useState<string>(exam.day || examDays[0] || "");
  const [targetSlot, setTargetSlot] = useState<string>(exam.slot_code || examSlots[0]?.code || "");
  const [targetRoom, setTargetRoom] = useState<string>(exam.room_code || "");
  const [moveCommonGroup, setMoveCommonGroup] = useState<boolean>(hasCommonGroup);
  const [allowRestDayException, setAllowRestDayException] = useState<boolean>(false);
  const [allowTimeException, setAllowTimeException] = useState<boolean>(false);
  const [exceptionReason, setExceptionReason] = useState<string>("");

  const [swapSearch, setSwapSearch] = useState<string>("");
  const [swapTargetCode, setSwapTargetCode] = useState<string>("");

  const [errorState, setErrorState] = useState<{
    message: string;
    violations: ExamAdjustViolation[];
  } | null>(null);

  const roomsQuery = useQuery({
    queryKey: ["timetable", "term", termId, "rooms"],
    queryFn: () => listExamRooms(termId),
    enabled: Number.isFinite(termId) && termId > 0,
    retry: false,
    staleTime: 30_000,
  });

  const roomDisplayMap = useMemo(
    () => buildRoomDisplayMap(roomsQuery.data ?? []),
    [roomsQuery.data]
  );

  const roomOptions = useMemo(() => {
    const fetched = roomsQuery.data;
    const byCode = new Map<string, { code: string; label: string }>();

    if (fetched && fetched.length > 0) {
      for (const r of fetched) {
        const displayLabel = roomDisplayMap.get(r.code) ?? r.display_name ?? r.code;
        const baseLabel = formatRoomOptionLabel(r.code, displayLabel);
        const capPart = r.capacity ? ` (cap ${r.capacity})` : "";
        byCode.set(r.code, {
          code: r.code,
          label: `${baseLabel}${capPart}`,
        });
      }
    } else {
      for (const p of allPlacements) {
        if (p.room_code && !byCode.has(p.room_code)) {
          byCode.set(p.room_code, { code: p.room_code, label: p.room_code });
        }
      }
    }

    if (exam.room_code && !byCode.has(exam.room_code)) {
      byCode.set(exam.room_code, { code: exam.room_code, label: exam.room_code });
    }

    return Array.from(byCode.values()).sort((a, b) => a.code.localeCompare(b.code));
  }, [roomsQuery.data, roomDisplayMap, allPlacements, exam.room_code]);

  const commonGroupPartners = useMemo(() => {
    if (!hasCommonGroup) return [];
    return allPlacements.filter(
      (p) =>
        p.exam_code !== exam.exam_code &&
        p.common_group &&
        p.common_group.trim() === exam.common_group?.trim()
    );
  }, [allPlacements, exam.exam_code, exam.common_group, hasCommonGroup]);

  const slotLabelByCode = useMemo(() => {
    const map = new Map<string, string>();
    for (const s of examSlots) {
      map.set(s.code, s.label || s.code);
    }
    return map;
  }, [examSlots]);

  const dayOptions = useMemo(() => {
    const set = new Set<string>(examDays);
    if (exam.day) set.add(exam.day);
    return Array.from(set);
  }, [examDays, exam.day]);

  const swapCandidates = useMemo(() => {
    const others = allPlacements.filter((p) => p.exam_code !== exam.exam_code);
    const q = swapSearch.trim().toLowerCase();
    if (!q) return others;
    return others.filter((p) => {
      const haystack = [
        p.exam_code,
        p.course_code,
        p.course_name,
        p.section_codes?.join(" "),
        p.day,
        p.slot_code,
        p.slot_label || slotLabelByCode.get(p.slot_code),
        p.room_code,
        roomDisplayMap.get(p.room_code),
        p.common_group,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [allPlacements, exam.exam_code, swapSearch, slotLabelByCode, roomDisplayMap]);

  const handleAdjustResponse = (res: ExamAdjustResponse) => {
    if (res.ok) {
      setErrorState(null);
      onSuccess(res.display_message || "Exam placement updated (0 violations).");
      onClose();
    } else {
      setErrorState({
        message:
          res.display_message ||
          "Adjustment rejected because it violates one or more exam rules.",
        violations: Array.isArray(res.violations) ? res.violations : [],
      });
    }
  };

  const moveMutation = useMutation({
    mutationFn: () =>
      moveExamPlacement(versionId, {
        exam_code: exam.exam_code,
        target_day: targetDay,
        target_slot_code: targetSlot,
        target_room_code: targetRoom,
        ...(hasCommonGroup ? { move_common_group: moveCommonGroup } : {}),
        ...(allowRestDayException ? { allow_rest_day_exception: true } : {}),
        ...(allowTimeException ? { allow_time_exception: true } : {}),
        ...(exceptionReason.trim() ? { exception_reason: exceptionReason.trim() } : {}),
      }),
    onSuccess: handleAdjustResponse,
    onError: (err) => setErrorState(extractApiError(err)),
  });

  const swapMutation = useMutation({
    mutationFn: () =>
      swapExamPlacements(versionId, {
        exam_code_a: exam.exam_code,
        exam_code_b: swapTargetCode,
        ...(allowRestDayException ? { allow_rest_day_exception: true } : {}),
        ...(allowTimeException ? { allow_time_exception: true } : {}),
        ...(exceptionReason.trim() ? { exception_reason: exceptionReason.trim() } : {}),
      }),
    onSuccess: handleAdjustResponse,
    onError: (err) => setErrorState(extractApiError(err)),
  });

  const busy = moveMutation.isPending || swapMutation.isPending;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, onClose]);

  const currentSlotLabel =
    exam.slot_label || slotLabelByCode.get(exam.slot_code) || exam.slot_code;

  const canSubmit =
    mode === "move"
      ? Boolean(targetDay && targetSlot && targetRoom)
      : Boolean(swapTargetCode);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit || busy) return;
    setErrorState(null);
    if (mode === "move") {
      moveMutation.mutate();
    } else {
      swapMutation.mutate();
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div
        className="modal-panel"
        style={{ maxWidth: 580 }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="exam-move-modal-title"
        data-testid="exam-move-modal"
      >
        <div className="modal-header">
          <div style={{ minWidth: 0 }}>
            <h2
              id="exam-move-modal-title"
              className="card-title"
              style={{ marginBottom: 4 }}
            >
              Move / Swap: {formatExamTitle(exam)}
            </h2>
            <div
              style={{
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                gap: 6,
                fontSize: "0.875rem",
                color: "var(--text-secondary)",
                lineHeight: 1.45,
              }}
            >
              {exam.section_codes && exam.section_codes.length > 0 && (
                <span>{exam.section_codes.join(", ")} ·</span>
              )}
              <span>
                Currently <span className="mono">{exam.day}</span>, {currentSlotLabel} ·{" "}
                <strong
                  className="mono"
                  style={{ color: "var(--text)" }}
                  data-testid="exam-current-room"
                >
                  {roomDisplayMap.get(exam.room_code) ?? exam.room_code}
                </strong>
              </span>
              {hasCommonGroup && (
                <span className="badge badge-neutral" data-testid="exam-common-group-badge">
                  Common group: {exam.common_group}
                </span>
              )}
            </div>
          </div>
          <button
            type="button"
            className="btn-icon"
            onClick={onClose}
            disabled={busy}
            aria-label="Close move or swap dialog"
          >
            <X size={16} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", minHeight: 0, flex: 1 }}>
          <div className="modal-body" style={{ gap: 14 }}>
            <div
              className="tabs"
              role="tablist"
              aria-label="Exam adjustment mode"
              style={{ alignSelf: "flex-start" }}
            >
              <button
                type="button"
                role="tab"
                id="exam-adjust-tab-move"
                aria-selected={mode === "move"}
                aria-controls="exam-adjust-panel-move"
                className="tab-btn"
                disabled={busy}
                onClick={() => {
                  setMode("move");
                  setErrorState(null);
                }}
              >
                <Move size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Move Exam</span>
              </button>
              <button
                type="button"
                role="tab"
                id="exam-adjust-tab-swap"
                aria-selected={mode === "swap"}
                aria-controls="exam-adjust-panel-swap"
                className="tab-btn"
                disabled={busy}
                onClick={() => {
                  setMode("swap");
                  setErrorState(null);
                }}
              >
                <ArrowLeftRight size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Swap With Another Exam</span>
              </button>
            </div>

            {errorState && (
              <div
                className="alert alert-error"
                role="alert"
                data-testid="exam-adjust-error"
                style={{ marginBottom: 0 }}
              >
                <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">
                  <strong>{errorState.message}</strong>
                  {errorState.violations.length > 0 && (
                    <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                      {errorState.violations.map((v, idx) => (
                        <li key={`${v.kind}-${idx}`} style={{ marginBottom: 4 }}>
                          <span
                            className="badge badge-danger"
                            style={{ marginRight: 6 }}
                            title={v.kind}
                          >
                            {getRuleLabel(v.kind, v.rule_label)}
                          </span>
                          <span>{v.display_message || v.message}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}

            {errorState &&
              errorState.violations.some((v) =>
                ["min_rest_days", "year_usual_time", "exception_slot_unapproved"].includes(v.kind)
              ) && (
                <div className="inset-band stack" style={{ gap: 8 }} data-testid="exam-move-exception-box">
                  <strong style={{ fontSize: "0.875rem" }}>
                    Officer Exception Override (shown clearly before publishing)
                  </strong>
                  {errorState.violations.some((v) => v.kind === "min_rest_days") && (
                    <label className="check-chip">
                      <input
                        type="checkbox"
                        checked={allowRestDayException}
                        disabled={busy}
                        onChange={(e) => setAllowRestDayException(e.target.checked)}
                      />
                      <span>Approve rest-day exception for this exam</span>
                    </label>
                  )}
                  {errorState.violations.some((v) =>
                    ["year_usual_time", "exception_slot_unapproved"].includes(v.kind)
                  ) && (
                    <label className="check-chip">
                      <input
                        type="checkbox"
                        checked={allowTimeException}
                        disabled={busy}
                        onChange={(e) => setAllowTimeException(e.target.checked)}
                      />
                      <span>Approve unusual exam time / 4:00 exception</span>
                    </label>
                  )}
                  {(allowRestDayException || allowTimeException) && (
                    <div className="field">
                      <label htmlFor="exam-move-exc-reason">Reason (optional)</label>
                      <input
                        id="exam-move-exc-reason"
                        className="input"
                        value={exceptionReason}
                        disabled={busy}
                        onChange={(e) => setExceptionReason(e.target.value)}
                        placeholder="e.g. Approved by department head"
                      />
                    </div>
                  )}
                </div>
              )}

            {mode === "move" ? (
              <div
                id="exam-adjust-panel-move"
                role="tabpanel"
                aria-labelledby="exam-adjust-tab-move"
                className="stack"
                style={{ gap: 12 }}
              >
                <div className="form-grid" style={{ gap: 12 }}>
                  <div className="field">
                    <label htmlFor="exam-move-day">Day</label>
                    <select
                      id="exam-move-day"
                      className="select"
                      value={targetDay}
                      disabled={busy}
                      onChange={(e) => setTargetDay(e.target.value)}
                      required
                    >
                      {dayOptions.map((day) => (
                        <option key={day} value={day}>
                          {day}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="field">
                    <label htmlFor="exam-move-slot">Shift / Slot</label>
                    <select
                      id="exam-move-slot"
                      className="select"
                      value={targetSlot}
                      disabled={busy}
                      onChange={(e) => setTargetSlot(e.target.value)}
                      required
                    >
                      {examSlots.map((slot) => (
                        <option key={slot.code} value={slot.code}>
                          {slot.label || slot.code}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="field" style={{ gridColumn: "1 / -1" }}>
                    <label htmlFor="exam-move-room">Room</label>
                    <select
                      id="exam-move-room"
                      className="select"
                      value={targetRoom}
                      disabled={busy}
                      onChange={(e) => setTargetRoom(e.target.value)}
                      required
                    >
                      {roomOptions.map((r) => (
                        <option key={r.code} value={r.code}>
                          {r.label}
                        </option>
                      ))}
                    </select>
                    {roomsQuery.isError && (
                      <span className="field-hint">
                        Showing rooms currently used in this schedule version.
                      </span>
                    )}
                  </div>
                </div>

                {hasCommonGroup && (
                  <label
                    className="inset-band"
                    style={{
                      display: "flex",
                      alignItems: "flex-start",
                      gap: 10,
                      cursor: busy ? "not-allowed" : "pointer",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={moveCommonGroup}
                      disabled={busy}
                      onChange={(e) => setMoveCommonGroup(e.target.checked)}
                      style={{ marginTop: 3, accentColor: "var(--brand)", flexShrink: 0 }}
                    />
                    <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                      <span
                        style={{
                          fontSize: "0.9375rem",
                          fontWeight: 600,
                          color: "var(--text)",
                        }}
                      >
                        Move entire common group together
                      </span>
                      <span style={{ fontSize: "0.8125rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
                        {commonGroupPartners.length > 0
                          ? `Moves ${exam.common_group} along with ${commonGroupPartners.length} partner exam${commonGroupPartners.length === 1 ? "" : "s"} to the same day and shift (each keeps its own room).`
                          : `Keeps common group ${exam.common_group} synchronized to the selected day and shift.`}
                      </span>
                    </span>
                  </label>
                )}
              </div>
            ) : (
              <div
                id="exam-adjust-panel-swap"
                role="tabpanel"
                aria-labelledby="exam-adjust-tab-swap"
                className="stack"
                style={{ gap: 10 }}
              >
                <div className="field">
                  <label htmlFor="exam-swap-search">Search partner exam</label>
                  <div style={{ position: "relative" }}>
                    <Search
                      size={14}
                      strokeWidth={1.5}
                      aria-hidden="true"
                      style={{
                        position: "absolute",
                        left: 10,
                        top: "50%",
                        transform: "translateY(-50%)",
                        color: "var(--text-muted)",
                        pointerEvents: "none",
                      }}
                    />
                    <input
                      id="exam-swap-search"
                      type="search"
                      className="input"
                      placeholder="Filter by course, section, day, shift, or room…"
                      value={swapSearch}
                      disabled={busy}
                      onChange={(e) => setSwapSearch(e.target.value)}
                      style={{ paddingLeft: 32 }}
                    />
                  </div>
                </div>

                {swapCandidates.length === 0 ? (
                  <p
                    className="inset-band"
                    style={{
                      margin: 0,
                      textAlign: "center",
                      color: "var(--text-muted)",
                      fontSize: "0.875rem",
                    }}
                  >
                    No other exams match &ldquo;{swapSearch}&rdquo;.
                  </p>
                ) : (
                  <fieldset
                    style={{
                      border: "none",
                      margin: 0,
                      padding: 0,
                      maxHeight: 280,
                      overflowY: "auto",
                      display: "flex",
                      flexDirection: "column",
                      gap: 8,
                    }}
                  >
                    <legend className="sr-only">Choose an exam to swap with</legend>
                    {swapCandidates.map((cand) => {
                      const selected = swapTargetCode === cand.exam_code;
                      const candSlotLabel =
                        cand.slot_label ||
                        slotLabelByCode.get(cand.slot_code) ||
                        cand.slot_code;
                      return (
                        <label
                          key={cand.exam_code}
                          style={{
                            display: "flex",
                            alignItems: "flex-start",
                            gap: 10,
                            padding: "11px 14px",
                            borderRadius: "var(--radius-md)",
                            border: `1px solid ${
                              selected ? "var(--brand-border)" : "var(--border)"
                            }`,
                            background: selected ? "var(--brand-soft)" : "var(--bg-canvas)",
                            cursor: busy ? "not-allowed" : "pointer",
                          }}
                        >
                          <input
                            type="radio"
                            name="exam-swap-target"
                            value={cand.exam_code}
                            checked={selected}
                            disabled={busy}
                            onChange={() => setSwapTargetCode(cand.exam_code)}
                            style={{
                              marginTop: 3,
                              accentColor: "var(--brand)",
                              flexShrink: 0,
                            }}
                          />
                          <span
                            style={{
                              display: "flex",
                              flexDirection: "column",
                              gap: 3,
                              minWidth: 0,
                              flex: 1,
                            }}
                          >
                            <span
                              style={{
                                fontSize: "0.9375rem",
                                fontWeight: 600,
                                color: "var(--text)",
                              }}
                            >
                              {formatExamTitle(cand)}
                            </span>
                            <span
                              style={{
                                fontSize: "0.8125rem",
                                color: "var(--text-secondary)",
                              }}
                            >
                              {[
                                cand.section_codes && cand.section_codes.length > 0
                                  ? cand.section_codes.join(", ")
                                  : null,
                                `${cand.day}, ${candSlotLabel}`,
                                roomDisplayMap.get(cand.room_code) ?? cand.room_code,
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </span>
                            {cand.common_group && (
                              <span
                                style={{ marginTop: 2, alignSelf: "flex-start" }}
                                className="badge badge-neutral"
                              >
                                Common group: {cand.common_group}
                              </span>
                            )}
                          </span>
                        </label>
                      );
                    })}
                  </fieldset>
                )}
              </div>
            )}
          </div>

          <div className="modal-footer">
            <button
              type="button"
              className="btn btn-sm"
              onClick={onClose}
              disabled={busy}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-sm btn-primary"
              disabled={!canSubmit || busy}
            >
              {mode === "move" ? (
                <Move size={14} strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <ArrowLeftRight size={14} strokeWidth={1.5} aria-hidden="true" />
              )}
              <span>
                {busy
                  ? "Validating…"
                  : mode === "move"
                    ? "Apply Move"
                    : "Swap Exams"}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
