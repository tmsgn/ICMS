import React, { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  ArrowLeftRight,
  Building2,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Globe,
  Move,
  UserCheck,
  Users,
} from "lucide-react";
import {
  api,
  ApiError,
  ClassPlacement,
  ExamPlacement,
  OfficerGridEntry,
  ViolationItem,
} from "../api/client";
import {
  BDU_DAYS,
  BDU_TEACHING_BLOCKS,
  BduOfficerGrid,
  blockCodeForStartMinute,
  entryKey,
} from "../components/BduGrid";
import { EmptyState, useDocumentTitle } from "../components/ui";
import { triggerBlobDownload } from "../utils/download";

type ViewMode = "section" | "teacher" | "room";
type AdjustTab = "move" | "swap";

interface RejectedDetail {
  message?: string;
  violation_kinds?: string[];
  rule_labels?: string[];
  violations?: ViolationItem[];
}

const FALLBACK_RULE_LABELS: Record<string, string> = {
  teacher_clash: "Instructor double-booked",
  room_clash: "Room double-booked",
  group_clash: "Student group clash",
  lunch: "Overlaps lunch break",
  lunch_overlap: "Overlaps lunch break",
  day: "Invalid teaching day",
  block: "Invalid period slot",
  room: "Unknown room",
  room_capacity: "Room capacity too small",
  room_type: "Wrong room type",
  room_feature: "Missing room equipment",
  availability: "Instructor unavailable",
  workload: "Instructor workload exceeded",
  occurrence: "Missing or extra weekly session",
  repeated_day: "Repeated on the same day",
  unknown_session: "Unknown course session",
  band: "Outside allowed teaching band",
  pair: "Linked sessions on same day",
  lab_mix: "Lab mixed with lecture in same half-day",
  invigilator_clash: "Invigilator double-booked",
  invigilator_availability: "Invigilator unavailable",
  section_daily_limit: "Section exceeds daily exam limit",
  common_course_sync: "Common-course exams not synchronized",
};

function getRuleLabel(kind: string, explicit?: string): string {
  if (explicit && explicit.trim()) return explicit;
  const norm = kind.trim().toLowerCase();
  return FALLBACK_RULE_LABELS[norm] ?? norm.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

function formatPlacementFallbackLabel(p: ClassPlacement): string {
  if (p.display_label) return p.display_label;
  const dName = p.day_name ?? BDU_DAYS.find((d) => d.num === p.day)?.name ?? `Day ${p.day}`;
  const blk = BDU_TEACHING_BLOCKS.find((b) => b.startMin === p.start);
  const tLabel = p.time_label ?? (blk ? `${blk.ethiopianLabel} EC` : blockCodeForStartMinute(p.start));
  const title = p.course_name || "Class Session";
  const tags = [p.session_type, p.group].filter(Boolean).join(" ");
  const secs = p.sections && p.sections.length > 0 ? p.sections.join(", ") : "";
  const room = p.room_display || p.room_code;
  const parts = [tags, secs, `${dName}, ${tLabel}`, room].filter(Boolean);
  return `${title} (${parts.join(" · ")})`;
}

function extractRejectInfo(err: unknown): {
  message: string;
  kinds: string[];
  labels: string[];
  violations: ViolationItem[];
} {
  if (err instanceof ApiError && err.detail && typeof err.detail === "object") {
    const d = err.detail as RejectedDetail;
    const kinds = Array.isArray(d.violation_kinds) ? d.violation_kinds : [];
    const labels =
      Array.isArray(d.rule_labels) && d.rule_labels.length === kinds.length
        ? d.rule_labels
        : kinds.map((k) => getRuleLabel(k));
    return {
      message: d.message || err.message,
      kinds,
      labels,
      violations: Array.isArray(d.violations) ? d.violations : [],
    };
  }
  return {
    message: err instanceof Error ? err.message : "Manual adjustment failed.",
    kinds: [],
    labels: [],
    violations: [],
  };
}

function humanizeToken(raw: string): string {
  return raw
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function VersionViewerPage() {
  const { versionId } = useParams();
  const numericId = Number(versionId);
  const queryClient = useQueryClient();

  const [viewMode, setViewMode] = useState<ViewMode>("section");
  const [selectedSectionKey, setSelectedSectionKey] = useState<string>("");
  const [selectedTeacherKey, setSelectedTeacherKey] = useState<string>("");
  const [selectedRoomKey, setSelectedRoomKey] = useState<string>("");

  // Manual adjust state
  const [adjustTab, setAdjustTab] = useState<AdjustTab>("move");
  const [showAllPlacements, setShowAllPlacements] = useState(false);
  const [selectedPlacementKey, setSelectedPlacementKey] = useState<string>("");
  const [moveDay, setMoveDay] = useState<number>(1);
  const [moveStartBlock, setMoveStartBlock] = useState<string>("P1");
  const [moveRoom, setMoveRoom] = useState<string>("");
  const [swapSecondKey, setSwapSecondKey] = useState<string>("");

  const [adjustSuccess, setAdjustSuccess] = useState<string | null>(null);
  const [adjustError, setAdjustError] = useState<{
    message: string;
    kinds: string[];
    labels: string[];
    violations: ViolationItem[];
  } | null>(null);
  const [actionBanner, setActionBanner] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  const versionQuery = useQuery({
    queryKey: ["timetable", "version", numericId],
    queryFn: () => api.getVersion(numericId),
    enabled: Number.isFinite(numericId) && numericId > 0,
  });

  const version = versionQuery.data;
  const isExam = version?.schedule_type === "exam";

  useDocumentTitle(
    version
      ? `${isExam ? "Exam" : "Class"} Timetable v${version.version_number}`
      : "Timetable Viewer"
  );

  const resourcesQuery = useQuery({
    queryKey: ["timetable", "version", numericId, "resources"],
    queryFn: () => api.getVersionResources(numericId),
    enabled: Boolean(version && !isExam),
  });

  const sections = resourcesQuery.data?.sections ?? [];
  const teachers = resourcesQuery.data?.teachers ?? [];
  const rooms = resourcesQuery.data?.rooms ?? [];

  useEffect(() => {
    if (sections.length > 0 && (!selectedSectionKey || !sections.some((s) => s.key === selectedSectionKey))) {
      setSelectedSectionKey(sections[0].key);
    }
  }, [sections, selectedSectionKey]);

  useEffect(() => {
    if (teachers.length > 0 && (!selectedTeacherKey || !teachers.some((t) => t.key === selectedTeacherKey))) {
      setSelectedTeacherKey(teachers[0].key);
    }
  }, [teachers, selectedTeacherKey]);

  useEffect(() => {
    if (rooms.length > 0 && (!selectedRoomKey || !rooms.some((r) => r.key === selectedRoomKey))) {
      setSelectedRoomKey(rooms[0].key);
    }
  }, [rooms, selectedRoomKey]);

  const activeResourceKey =
    viewMode === "section"
      ? selectedSectionKey
      : viewMode === "teacher"
        ? selectedTeacherKey
        : selectedRoomKey;

  const gridQuery = useQuery({
    queryKey: ["timetable", "version", numericId, "grid", viewMode, activeResourceKey],
    queryFn: () => api.getVersionGrid(numericId, viewMode, activeResourceKey),
    enabled: Boolean(version && !isExam && activeResourceKey),
  });

  const classPlacements = useMemo(
    () => (version && !isExam ? (version.placements as ClassPlacement[]) : []),
    [version, isExam]
  );
  const examPlacements = useMemo(
    () => (version && isExam ? (version.placements as ExamPlacement[]) : []),
    [version, isExam]
  );

  useEffect(() => {
    if (classPlacements.length > 0 && !selectedPlacementKey) {
      const first = classPlacements[0];
      setSelectedPlacementKey(entryKey(first));
      setMoveDay(first.day);
      setMoveStartBlock(blockCodeForStartMinute(first.start));
      setMoveRoom(first.room_code);
    }
    if (classPlacements.length > 1 && !swapSecondKey) {
      setSwapSecondKey(entryKey(classPlacements[1]));
    }
  }, [classPlacements, selectedPlacementKey, swapSecondKey]);

  const handleSelectGridEntry = (entry: OfficerGridEntry) => {
    setSelectedPlacementKey(entryKey(entry));
    setMoveDay(entry.day);
    setMoveStartBlock(entry.start_block || blockCodeForStartMinute(entry.start));
    setMoveRoom(entry.room);
    setAdjustError(null);
    setAdjustSuccess(null);
  };

  const handleSelectPlacement = (p: ClassPlacement) => {
    setSelectedPlacementKey(entryKey(p));
    setMoveDay(p.day);
    setMoveStartBlock(blockCodeForStartMinute(p.start));
    setMoveRoom(p.room_code);
    setAdjustError(null);
    setAdjustSuccess(null);
  };

  const selectedPlacement = useMemo(
    () => classPlacements.find((p) => entryKey(p) === selectedPlacementKey) ?? null,
    [classPlacements, selectedPlacementKey]
  );

  const secondPlacement = useMemo(
    () => classPlacements.find((p) => entryKey(p) === swapSecondKey) ?? null,
    [classPlacements, swapSecondKey]
  );

  const adjustOptions = useMemo(() => {
    const gridCells = gridQuery.data?.cells ?? [];
    const byKey = new Map<string, string>();
    for (const c of gridCells) {
      const grp = c.group ? ` ${c.group}` : "";
      const secStr = c.sections && c.sections.length > 0 ? `${c.sections.join(", ")} · ` : "";
      const dayLabel = c.day_name || BDU_DAYS.find((d) => d.num === c.day)?.name || `Day ${c.day}`;
      const startPart = c.start_label ? c.start_label.split("-")[0] : "";
      const endPart = c.end_label ? c.end_label.split("-").slice(-1)[0] : "";
      const timeRange =
        startPart && endPart ? `${startPart}-${endPart} EC` : c.start_label || "";
      byKey.set(
        entryKey(c),
        `${c.course_name} (${c.session_type}${grp} · ${secStr}${dayLabel}, ${timeRange} · ${c.room_display || c.room})`
      );
    }

    const baseList =
      !showAllPlacements && gridCells.length > 0
        ? classPlacements.filter(
            (p) =>
              byKey.has(entryKey(p)) ||
              entryKey(p) === selectedPlacementKey ||
              entryKey(p) === swapSecondKey
          )
        : classPlacements;

    return baseList.map((p) => {
      const k = entryKey(p);
      return { key: k, label: byKey.get(k) ?? formatPlacementFallbackLabel(p) };
    });
  }, [
    gridQuery.data,
    showAllPlacements,
    classPlacements,
    selectedPlacementKey,
    swapSecondKey,
  ]);

  const moveMutation = useMutation({
    mutationFn: () => {
      if (!selectedPlacement) throw new Error("Select a session first.");
      return api.moveSession(numericId, {
        session_code: selectedPlacement.session_code,
        occurrence: selectedPlacement.occurrence,
        day: moveDay,
        start_block: moveStartBlock,
        room_code: moveRoom.trim(),
      });
    },
    onSuccess: (res) => {
      setAdjustError(null);
      const dName = BDU_DAYS.find((d) => d.num === moveDay)?.name ?? `Day ${moveDay}`;
      const blk = BDU_TEACHING_BLOCKS.find((b) => b.code === moveStartBlock);
      const timeStr = blk ? `${blk.ethiopianLabel} EC` : moveStartBlock;
      const courseLabel = selectedPlacement?.course_name || "session";
      setAdjustSuccess(
        res.display_message ||
          `Moved ${courseLabel} to ${dName}, ${timeStr} in ${moveRoom} (0 violations).`
      );
      queryClient.invalidateQueries({ queryKey: ["timetable", "version", numericId] });
    },
    onError: (err) => {
      setAdjustSuccess(null);
      setAdjustError(extractRejectInfo(err));
    },
  });

  const swapMutation = useMutation({
    mutationFn: () => {
      if (!selectedPlacement || !secondPlacement) {
        throw new Error("Select two placements to swap.");
      }
      return api.swapSessions(numericId, {
        first_session_code: selectedPlacement.session_code,
        first_occurrence: selectedPlacement.occurrence,
        second_session_code: secondPlacement.session_code,
        second_occurrence: secondPlacement.occurrence,
      });
    },
    onSuccess: (res) => {
      setAdjustError(null);
      const firstLabel = selectedPlacement?.course_name || "first session";
      const secondLabel = secondPlacement?.course_name || "second session";
      setAdjustSuccess(
        res.display_message || `Swapped ${firstLabel} and ${secondLabel} (0 violations).`
      );
      queryClient.invalidateQueries({ queryKey: ["timetable", "version", numericId] });
    },
    onError: (err) => {
      setAdjustSuccess(null);
      setAdjustError(extractRejectInfo(err));
    },
  });

  const publishMutation = useMutation({
    mutationFn: () => api.publishVersion(numericId),
    onSuccess: () => {
      setActionBanner({
        kind: "success",
        text: "Version published. It is now visible to students on the public timetable page.",
      });
      queryClient.invalidateQueries({ queryKey: ["timetable", "version", numericId] });
      queryClient.invalidateQueries({ queryKey: ["timetable", "versions"] });
    },
    onError: (err) => {
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not publish version.",
      });
    },
  });

  const unpublishMutation = useMutation({
    mutationFn: () => api.unpublishVersion(numericId),
    onSuccess: () => {
      setActionBanner({ kind: "success", text: "Version unpublished and returned to draft." });
      queryClient.invalidateQueries({ queryKey: ["timetable", "version", numericId] });
      queryClient.invalidateQueries({ queryKey: ["timetable", "versions"] });
    },
    onError: (err) => {
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not unpublish version.",
      });
    },
  });

  const handleExport = async (format: "pdf" | "excel") => {
    if (!version) return;
    setActionBanner(null);
    try {
      if (isExam) {
        const blob =
          format === "pdf"
            ? await api.exportExamPdf(version.id)
            : await api.exportExamExcel(version.id);
        triggerBlobDownload(
          blob,
          `exam_timetable_v${version.version_number}.${format === "pdf" ? "pdf" : "xlsx"}`
        );
      } else {
        const blob =
          format === "pdf"
            ? await api.exportClassPdf(version.id)
            : await api.exportClassExcel(version.id);
        triggerBlobDownload(
          blob,
          `class_timetable_v${version.version_number}.${format === "pdf" ? "pdf" : "xlsx"}`
        );
      }
      setActionBanner({
        kind: "success",
        text: `${format === "pdf" ? "PDF" : "Excel"} export downloaded.`,
      });
    } catch (err) {
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : `Failed to export ${format.toUpperCase()}.`,
      });
    }
  };

  if (versionQuery.isLoading) {
    return (
      <div className="card">
        <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading timetable version...</p>
      </div>
    );
  }

  if (versionQuery.isError || !version) {
    return (
      <div className="card">
        <div className="alert alert-error" role="alert">
          <AlertCircle size={16} />
          <div className="alert-body">Could not load version #{versionId}.</div>
        </div>
        <Link to="/staff/timetable/generate" className="btn btn-sm">
          <ArrowLeft size={14} />
          Back to Generate &amp; Versions
        </Link>
      </div>
    );
  }

  const violations = version.violations;
  const hasViolations = violations.length > 0;
  const blockReason = hasViolations
    ? `Blocked: ${violations.length} violation(s) must be resolved first.`
    : undefined;

  const examDays = Array.from(new Set(examPlacements.map((p) => p.day)));
  const examSlots = Array.from(new Set(examPlacements.map((p) => p.slot_code)));
  const roomCodesForMove =
    rooms.length > 0
      ? rooms.map((r) => r.code)
      : Array.from(new Set(classPlacements.map((p) => p.room_code))).sort();

  return (
    <div>
      <div style={{ marginBottom: 8 }}>
        <Link
          to={isExam ? "/staff/timetable/exams" : "/staff/timetable/generate"}
          className="btn btn-ghost btn-sm"
          style={{ paddingLeft: 4 }}
        >
          <ArrowLeft size={14} />
          Back to {isExam ? "Exam Schedule" : "Generate & Versions"}
        </Link>
      </div>

      <div className="page-header">
        <div>
          <h1 className="page-title">
            {isExam ? "Exam" : "Class"} Timetable — Version v{version.version_number}
          </h1>
          <div className="row" style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
            <span
              className={`badge ${
                version.status === "published" ? "badge-success" : "badge-neutral"
              }`}
            >
              {version.status === "published" && <span className="status-dot" />}
              {version.status}
            </span>
            <span>Quality: {version.solver_status}</span>
            <span className="mono">Seed: {version.seed ?? "—"}</span>
            <span className="mono">Penalty: {version.objective_value ?? "—"}</span>
            {version.manually_edited && (
              <span className="badge badge-warning">Manually edited</span>
            )}
          </div>
        </div>

        {/* Publish & Export Actions */}
        <div className="stack" style={{ alignItems: "flex-end", gap: 6 }}>
          <div className="row">
            {version.status === "published" ? (
              <button
                type="button"
                className="btn"
                disabled={unpublishMutation.isPending}
                onClick={() => unpublishMutation.mutate()}
              >
                {unpublishMutation.isPending ? "Unpublishing..." : "Unpublish"}
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled={hasViolations || publishMutation.isPending}
                title={blockReason}
                onClick={() => publishMutation.mutate()}
              >
                <Globe size={14} />
                {publishMutation.isPending ? "Publishing..." : "Publish"}
              </button>
            )}

            <button
              type="button"
              className="btn"
              disabled={hasViolations}
              title={blockReason}
              onClick={() => handleExport("pdf")}
            >
              <Download size={14} />
              Export PDF
            </button>
            <button
              type="button"
              className="btn"
              disabled={hasViolations}
              title={blockReason}
              onClick={() => handleExport("excel")}
            >
              <FileSpreadsheet size={14} />
              Export Excel
            </button>
          </div>
          {hasViolations && (
            <div
              style={{ fontSize: "0.8rem", color: "var(--danger)", fontWeight: 600 }}
              data-testid="disabled-actions-reason"
            >
              Publish and Export are disabled while {violations.length} violation(s) exist.
            </div>
          )}
        </div>
      </div>

      {actionBanner && (
        <div
          className={`alert ${actionBanner.kind === "success" ? "alert-success" : "alert-error"}`}
          role={actionBanner.kind === "error" ? "alert" : "status"}
        >
          {actionBanner.kind === "success" ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
          <div className="alert-body">{actionBanner.text}</div>
        </div>
      )}

      {/* Validation Report */}
      <section className="card" aria-labelledby="violations-heading" data-testid="violation-panel">
        <div className="card-header">
          <h2 id="violations-heading" className="card-title">
            Rule Validation Report
          </h2>
          <span className={`badge ${hasViolations ? "badge-danger" : "badge-success"}`}>
            {violations.length} {violations.length === 1 ? "violation" : "violations"}
          </span>
        </div>

        {!hasViolations ? (
          <div className="alert alert-success" style={{ marginBottom: 0 }}>
            <CheckCircle2 size={16} />
            <div className="alert-body">
              0 violations — this version satisfies all hard timetable rules and is ready to publish
              or export.
            </div>
          </div>
        ) : (
          <div className="stack">
            <div className="alert alert-error" style={{ marginBottom: 0 }}>
              <AlertCircle size={16} />
              <div className="alert-body">
                {violations.length} rule violation(s) detected. Resolve all violations before
                publishing or exporting.
              </div>
            </div>
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {violations.map((v, idx) => (
                <li key={idx} style={{ marginBottom: 8 }}>
                  <span className="badge badge-danger" style={{ marginRight: 6 }}>
                    {getRuleLabel(v.kind, v.rule_label)}
                  </span>
                  <code className="rule-id-muted">({v.kind})</code>{" "}
                  <span>{v.display_message || v.message}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* Class Schedule Viewer + Manual Adjust */}
      {!isExam ? (
        <>
          <section className="card" aria-labelledby="grid-viewer-heading">
            <div className="card-header">
              <div>
                <h2 id="grid-viewer-heading" className="card-title">
                  Timetable Grid (BDU 10-Period Layout)
                </h2>
                <p className="card-desc">
                  Inspect schedules by section, instructor, or room. Click any session cell to load
                  it into Manual Adjust below.
                </p>
              </div>
              <div className="tabs" role="tablist" aria-label="Grid View Mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "section"}
                  className="tab-btn"
                  onClick={() => setViewMode("section")}
                >
                  <Users size={14} />
                  By Section
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "teacher"}
                  className="tab-btn"
                  onClick={() => setViewMode("teacher")}
                >
                  <UserCheck size={14} />
                  By Teacher
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "room"}
                  className="tab-btn"
                  onClick={() => setViewMode("room")}
                >
                  <Building2 size={14} />
                  By Room
                </button>
              </div>
            </div>

            {resourcesQuery.isLoading ? (
              <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading schedule resources...</p>
            ) : (
              <div className="stack">
                {viewMode === "section" &&
                  (sections.length === 0 ? (
                    <EmptyState
                      icon={<Users size={18} />}
                      title="No sections in this term"
                      description="Import a workbook with sections to view section schedules."
                    />
                  ) : (
                    <div className="field" style={{ maxWidth: 360 }}>
                      <label htmlFor="section-picker">Section ({sections.length})</label>
                      <select
                        id="section-picker"
                        className="select"
                        value={selectedSectionKey}
                        onChange={(e) => setSelectedSectionKey(e.target.value)}
                      >
                        {sections.map((s) => (
                          <option key={s.key} value={s.key}>
                            {s.display_name} — {s.department || s.program} (Year {s.year})
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}

                {viewMode === "teacher" &&
                  (teachers.length === 0 ? (
                    <EmptyState
                      icon={<UserCheck size={18} />}
                      title="No instructors in this term"
                      description="Import a workbook with instructors to view teacher schedules."
                    />
                  ) : (
                    <div className="field" style={{ maxWidth: 360 }}>
                      <label htmlFor="teacher-picker">Instructor ({teachers.length})</label>
                      <select
                        id="teacher-picker"
                        className="select"
                        value={selectedTeacherKey}
                        onChange={(e) => setSelectedTeacherKey(e.target.value)}
                      >
                        {teachers.map((t) => (
                          <option key={t.key} value={t.key}>
                            {t.title ? `${t.title} ${t.name}` : t.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}

                {viewMode === "room" &&
                  (rooms.length === 0 ? (
                    <EmptyState
                      icon={<Building2 size={18} />}
                      title="No rooms in this term"
                      description="Import a workbook with rooms to view room occupancy schedules."
                    />
                  ) : (
                    <div className="field" style={{ maxWidth: 360 }}>
                      <label htmlFor="room-picker">Room ({rooms.length})</label>
                      <select
                        id="room-picker"
                        className="select"
                        value={selectedRoomKey}
                        onChange={(e) => setSelectedRoomKey(e.target.value)}
                      >
                        {rooms.map((r) => (
                          <option key={r.key} value={r.key}>
                            {r.code}
                            {r.display_name && r.display_name !== r.code
                              ? ` — ${r.display_name}`
                              : ""}{" "}
                            ({humanizeToken(r.room_type)}, cap {r.capacity})
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}

                {activeResourceKey && gridQuery.isLoading && (
                  <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading grid...</p>
                )}

                {activeResourceKey && gridQuery.isError && (
                  <div className="alert alert-error" role="alert">
                    <AlertCircle size={16} />
                    <div className="alert-body">Could not load the selected timetable grid.</div>
                  </div>
                )}

                {gridQuery.data &&
                  (classPlacements.length === 0 ? (
                    <EmptyState
                      icon={<Building2 size={18} />}
                      title="No sessions placed in this version"
                      description="This version does not contain any placed sessions."
                    />
                  ) : (
                    <BduOfficerGrid
                      grid={gridQuery.data}
                      selectedKey={selectedPlacementKey}
                      onSelectEntry={handleSelectGridEntry}
                    />
                  ))}
              </div>
            )}
          </section>

          {/* Manual Adjust Panel */}
          <section className="card" aria-labelledby="manual-adjust-heading">
            <div className="card-header">
              <div>
                <h2 id="manual-adjust-heading" className="card-title">
                  Manual Review &amp; Adjust
                </h2>
                <p className="card-desc">
                  Every move or swap is re-validated against all hard constraints before saving.
                  Invalid changes are rejected automatically.
                </p>
              </div>
              <div className="tabs" role="tablist" aria-label="Adjustment Mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={adjustTab === "move"}
                  className="tab-btn"
                  onClick={() => {
                    setAdjustTab("move");
                    setAdjustError(null);
                    setAdjustSuccess(null);
                  }}
                >
                  <Move size={14} />
                  Move Session
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={adjustTab === "swap"}
                  className="tab-btn"
                  onClick={() => {
                    setAdjustTab("swap");
                    setAdjustError(null);
                    setAdjustSuccess(null);
                  }}
                >
                  <ArrowLeftRight size={14} />
                  Swap Sessions
                </button>
              </div>
            </div>

            {adjustSuccess && (
              <div className="alert alert-success" role="status">
                <CheckCircle2 size={16} />
                <div className="alert-body">{adjustSuccess}</div>
              </div>
            )}

            {adjustError && (
              <div className="alert alert-error" role="alert" data-testid="adjust-error-banner">
                <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                <div className="alert-body">
                  <strong>{adjustError.message}</strong>
                  {adjustError.kinds.length > 0 && (
                    <div
                      style={{
                        marginTop: 6,
                        display: "flex",
                        flexWrap: "wrap",
                        alignItems: "center",
                        gap: 6,
                      }}
                    >
                      <span>Rule(s) violated:</span>
                      {adjustError.kinds.map((k, idx) => (
                        <React.Fragment key={k}>
                          <span className="badge badge-danger">
                            {adjustError.labels[idx] || getRuleLabel(k)}
                          </span>
                          <code className="rule-id-muted">({k})</code>
                          {idx < adjustError.kinds.length - 1 ? " " : ""}
                        </React.Fragment>
                      ))}
                    </div>
                  )}
                  {adjustError.violations.length > 0 && (
                    <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                      {adjustError.violations.map((v, i) => (
                        <li key={i}>
                          <strong>{getRuleLabel(v.kind, v.rule_label)}</strong>
                          <code className="rule-id-muted">({v.kind})</code>:{" "}
                          {v.display_message || v.message}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}

            {classPlacements.length === 0 ? (
              <p style={{ color: "var(--text-muted)", margin: 0 }}>
                No placements available to adjust in this version.
              </p>
            ) : (
              <div className="stack">
                {classPlacements.length > 25 && (
                  <label className="row" style={{ gap: 6, fontSize: "0.8rem", color: "var(--text-muted)" }}>
                    <input
                      type="checkbox"
                      checked={showAllPlacements}
                      onChange={(e) => setShowAllPlacements(e.target.checked)}
                    />
                    Show all {classPlacements.length} sessions in this term (otherwise showing
                    sessions from the current grid view)
                  </label>
                )}
                {adjustTab === "move" ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      moveMutation.mutate();
                    }}
                    className="form-grid"
                  >
                    <div className="field">
                      <label htmlFor="move-session">Session Placement</label>
                      <select
                        id="move-session"
                        className="select"
                        value={selectedPlacementKey}
                        onChange={(e) => {
                          const found = classPlacements.find((p) => entryKey(p) === e.target.value);
                          if (found) handleSelectPlacement(found);
                        }}
                      >
                        {adjustOptions.map((opt) => (
                          <option key={opt.key} value={opt.key}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="field">
                      <label htmlFor="move-day">Target Day</label>
                      <select
                        id="move-day"
                        className="select"
                        value={moveDay}
                        onChange={(e) => setMoveDay(Number(e.target.value))}
                      >
                        {BDU_DAYS.map((d) => (
                          <option key={d.num} value={d.num}>
                            {d.name}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="field">
                      <label htmlFor="move-period">Target Start Period</label>
                      <select
                        id="move-period"
                        className="select"
                        value={moveStartBlock}
                        onChange={(e) => setMoveStartBlock(e.target.value)}
                      >
                        {BDU_TEACHING_BLOCKS.map((b) => (
                          <option key={b.code} value={b.code}>
                            {b.code} ({b.ethiopianLabel})
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="field">
                      <label htmlFor="move-room">Target Room</label>
                      <input
                        id="move-room"
                        className="input mono"
                        list="available-rooms-list"
                        value={moveRoom}
                        onChange={(e) => setMoveRoom(e.target.value)}
                        required
                      />
                      <datalist id="available-rooms-list">
                        {roomCodesForMove.map((r) => (
                          <option key={r} value={r} />
                        ))}
                      </datalist>
                    </div>

                    <button
                      type="submit"
                      className="btn btn-primary"
                      disabled={!selectedPlacement || moveMutation.isPending}
                    >
                      {moveMutation.isPending ? "Validating Move..." : "Apply Move"}
                    </button>
                  </form>
                ) : (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      swapMutation.mutate();
                    }}
                    className="form-grid"
                  >
                    <div className="field">
                      <label htmlFor="swap-first">First Placement</label>
                      <select
                        id="swap-first"
                        className="select"
                        value={selectedPlacementKey}
                        onChange={(e) => setSelectedPlacementKey(e.target.value)}
                      >
                        {adjustOptions.map((opt) => (
                          <option key={opt.key} value={opt.key}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="field">
                      <label htmlFor="swap-second">Second Placement</label>
                      <select
                        id="swap-second"
                        className="select"
                        value={swapSecondKey}
                        onChange={(e) => setSwapSecondKey(e.target.value)}
                      >
                        {adjustOptions.map((opt) => (
                          <option key={opt.key} value={opt.key}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <button
                      type="submit"
                      className="btn btn-primary"
                      disabled={
                        !selectedPlacement ||
                        !secondPlacement ||
                        selectedPlacementKey === swapSecondKey ||
                        swapMutation.isPending
                      }
                    >
                      {swapMutation.isPending ? "Validating Swap..." : "Swap Placements"}
                    </button>
                  </form>
                )}
              </div>
            )}
          </section>
        </>
      ) : (
        /* Exam Schedule Grid */
        <section className="card" aria-labelledby="exam-grid-heading">
          <div className="card-header">
            <h2 id="exam-grid-heading" className="card-title">
              Exam Schedule Grid ({examPlacements.length} exams placed)
            </h2>
          </div>

          {examPlacements.length === 0 ? (
            <EmptyState
              title="No exam placements"
              description="This exam version does not contain any placed exams."
            />
          ) : (
            <div className="bdu-grid-wrap">
              <table className="bdu-grid" aria-label="Exam Schedule Grid">
                <thead>
                  <tr>
                    <th className="bdu-time-col">Slot</th>
                    {examDays.map((day) => (
                      <th key={day}>{day}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {examSlots.map((slot) => (
                    <tr key={slot}>
                      <td className="bdu-time-col">{slot}</td>
                      {examDays.map((day) => {
                        const cellExams = examPlacements.filter(
                          (p) => p.day === day && p.slot_code === slot
                        );
                        return (
                          <td key={`${day}:${slot}`} className="bdu-cell-session bdu-cell-lec">
                            {cellExams.map((ex) => (
                              <div key={ex.exam_code} className="cell-entry">
                                <span className="cell-course">{ex.exam_code}</span>
                                <span className="cell-room">{ex.room_code}</span>
                              </div>
                            ))}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
