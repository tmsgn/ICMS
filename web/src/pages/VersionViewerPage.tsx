import React, { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  ApiError,
  ClassPlacement,
  ExamPlacement,
  ViolationItem,
} from "../api/client";
import {
  BDU_DAYS,
  BDU_TEACHING_BLOCKS,
  BduPlacementGrid,
  blockCodeForStartMinute,
  placementKey,
} from "../components/BduGrid";
import { triggerBlobDownload } from "../utils/download";

type ViewMode = "room" | "section" | "teacher";
type AdjustTab = "move" | "swap";

interface RejectedDetail {
  message?: string;
  violation_kinds?: string[];
  violations?: ViolationItem[];
}

function extractRejectInfo(err: unknown): {
  message: string;
  kinds: string[];
  violations: ViolationItem[];
} {
  if (err instanceof ApiError && err.detail && typeof err.detail === "object") {
    const d = err.detail as RejectedDetail;
    return {
      message: d.message || err.message,
      kinds: Array.isArray(d.violation_kinds) ? d.violation_kinds : [],
      violations: Array.isArray(d.violations) ? d.violations : [],
    };
  }
  return {
    message: err instanceof Error ? err.message : "Manual adjustment failed.",
    kinds: [],
    violations: [],
  };
}

function matchesSection(sessionCode: string, sectionCode: string): boolean {
  const sNorm = sessionCode.toLowerCase().replace(/[^a-z0-9]/g, "");
  const secNorm = sectionCode.toLowerCase().replace(/[^a-z0-9]/g, "");
  return Boolean(secNorm) && sNorm.includes(secNorm);
}

export function VersionViewerPage() {
  const { versionId } = useParams();
  const numericId = Number(versionId);
  const queryClient = useQueryClient();

  const [viewMode, setViewMode] = useState<ViewMode>("room");
  const [selectedRoom, setSelectedRoom] = useState<string>("");
  const [selectedSection, setSelectedSection] = useState<string>("");
  const [searchFilter, setSearchFilter] = useState("");

  // Manual adjust state
  const [adjustTab, setAdjustTab] = useState<AdjustTab>("move");
  const [selectedPlacementKey, setSelectedPlacementKey] = useState<string>("");
  const [moveDay, setMoveDay] = useState<number>(1);
  const [moveStartBlock, setMoveStartBlock] = useState<string>("P1");
  const [moveRoom, setMoveRoom] = useState<string>("");
  const [swapSecondKey, setSwapSecondKey] = useState<string>("");

  const [adjustSuccess, setAdjustSuccess] = useState<string | null>(null);
  const [adjustError, setAdjustError] = useState<{
    message: string;
    kinds: string[];
    violations: ViolationItem[];
  } | null>(null);
  const [actionBanner, setActionBanner] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  const versionQuery = useQuery({
    queryKey: ["timetable", "version", numericId],
    queryFn: () => api.getVersion(numericId),
    enabled: Number.isFinite(numericId) && numericId > 0,
  });

  const version = versionQuery.data;
  const isExam = version?.schedule_type === "exam";
  const classPlacements = useMemo(
    () => (version && !isExam ? (version.placements as ClassPlacement[]) : []),
    [version, isExam]
  );
  const examPlacements = useMemo(
    () => (version && isExam ? (version.placements as ExamPlacement[]) : []),
    [version, isExam]
  );

  const rooms = useMemo(
    () => Array.from(new Set(classPlacements.map((p) => p.room_code))).sort(),
    [classPlacements]
  );

  const sections = useMemo(() => {
    const fromMetrics = (version?.metrics.rooms_per_section ?? []).map((r) => ({
      code: r.section,
      label: r.display_name || r.section,
      rooms: r.rooms,
    }));
    return fromMetrics;
  }, [version]);

  useEffect(() => {
    if (rooms.length > 0 && (!selectedRoom || !rooms.includes(selectedRoom))) {
      setSelectedRoom(rooms[0]);
    }
  }, [rooms, selectedRoom]);

  useEffect(() => {
    if (sections.length > 0 && (!selectedSection || !sections.some((s) => s.code === selectedSection))) {
      setSelectedSection(sections[0].code);
    }
  }, [sections, selectedSection]);

  useEffect(() => {
    if (classPlacements.length > 0 && !selectedPlacementKey) {
      const first = classPlacements[0];
      setSelectedPlacementKey(placementKey(first));
      setMoveDay(first.day);
      setMoveStartBlock(blockCodeForStartMinute(first.start));
      setMoveRoom(first.room_code);
    }
    if (classPlacements.length > 1 && !swapSecondKey) {
      setSwapSecondKey(placementKey(classPlacements[1]));
    }
  }, [classPlacements, selectedPlacementKey, swapSecondKey]);

  const handleSelectPlacement = (p: ClassPlacement) => {
    setSelectedPlacementKey(placementKey(p));
    setMoveDay(p.day);
    setMoveStartBlock(blockCodeForStartMinute(p.start));
    setMoveRoom(p.room_code);
    setAdjustError(null);
    setAdjustSuccess(null);
  };

  const selectedPlacement = useMemo(
    () => classPlacements.find((p) => placementKey(p) === selectedPlacementKey) ?? null,
    [classPlacements, selectedPlacementKey]
  );

  const secondPlacement = useMemo(
    () => classPlacements.find((p) => placementKey(p) === swapSecondKey) ?? null,
    [classPlacements, swapSecondKey]
  );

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
    onSuccess: () => {
      setAdjustError(null);
      setAdjustSuccess(
        `Moved ${selectedPlacement?.session_code} to Day ${moveDay} ${moveStartBlock} in ${moveRoom} (0 violations).`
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
    onSuccess: () => {
      setAdjustError(null);
      setAdjustSuccess(
        `Swapped ${selectedPlacement?.session_code} and ${secondPlacement?.session_code} (0 violations).`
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
      setActionBanner({ kind: "success", text: "Version published. It is now visible on /timetable." });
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
        text: `${format.toUpperCase()} export downloaded.`,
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
        <p style={{ color: "var(--text-muted)" }}>Loading timetable version...</p>
      </div>
    );
  }

  if (versionQuery.isError || !version) {
    return (
      <div className="card">
        <div className="alert alert-error" role="alert">
          Could not load version #{versionId}.
        </div>
        <Link to="/staff/timetable/generate" className="btn">
          &larr; Back to Generate &amp; Versions
        </Link>
      </div>
    );
  }

  const violations = version.violations;
  const hasViolations = violations.length > 0;
  const blockReason = hasViolations
    ? `Blocked: ${violations.length} violation(s) must be resolved first.`
    : undefined;

  const filteredRoomPlacements = classPlacements.filter((p) => p.room_code === selectedRoom);
  const filteredSectionPlacements = classPlacements.filter((p) =>
    matchesSection(p.session_code, selectedSection)
  );
  const searchedPlacements = classPlacements.filter((p) => {
    if (!searchFilter.trim()) return true;
    const q = searchFilter.trim().toLowerCase();
    return (
      p.session_code.toLowerCase().includes(q) ||
      p.room_code.toLowerCase().includes(q) ||
      blockCodeForStartMinute(p.start).toLowerCase().includes(q)
    );
  });

  // Exam grid calculations
  const examDays = Array.from(new Set(examPlacements.map((p) => p.day)));
  const examSlots = Array.from(new Set(examPlacements.map((p) => p.slot_code)));

  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
        <div>
          <Link
            to={isExam ? "/staff/timetable/exams" : "/staff/timetable/generate"}
            style={{ fontSize: "0.86rem" }}
          >
            &larr; Back to {isExam ? "Exam Schedule" : "Generate & Versions"}
          </Link>
          <h1 className="page-title" style={{ marginTop: 4 }}>
            {isExam ? "Exam" : "Class"} Timetable — Version v{version.version_number}
          </h1>
          <div className="row" style={{ fontSize: "0.86rem", color: "var(--text-muted)" }}>
            <span
              className={`badge ${
                version.status === "published" ? "badge-success" : "badge-neutral"
              }`}
            >
              {version.status}
            </span>
            <span>Solver: {version.solver_status}</span>
            <span>Seed: {version.seed ?? "—"}</span>
            <span>Objective: {version.objective_value ?? "—"}</span>
            {version.manually_edited && (
              <span className="badge badge-warning">Manually edited</span>
            )}
          </div>
        </div>

        {/* Publish & Export Actions */}
        <div className="stack" style={{ alignItems: "flex-end" }}>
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
              Export PDF
            </button>
            <button
              type="button"
              className="btn"
              disabled={hasViolations}
              title={blockReason}
              onClick={() => handleExport("excel")}
            >
              Export Excel
            </button>
          </div>
          {hasViolations && (
            <div
              style={{ fontSize: "0.82rem", color: "var(--danger)", fontWeight: 600 }}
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
          {actionBanner.text}
        </div>
      )}

      {/* Violation Panel */}
      <section className="card" aria-labelledby="violations-heading" data-testid="violation-panel">
        <div className="card-header">
          <h2 id="violations-heading" className="card-title">
            Validation Report
          </h2>
          <span className={`badge ${hasViolations ? "badge-danger" : "badge-success"}`}>
            {violations.length} violations
          </span>
        </div>

        {!hasViolations ? (
          <div className="alert alert-success" style={{ marginBottom: 0 }}>
            0 violations — this version satisfies all hard timetable constraints and can be
            published or exported.
          </div>
        ) : (
          <div className="stack">
            <div className="alert alert-error" style={{ marginBottom: 0 }}>
              {violations.length} constraint violation(s) detected. Resolve all violations before
              publishing or exporting.
            </div>
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {violations.map((v, idx) => (
                <li key={idx} style={{ marginBottom: 6 }}>
                  <span className="badge badge-danger" style={{ marginRight: 8 }}>
                    {v.kind}
                  </span>
                  <span>{v.message}</span>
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
              <h2 id="grid-viewer-heading" className="card-title">
                Timetable Grid (BDU 10-Period Layout)
              </h2>
              <div className="row" role="tablist" aria-label="Grid View Mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "room"}
                  className={`btn btn-sm ${viewMode === "room" ? "btn-primary" : ""}`}
                  onClick={() => setViewMode("room")}
                >
                  By Room
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "section"}
                  className={`btn btn-sm ${viewMode === "section" ? "btn-primary" : ""}`}
                  onClick={() => setViewMode("section")}
                >
                  By Section
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "teacher"}
                  className={`btn btn-sm ${viewMode === "teacher" ? "btn-primary" : ""}`}
                  onClick={() => setViewMode("teacher")}
                >
                  By Teacher
                </button>
              </div>
            </div>

            {viewMode === "room" && (
              <div className="stack">
                {rooms.length === 0 ? (
                  <p style={{ color: "var(--text-muted)", margin: 0 }}>
                    No room placements in this version.
                  </p>
                ) : (
                  <>
                    <div className="field" style={{ maxWidth: 280 }}>
                      <label htmlFor="room-picker">Select Room ({rooms.length})</label>
                      <select
                        id="room-picker"
                        className="select"
                        value={selectedRoom}
                        onChange={(e) => setSelectedRoom(e.target.value)}
                      >
                        {rooms.map((r) => (
                          <option key={r} value={r}>
                            {r}
                          </option>
                        ))}
                      </select>
                    </div>
                    <BduPlacementGrid
                      placements={filteredRoomPlacements}
                      selectedKey={selectedPlacementKey}
                      onSelectPlacement={handleSelectPlacement}
                      title={`Room ${selectedRoom} — Click any session to load it into Manual Adjust`}
                    />
                  </>
                )}
              </div>
            )}

            {viewMode === "section" && (
              <div className="stack">
                {sections.length === 0 ? (
                  <p style={{ color: "var(--text-muted)" }}>
                    No section room metrics available for this version.
                  </p>
                ) : (
                  <>
                    <div className="field" style={{ maxWidth: 340 }}>
                      <label htmlFor="section-picker">Select Section ({sections.length})</label>
                      <select
                        id="section-picker"
                        className="select"
                        value={selectedSection}
                        onChange={(e) => setSelectedSection(e.target.value)}
                      >
                        {sections.map((s) => (
                          <option key={s.code} value={s.code}>
                            {s.label} ({s.rooms.join(", ") || "no rooms"})
                          </option>
                        ))}
                      </select>
                    </div>
                    {filteredSectionPlacements.length > 0 ? (
                      <BduPlacementGrid
                        placements={filteredSectionPlacements}
                        selectedKey={selectedPlacementKey}
                        onSelectPlacement={handleSelectPlacement}
                        title={`Section ${selectedSection} — Matched from session codes`}
                      />
                    ) : (
                      <div className="alert alert-info">
                        No placements matched section code &ldquo;{selectedSection}&rdquo; by
                        session code prefix. The officer version API returns raw placements without
                        offering-to-section links; use <strong>By Room</strong> or{" "}
                        <strong>Export PDF</strong> for full BDU section sheets.
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {viewMode === "teacher" && (
              <div className="stack">
                <div className="alert alert-info" style={{ marginBottom: 0 }}>
                  Teacher-level grid filtering requires teacher metadata on{" "}
                  <code>GET /timetable/versions/&#123;id&#125;</code> (currently returns{" "}
                  <code>session_code</code>, <code>day</code>, <code>start</code>,{" "}
                  <code>end</code>, <code>room_code</code> only). Use <strong>Export PDF</strong>{" "}
                  for per-teacher pages or filter all placements below.
                </div>
                <div className="field" style={{ maxWidth: 320 }}>
                  <label htmlFor="placement-search">Filter All Placements</label>
                  <input
                    id="placement-search"
                    className="input"
                    placeholder="Search session code, room, or period..."
                    value={searchFilter}
                    onChange={(e) => setSearchFilter(e.target.value)}
                  />
                </div>
                <div className="table-wrap" style={{ maxHeight: 340, overflowY: "auto" }}>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Session</th>
                        <th>Occ</th>
                        <th>Day</th>
                        <th>Period</th>
                        <th>Room</th>
                        <th>Select</th>
                      </tr>
                    </thead>
                    <tbody>
                      {searchedPlacements.slice(0, 120).map((p) => (
                        <tr key={placementKey(p)}>
                          <td>
                            <strong>{p.session_code}</strong>
                          </td>
                          <td>{p.occurrence}</td>
                          <td>{BDU_DAYS.find((d) => d.num === p.day)?.name ?? `Day ${p.day}`}</td>
                          <td>{blockCodeForStartMinute(p.start)}</td>
                          <td>{p.room_code}</td>
                          <td>
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => handleSelectPlacement(p)}
                            >
                              Select
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>

          {/* Manual Adjust Panel */}
          <section className="card" aria-labelledby="manual-adjust-heading">
            <div className="card-header">
              <h2 id="manual-adjust-heading" className="card-title">
                Manual Review &amp; Adjust
              </h2>
              <div className="row">
                <button
                  type="button"
                  className={`btn btn-sm ${adjustTab === "move" ? "btn-primary" : ""}`}
                  onClick={() => {
                    setAdjustTab("move");
                    setAdjustError(null);
                    setAdjustSuccess(null);
                  }}
                >
                  Move Session
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${adjustTab === "swap" ? "btn-primary" : ""}`}
                  onClick={() => {
                    setAdjustTab("swap");
                    setAdjustError(null);
                    setAdjustSuccess(null);
                  }}
                >
                  Swap Sessions
                </button>
              </div>
            </div>

            {adjustSuccess && (
              <div className="alert alert-success" role="status">
                {adjustSuccess}
              </div>
            )}

            {adjustError && (
              <div className="alert alert-error" role="alert" data-testid="adjust-error-banner">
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
                    <span>Violated rule(s):</span>
                    {adjustError.kinds.map((k, idx) => (
                      <React.Fragment key={k}>
                        <span className="badge badge-danger">{k}</span>
                        {idx < adjustError.kinds.length - 1 ? " " : ""}
                      </React.Fragment>
                    ))}
                  </div>
                )}
                {adjustError.violations.length > 0 && (
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                    {adjustError.violations.map((v, i) => (
                      <li key={i}>
                        <strong>{v.kind}</strong>: {v.message}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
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
                      const found = classPlacements.find(
                        (p) => placementKey(p) === e.target.value
                      );
                      if (found) handleSelectPlacement(found);
                    }}
                  >
                    {classPlacements.map((p) => (
                      <option key={placementKey(p)} value={placementKey(p)}>
                        {p.session_code} (occ {p.occurrence}, Day {p.day}{" "}
                        {blockCodeForStartMinute(p.start)}, {p.room_code})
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
                    className="input"
                    list="available-rooms-list"
                    value={moveRoom}
                    onChange={(e) => setMoveRoom(e.target.value)}
                    required
                  />
                  <datalist id="available-rooms-list">
                    {rooms.map((r) => (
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
                    {classPlacements.map((p) => (
                      <option key={placementKey(p)} value={placementKey(p)}>
                        {p.session_code} (occ {p.occurrence}, Day {p.day}{" "}
                        {blockCodeForStartMinute(p.start)}, {p.room_code})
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
                    {classPlacements.map((p) => (
                      <option key={placementKey(p)} value={placementKey(p)}>
                        {p.session_code} (occ {p.occurrence}, Day {p.day}{" "}
                        {blockCodeForStartMinute(p.start)}, {p.room_code})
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
            <p style={{ color: "var(--text-muted)" }}>No exam placements in this version.</p>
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
                          <td key={`${day}:${slot}`} className="bdu-cell-session">
                            {cellExams.map((ex) => (
                              <div key={ex.exam_code} style={{ marginBottom: 4 }}>
                                <span className="bdu-cell-line-bold">{ex.exam_code}</span>{" "}
                                <span style={{ fontSize: "0.8rem" }}>({ex.room_code})</span>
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
