import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, GraduationCap, Search, Sparkles } from "lucide-react";
import {
  api,
  ApiError,
  ConfirmExamsFromOfferingsPayload,
  ExamFromOfferingsPreviewResponse,
  ExamKind,
} from "../../api/client";
import { EmptyState } from "../ui";
import type { ExamSlotDraft } from "./types";

interface DeriveOfferingsPanelProps {
  termId: number;
  examKind?: ExamKind;
  availableSlots?: ExamSlotDraft[];
  onBanner: (banner: { kind: "success" | "error"; text: string } | null) => void;
  onWarnings: (warnings: string[]) => void;
}

const PAGE_SIZE = 50;

export function DeriveOfferingsPanel({
  termId,
  examKind = "mid",
  availableSlots = [],
  onBanner,
  onWarnings,
}: DeriveOfferingsPanelProps) {
  const queryClient = useQueryClient();
  const [preview, setPreview] = useState<ExamFromOfferingsPreviewResponse | null>(null);
  const [excludedCodes, setExcludedCodes] = useState<Set<string>>(() => new Set());
  const [groupOverrides, setGroupOverrides] = useState<Record<string, string>>({});
  const [groupSlotChoices, setGroupSlotChoices] = useState<Record<string, string>>({});
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);

  const previewMutation = useMutation({
    mutationFn: () => api.previewExamsFromOfferings(termId, examKind),
    onSuccess: (res) => {
      setPreview(res);
      setExcludedCodes(new Set());
      setGroupOverrides({});
      setGroupSlotChoices({});
      setSearch("");
      setPage(0);
      onBanner(null);
    },
    onError: (err) => {
      onBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not derive exams from class offerings.",
      });
    },
  });

  const confirmMutation = useMutation({
    mutationFn: (payload: ConfirmExamsFromOfferingsPayload) =>
      api.confirmExamsFromOfferings(termId, payload, false, examKind),
    onSuccess: (res) => {
      setPreview(null);
      setExcludedCodes(new Set());
      setGroupOverrides({});
      setGroupSlotChoices({});
      onWarnings(res.warnings ?? []);
      onBanner({
        kind: "success",
        text: `Saved ${res.counts.exams ?? 0} ${examKind === "final" ? "final" : "mid"} exam(s) derived from class offerings (${res.counts.common_groups ?? 0} common course group(s)).`,
      });
      queryClient.invalidateQueries({ queryKey: ["timetable", "exams", "setup", termId] });
    },
    onError: (err) => {
      onBanner({
        kind: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Could not save exams derived from class offerings.",
      });
    },
  });

  const exams = preview?.exams ?? [];
  const suggestedExcludeCount = useMemo(
    () => exams.filter((e) => e.suggested_exclude).length,
    [exams]
  );
  const selectedCount = exams.length - excludedCodes.size;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return exams;
    return exams.filter((ex) => {
      const grp = groupOverrides[ex.code] ?? ex.common_group ?? "";
      return (
        ex.course_code.toLowerCase().includes(q) ||
        ex.course_name.toLowerCase().includes(q) ||
        ex.section_codes.join(" ").toLowerCase().includes(q) ||
        grp.toLowerCase().includes(q)
      );
    });
  }, [exams, search, groupOverrides]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages - 1);
  const pageRows = filtered.slice(safePage * PAGE_SIZE, (safePage + 1) * PAGE_SIZE);

  const toggleExam = (code: string) => {
    setExcludedCodes((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  const handleUncheckSuggested = () => {
    setExcludedCodes((prev) => {
      const next = new Set(prev);
      for (const ex of exams) {
        if (ex.suggested_exclude) next.add(ex.code);
      }
      return next;
    });
  };

  const handleCheckAll = () => {
    setExcludedCodes(new Set());
  };

  const slotChoicesList = useMemo(() => {
    if (availableSlots.length > 0) {
      return availableSlots.filter((s) => s.code.trim()).map((s) => ({
        code: s.code.trim(),
        label: s.label.trim() || s.code.trim(),
      }));
    }
    return examKind === "final"
      ? [
          { code: "AM", label: "Morning (2:30-5:30 EC)" },
          { code: "EX4", label: "Late Morning Exception (4:00-7:00 EC)" },
          { code: "PM", label: "Afternoon (8:00-11:00 EC)" },
        ]
      : [
          { code: "AM", label: "Morning (2:30-4:00 EC)" },
          { code: "EX4", label: "Late Morning Exception (4:00-5:30 EC)" },
          { code: "PM", label: "Afternoon (8:00-9:30 EC)" },
        ];
  }, [availableSlots, examKind]);

  const handleConfirm = () => {
    const changedGroups: Record<string, string> = {};
    for (const ex of exams) {
      if (Object.prototype.hasOwnProperty.call(groupOverrides, ex.code)) {
        const nextVal = groupOverrides[ex.code].trim();
        if (nextVal !== (ex.common_group || "").trim()) {
          changedGroups[ex.code] = nextVal;
        }
      }
    }
    const cleanSlotChoices: Record<string, string> = {};
    for (const [cg, sc] of Object.entries(groupSlotChoices)) {
      if (cg.trim() && sc.trim()) {
        cleanSlotChoices[cg.trim()] = sc.trim();
      }
    }
    confirmMutation.mutate({
      excluded_codes: Array.from(excludedCodes),
      common_group_overrides: Object.keys(changedGroups).length > 0 ? changedGroups : undefined,
      common_group_slot_choices:
        Object.keys(cleanSlotChoices).length > 0 ? cleanSlotChoices : undefined,
    });
  };

  return (
    <div className="stack" style={{ gap: 16 }} data-testid="exam-offerings-panel">
      <p style={{ margin: 0, fontSize: "0.9375rem", color: "var(--text-secondary)", lineHeight: 1.5 }}>
        Build the exam list directly from this term&apos;s imported class lecture offerings. Courses
        shared by two or more sections are automatically grouped into common exams — including
        cross-department courses with the same title.
      </p>

      <div className="row">
        <button
          type="button"
          className="btn btn-primary"
          disabled={previewMutation.isPending}
          onClick={() => previewMutation.mutate()}
        >
          <Sparkles size={15} strokeWidth={1.5} aria-hidden="true" />
          <span>
            {previewMutation.isPending
              ? "Scanning class offerings…"
              : "Preview Exam List from Offerings"}
          </span>
        </button>

        {preview && exams.length > 0 && (
          <button
            type="button"
            className="btn btn-primary"
            disabled={confirmMutation.isPending || selectedCount === 0}
            onClick={handleConfirm}
          >
            <CheckCircle2 size={15} strokeWidth={1.5} aria-hidden="true" />
            <span>
              {confirmMutation.isPending
                ? "Saving exams…"
                : `Confirm & Save ${selectedCount} Exam(s)`}
            </span>
          </button>
        )}
      </div>

      {preview && (
        <div data-testid="exam-offerings-preview">
          <div className="summary-ribbon" style={{ marginBottom: 16 }}>
            <div className="summary-ribbon-item">
              <span className="summary-ribbon-label">Exams Included</span>
              <span className="summary-ribbon-value">{selectedCount}</span>
            </div>
            <div className="summary-ribbon-item">
              <span className="summary-ribbon-label">Excluded</span>
              <span className="summary-ribbon-value">{excludedCodes.size}</span>
            </div>
            <div className="summary-ribbon-item">
              <span className="summary-ribbon-label">Sections</span>
              <span className="summary-ribbon-value">{preview.counts.sections}</span>
            </div>
            <div className="summary-ribbon-item">
              <span className="summary-ribbon-label">Common Course Groups</span>
              <span className="summary-ribbon-value">{preview.counts.common_groups}</span>
            </div>
          </div>

          {(preview.cross_year_common_groups ?? []).filter((g) => g.has_time_conflict).length > 0 && (
            <div className="alert alert-warning" style={{ marginBottom: 16 }} data-testid="derive-cross-year-prompt">
              <div className="alert-body" style={{ width: "100%" }}>
                <strong>Cross-year common exams — choose which time to use:</strong>
                <div className="stack" style={{ gap: 10, marginTop: 10 }}>
                  {(preview.cross_year_common_groups ?? [])
                    .filter((g) => g.has_time_conflict)
                    .map((g) => (
                      <div
                        key={g.common_group}
                        className="row"
                        style={{ justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}
                      >
                        <div>
                          <div style={{ fontWeight: 600 }}>
                            {g.course_names.join(" / ")} <span className="mono">({g.common_group})</span>
                          </div>
                          <div style={{ fontSize: "0.8125rem", color: "var(--text-secondary)" }}>
                            {g.years
                              .map(
                                (yr) =>
                                  `Year ${yr} (usual ${g.usual_times_by_year[String(yr)] ?? "any"}): ${(g.sections_by_year[String(yr)] ?? []).join(", ")}`
                              )
                              .join(" · ")}
                          </div>
                        </div>
                        <div className="field" style={{ minWidth: 230 }}>
                          <label htmlFor={`derive-cg-slot-${g.common_group}`} className="sr-only">
                            Time slot for {g.common_group}
                          </label>
                          <select
                            id={`derive-cg-slot-${g.common_group}`}
                            className="select"
                            value={groupSlotChoices[g.common_group] ?? ""}
                            onChange={(e) =>
                              setGroupSlotChoices((prev) => ({
                                ...prev,
                                [g.common_group]: e.target.value,
                              }))
                            }
                          >
                            <option value="">Choose time later…</option>
                            {slotChoicesList.map((sl) => (
                              <option key={sl.code} value={sl.code}>
                                {sl.code} — {sl.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                    ))}
                </div>
              </div>
            </div>
          )}

          {exams.length === 0 ? (
            <EmptyState
              icon={<GraduationCap size={18} strokeWidth={1.5} />}
              title="No lecture offerings found"
              description="Import a class timetable workbook on this term first."
            />
          ) : (
            <>
              <div className="row" style={{ justifyContent: "space-between", gap: 10, marginBottom: 10 }}>
                <div className="field" style={{ flex: "1 1 220px", maxWidth: 340 }}>
                  <label htmlFor="offerings-search" className="sr-only">
                    Search derived exams
                  </label>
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
                      id="offerings-search"
                      type="search"
                      className="input"
                      style={{ paddingLeft: 32 }}
                      placeholder="Filter by course, section, or group…"
                      value={search}
                      onChange={(e) => {
                        setSearch(e.target.value);
                        setPage(0);
                      }}
                    />
                  </div>
                </div>

                <div className="row" style={{ gap: 8 }}>
                  {suggestedExcludeCount > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={handleUncheckSuggested}
                    >
                      Uncheck Seminars &amp; Projects ({suggestedExcludeCount})
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={excludedCodes.size === 0}
                    onClick={handleCheckAll}
                  >
                    Check All
                  </button>
                </div>
              </div>

              <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ width: 52 }}>Include</th>
                      <th>Section</th>
                      <th>Course</th>
                      <th style={{ minWidth: 210 }}>Common Group</th>
                      <th className="num" style={{ width: 92 }}>
                        Min Seats
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {pageRows.map((ex) => {
                      const included = !excludedCodes.has(ex.code);
                      const groupValue = Object.prototype.hasOwnProperty.call(groupOverrides, ex.code)
                        ? groupOverrides[ex.code]
                        : ex.common_group || "";
                      return (
                        <tr
                          key={ex.code}
                          style={{ opacity: included ? 1 : 0.55 }}
                        >
                          <td>
                            <input
                              type="checkbox"
                              checked={included}
                              aria-label={`Include ${ex.course_code} for ${ex.section_codes.join(", ")}`}
                              onChange={() => toggleExam(ex.code)}
                            />
                          </td>
                          <td className="mono">{ex.section_codes.join(", ")}</td>
                          <td>
                            <div>
                              <strong className="mono">{ex.course_code}</strong> — {ex.course_name}
                            </div>
                            <div className="row" style={{ gap: 6, marginTop: 4 }}>
                              {ex.suggested_exclude && (
                                <span className="badge badge-warning">Seminar / Project</span>
                              )}
                              {ex.grouping_reason === "same_title" && (
                                <span className="badge badge-primary">Matched by title</span>
                              )}
                              {ex.grouping_reason === "same_code" && (
                                <span className="badge badge-neutral">Same code</span>
                              )}
                            </div>
                          </td>
                          <td style={{ minWidth: 210 }}>
                            <input
                              type="text"
                              className="input mono"
                              style={{ height: 34, fontSize: "0.8125rem", minWidth: 210 }}
                              aria-label={`Common group for ${ex.course_code} (${ex.section_codes.join(", ")})`}
                              title={groupValue || undefined}
                              placeholder="None"
                              value={groupValue}
                              onChange={(e) => {
                                const val = e.target.value;
                                setGroupOverrides((prev) => ({ ...prev, [ex.code]: val }));
                              }}
                            />
                          </td>
                          <td className="num mono">{ex.min_capacity}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {filtered.length > PAGE_SIZE && (
                <div className="row" style={{ justifyContent: "space-between", marginTop: 10 }}>
                  <span style={{ fontSize: "0.8125rem", color: "var(--text-muted)" }}>
                    Showing {safePage * PAGE_SIZE + 1}–
                    {Math.min((safePage + 1) * PAGE_SIZE, filtered.length)} of {filtered.length}
                  </span>
                  <div className="row">
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={safePage === 0}
                      onClick={() => setPage((p) => Math.max(0, p - 1))}
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={safePage >= totalPages - 1}
                      onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
