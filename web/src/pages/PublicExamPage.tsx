import React, { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { CalendarOff, ChevronDown, ChevronUp, Printer } from "lucide-react";
import { api, ApiError, type ExamKind } from "../api/client";
import { PublicLayout } from "../components/PublicLayout";
import { EmptyState, useDocumentTitle } from "../components/ui";
import { formatLocalDate } from "../utils/datetime";

export function PublicExamPage() {
  useDocumentTitle("Published Exam Schedule");

  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedFacultyCode, setSelectedFacultyCode] = useState<string>(
    () => searchParams.get("faculty") ?? ""
  );
  const [selectedExamKind, setSelectedExamKind] = useState<ExamKind | undefined>(() => {
    const raw = searchParams.get("kind");
    return raw === "mid" || raw === "final" ? raw : undefined;
  });
  const [selectedDeptCode, setSelectedDeptCode] = useState<string>(
    () => searchParams.get("dept") ?? ""
  );
  const [selectedSectionCode, setSelectedSectionCode] = useState<string>(
    () => searchParams.get("section") ?? ""
  );
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);

  const facultiesQuery = useQuery({
    queryKey: ["public", "exams", "faculties"],
    queryFn: () => api.listPublicExamFaculties(),
    retry: false,
  });

  const faculties = facultiesQuery.data ?? [];
  const hasFaculties = faculties.length > 0;
  const effectiveFacultyCode = hasFaculties
    ? faculties.some((f) => f.code === selectedFacultyCode)
      ? selectedFacultyCode
      : faculties[0].code
    : undefined;
  const activeFacultyObj = faculties.find((f) => f.code === effectiveFacultyCode) ?? null;
  const availableExamKinds: ExamKind[] =
    activeFacultyObj?.available_exam_kinds && activeFacultyObj.available_exam_kinds.length > 0
      ? activeFacultyObj.available_exam_kinds
      : [];
  const effectiveExamKind: ExamKind | undefined =
    availableExamKinds.length > 0
      ? selectedExamKind && availableExamKinds.includes(selectedExamKind)
        ? selectedExamKind
        : availableExamKinds[0]
      : selectedExamKind;

  useEffect(() => {
    if (faculties.length === 0) return;
    if (!selectedFacultyCode || !faculties.some((f) => f.code === selectedFacultyCode)) {
      setSelectedFacultyCode(faculties[0].code);
      if (selectedFacultyCode) {
        setSelectedDeptCode("");
        setSelectedSectionCode("");
      }
    }
  }, [faculties, selectedFacultyCode]);

  const deptsEnabled =
    facultiesQuery.isError ||
    (facultiesQuery.isSuccess && (!hasFaculties || Boolean(effectiveFacultyCode)));

  const deptsQuery = useQuery({
    queryKey: [
      "public",
      "exams",
      "departments",
      effectiveFacultyCode ?? null,
      effectiveExamKind ?? null,
    ],
    queryFn: () => api.listPublicExamDepartments(effectiveFacultyCode, undefined, effectiveExamKind),
    enabled: deptsEnabled,
    retry: false,
  });

  const departments = deptsQuery.data ?? [];
  const activeDept = departments.find((d) => d.code === selectedDeptCode) ?? null;
  const sections = activeDept?.sections ?? [];
  const activeSection = sections.find((s) => s.code === selectedSectionCode) ?? null;
  const activeFaculty = faculties.find((f) => f.code === effectiveFacultyCode) ?? null;

  useEffect(() => {
    if (departments.length === 0) return;
    if (!selectedDeptCode || !departments.some((d) => d.code === selectedDeptCode)) {
      const first = departments[0];
      setSelectedDeptCode(first.code);
      setSelectedSectionCode(first.sections[0]?.code ?? "");
    }
  }, [departments, selectedDeptCode]);

  useEffect(() => {
    if (!activeDept) return;
    if (
      activeDept.sections.length > 0 &&
      !activeDept.sections.some((s) => s.code === selectedSectionCode)
    ) {
      setSelectedSectionCode(activeDept.sections[0].code);
    }
  }, [activeDept, selectedSectionCode]);

  // Sync resolved selection to URL query parameters for shareable links & bookmarks
  useEffect(() => {
    if (!activeDept || !activeSection) return;
    const currentFaculty = searchParams.get("faculty") ?? "";
    const currentKind = searchParams.get("kind") ?? "";
    const currentDept = searchParams.get("dept") ?? "";
    const currentSection = searchParams.get("section") ?? "";
    const nextFaculty = effectiveFacultyCode ?? "";
    const nextKind = effectiveExamKind ?? "";
    if (
      currentFaculty === nextFaculty &&
      currentKind === nextKind &&
      currentDept === activeDept.code &&
      currentSection === activeSection.code
    ) {
      return;
    }
    const next = new URLSearchParams();
    if (nextFaculty) next.set("faculty", nextFaculty);
    if (nextKind) next.set("kind", nextKind);
    next.set("dept", activeDept.code);
    next.set("section", activeSection.code);
    setSearchParams(next, { replace: true });
  }, [effectiveFacultyCode, effectiveExamKind, activeDept, activeSection, searchParams, setSearchParams]);

  const examsQuery = useQuery({
    queryKey: [
      "public",
      "exams",
      "section",
      effectiveFacultyCode ?? null,
      effectiveExamKind ?? null,
      selectedDeptCode,
      selectedSectionCode,
    ],
    queryFn: () =>
      api.getPublicSectionExams(
        selectedDeptCode,
        selectedSectionCode,
        effectiveFacultyCode,
        undefined,
        effectiveExamKind
      ),
    enabled: Boolean(selectedDeptCode && selectedSectionCode),
    retry: false,
  });

  const isLoadingList = facultiesQuery.isLoading || (deptsEnabled && deptsQuery.isLoading);
  const isUnpublished404 =
    deptsQuery.isError &&
    deptsQuery.error instanceof ApiError &&
    deptsQuery.error.status === 404;
  const isEmptyPublished =
    !isLoadingList &&
    !deptsQuery.isError &&
    facultiesQuery.isSuccess &&
    faculties.length === 0 &&
    departments.length === 0;

  const hasActiveSelection = Boolean(activeDept && activeSection);
  const collapseMobilePicker = hasActiveSelection && !mobileFiltersOpen;

  const examRows = examsQuery.data?.exams ?? [];
  const showWeekdayColumn = examRows.some((row) => {
    const day = (row.weekday ?? "").trim();
    return day !== "" && day !== "—" && day !== "-";
  });

  const printAction = (
    <button
      type="button"
      className="btn btn-sm"
      onClick={() => window.print()}
      disabled={!examsQuery.data}
    >
      <Printer size={15} strokeWidth={1.6} aria-hidden="true" />
      <span>Print</span>
    </button>
  );

  return (
    <PublicLayout headerActions={printAction}>
      <div className="page-header no-print">
        <div>
          <h1 className="page-title">Published Exam Schedule</h1>
          <p className="page-subtitle">
            Official section examination dates and rooms in Ethiopian calendar and local clock
          </p>
        </div>
      </div>

      {isLoadingList && (
        <div className="card">
          <p style={{ color: "var(--text-muted)", margin: 0 }}>
            Loading published exam schedules…
          </p>
        </div>
      )}

      {(isUnpublished404 || isEmptyPublished) && (
        <EmptyState
          testId="public-exam-empty-state"
          icon={<CalendarOff size={20} strokeWidth={1.6} />}
          title="No published exam schedule yet"
          description="The timetable office has not published an exam schedule for the current term yet. Check back once the official schedule is released."
        />
      )}

      {deptsQuery.isError && !isUnpublished404 && (
        <div className="alert alert-error" role="alert">
          <div className="alert-body">
            Unable to load published exam schedules right now. Try again shortly.
          </div>
        </div>
      )}

      {!isLoadingList && (hasFaculties || departments.length > 0) && (
        <>
          <section
            className={`public-picker-bar no-print${
              collapseMobilePicker ? " public-picker-collapsed" : ""
            }`}
            aria-label="Schedule Filters"
          >
            {hasActiveSelection && (
              <div className="public-filter-summary">
                <div style={{ minWidth: 0 }}>
                  <div className="public-filter-summary-text">
                    {activeDept?.name} · {activeSection?.display_name}
                  </div>
                  {activeFaculty && (
                    <div className="public-filter-summary-sub">{activeFaculty.name}</div>
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  aria-expanded={mobileFiltersOpen}
                  onClick={() => setMobileFiltersOpen((open) => !open)}
                >
                  <span>{mobileFiltersOpen ? "Done" : "Change"}</span>
                  {mobileFiltersOpen ? (
                    <ChevronUp size={15} strokeWidth={1.6} aria-hidden="true" />
                  ) : (
                    <ChevronDown size={15} strokeWidth={1.6} aria-hidden="true" />
                  )}
                </button>
              </div>
            )}

            <div className="public-picker-fields">
              {availableExamKinds.length > 1 && (
                <div className="field">
                  <label htmlFor="public-exam-kind">Exam Period</label>
                  <select
                    id="public-exam-kind"
                    className="select"
                    value={effectiveExamKind ?? availableExamKinds[0]}
                    onChange={(e) => {
                      setSelectedExamKind(e.target.value as ExamKind);
                      setSelectedDeptCode("");
                      setSelectedSectionCode("");
                    }}
                  >
                    {availableExamKinds.map((k) => (
                      <option key={k} value={k}>
                        {k === "final" ? "Final Exam" : "Mid-Exam"}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {hasFaculties && (
                <div className="field">
                  <label htmlFor="public-exam-faculty">Faculty</label>
                  <select
                    id="public-exam-faculty"
                    className="select"
                    value={effectiveFacultyCode ?? ""}
                    onChange={(e) => {
                      setSelectedFacultyCode(e.target.value);
                      setSelectedDeptCode("");
                      setSelectedSectionCode("");
                    }}
                  >
                    {faculties.map((f) => (
                      <option key={f.code} value={f.code}>
                        {f.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="field">
                <label htmlFor="public-exam-department">Department</label>
                <select
                  id="public-exam-department"
                  className="select"
                  value={selectedDeptCode}
                  disabled={departments.length === 0}
                  onChange={(e) => {
                    const code = e.target.value;
                    setSelectedDeptCode(code);
                    const dept = departments.find((d) => d.code === code);
                    setSelectedSectionCode(dept?.sections[0]?.code ?? "");
                  }}
                >
                  {departments.map((d) => (
                    <option key={d.code} value={d.code}>
                      {d.name} ({d.sections.length}{" "}
                      {d.sections.length === 1 ? "section" : "sections"})
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label htmlFor="public-exam-section">Section</label>
                <select
                  id="public-exam-section"
                  className="select"
                  value={selectedSectionCode}
                  disabled={sections.length === 0}
                  onChange={(e) => {
                    setSelectedSectionCode(e.target.value);
                    setMobileFiltersOpen(false);
                  }}
                >
                  {sections.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.display_name} — Year {s.year} ({s.program})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {sections.length > 1 && sections.length <= 10 && (
              <div className="section-chips" role="group" aria-label="Quick section switcher">
                {sections.map((s) => {
                  const active = s.code === selectedSectionCode;
                  return (
                    <button
                      key={s.code}
                      type="button"
                      className={`section-chip${active ? " section-chip-active" : ""}`}
                      aria-pressed={active}
                      onClick={() => {
                        setSelectedSectionCode(s.code);
                        setMobileFiltersOpen(false);
                      }}
                    >
                      {s.display_name}
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          {examsQuery.isLoading && (
            <div className="card">
              <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading section exams…</p>
            </div>
          )}

          {examsQuery.isError && (
            <div className="alert alert-error" role="alert">
              <div className="alert-body">
                Could not load the exam schedule for the selected section.
              </div>
            </div>
          )}

          {examsQuery.data && (
            <section className="card" data-testid="public-exam-card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">
                    {examsQuery.data.faculty?.name && (
                      <span>{examsQuery.data.faculty.name} · </span>
                    )}
                    {examsQuery.data.department.name} — {examsQuery.data.section.display_name}
                  </h2>
                  <p className="card-desc">
                    {examsQuery.data.term_name} · {examsQuery.data.section.program} · Year{" "}
                    {examsQuery.data.section.year}
                    {examsQuery.data.semester
                      ? ` · ${
                          /^sem/i.test(examsQuery.data.semester.trim())
                            ? examsQuery.data.semester.trim()
                            : `Sem. ${examsQuery.data.semester.trim()}`
                        }`
                      : ""}
                    {examsQuery.data.published_at && (
                      <>
                        {" "}
                        · Published {formatLocalDate(examsQuery.data.published_at)}
                      </>
                    )}
                  </p>
                </div>
                <div className="row no-print" style={{ gap: 8 }}>
                  {examsQuery.data.exam_kind && (
                    <span className="badge badge-primary">
                      {examsQuery.data.exam_kind === "final" ? "Final Exam" : "Mid-Exam"}
                    </span>
                  )}
                  <span className="badge badge-success">
                    <span className="status-dot" aria-hidden="true" />
                    Published
                  </span>
                </div>
              </div>

              {examRows.length === 0 ? (
                <EmptyState
                  icon={<CalendarOff size={20} strokeWidth={1.6} />}
                  title="No exams listed for this section"
                  description="No examination sessions are scheduled for this section in the published term."
                />
              ) : (
                <>
                  {/* Desktop & Print Table */}
                  <div className="public-desktop-grid">
                    <div className="table-wrap">
                      <table className="data-table exam-schedule-table">
                        <thead>
                          <tr>
                            <th style={{ width: 165 }}>Date (EC)</th>
                            {showWeekdayColumn && <th style={{ width: 112 }}>Day</th>}
                            <th className="exam-time-col">Time</th>
                            <th style={{ width: 130 }}>Course Code</th>
                            <th>Course Title</th>
                            <th style={{ minWidth: 120 }}>Room</th>
                          </tr>
                        </thead>
                        <tbody>
                          {examRows.map((row, idx) => (
                            <tr key={`${row.course_code}-${row.date}-${idx}`}>
                              <td>
                                <strong>{row.date_display}</strong>
                                {row.is_early_exception && (
                                  <span className="badge badge-warning" style={{ marginLeft: 6 }}>
                                    Early exam
                                  </span>
                                )}
                                {row.date !== row.date_display && (
                                  <div
                                    className="mono"
                                    style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}
                                  >
                                    {row.date}
                                  </div>
                                )}
                              </td>
                              {showWeekdayColumn && <td>{row.weekday || "—"}</td>}
                              <td className="mono exam-time-col">{row.time}</td>
                              <td className="mono">
                                <strong>{row.course_code}</strong>
                              </td>
                              <td>{row.course_title}</td>
                              <td className="mono">
                                <span className="badge badge-neutral">{row.room}</span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Mobile Flat Hairline Exam List */}
                  <div className="public-mobile-agenda" data-testid="public-exam-mobile-agenda">
                    <div className="exam-mobile-list">
                      {examRows.map((row, idx) => (
                        <article
                          key={`mob-${row.course_code}-${row.date}-${idx}`}
                          className="exam-mobile-row"
                        >
                          <div className="exam-mobile-row-top">
                            <span
                              style={{
                                fontSize: "0.875rem",
                                fontWeight: 600,
                                color: "var(--text-secondary)",
                              }}
                            >
                              {row.date_display}
                              {row.weekday && row.weekday !== "—" ? ` · ${row.weekday}` : ""}
                              {row.is_early_exception && (
                                <span className="badge badge-warning" style={{ marginLeft: 6 }}>
                                  Early exam
                                </span>
                              )}
                            </span>
                            <span className="badge badge-neutral mono">{row.room}</span>
                          </div>
                          <div className="agenda-course">{row.course_title}</div>
                          <div
                            className="row"
                            style={{
                              justifyContent: "space-between",
                              fontSize: "0.875rem",
                              color: "var(--text-secondary)",
                            }}
                          >
                            <span className="mono" style={{ fontWeight: 600 }}>
                              {row.course_code}
                            </span>
                            <span className="mono">{row.time}</span>
                          </div>
                        </article>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </section>
          )}
        </>
      )}
    </PublicLayout>
  );
}
