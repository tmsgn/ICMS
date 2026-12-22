import React, { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarOff, Printer } from "lucide-react";
import { api, ApiError } from "../api/client";
import { PublicLayout } from "../components/PublicLayout";
import { EmptyState, useDocumentTitle } from "../components/ui";

export function PublicExamPage() {
  useDocumentTitle("Published Exam Schedule");

  const [selectedDeptCode, setSelectedDeptCode] = useState<string>("");
  const [selectedSectionCode, setSelectedSectionCode] = useState<string>("");

  const deptsQuery = useQuery({
    queryKey: ["public", "exams", "departments"],
    queryFn: () => api.listPublicExamDepartments(),
    retry: false,
  });

  const departments = deptsQuery.data ?? [];
  const activeDept = departments.find((d) => d.code === selectedDeptCode) ?? null;
  const sections = activeDept?.sections ?? [];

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

  const examsQuery = useQuery({
    queryKey: ["public", "exams", "section", selectedDeptCode, selectedSectionCode],
    queryFn: () => api.getPublicSectionExams(selectedDeptCode, selectedSectionCode),
    enabled: Boolean(selectedDeptCode && selectedSectionCode),
    retry: false,
  });

  const isUnpublished404 =
    deptsQuery.isError &&
    deptsQuery.error instanceof ApiError &&
    deptsQuery.error.status === 404;

  const printAction = (
    <button
      type="button"
      className="btn btn-sm"
      onClick={() => window.print()}
      disabled={!examsQuery.data}
    >
      <Printer size={15} strokeWidth={1.5} aria-hidden="true" />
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

      {deptsQuery.isLoading && (
        <div className="card">
          <p style={{ color: "var(--text-muted)", margin: 0 }}>
            Loading published exam schedules…
          </p>
        </div>
      )}

      {isUnpublished404 && (
        <EmptyState
          testId="public-exam-empty-state"
          icon={<CalendarOff size={18} strokeWidth={1.5} />}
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

      {!deptsQuery.isLoading && departments.length > 0 && (
        <>
          <section className="public-picker-bar no-print" aria-label="Department and Section Picker">
            <div className="public-picker-fields">
              <div className="field">
                <label htmlFor="public-exam-department">Department</label>
                <select
                  id="public-exam-department"
                  className="select"
                  value={selectedDeptCode}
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
                  onChange={(e) => setSelectedSectionCode(e.target.value)}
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
                      onClick={() => setSelectedSectionCode(s.code)}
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
                        · Published{" "}
                        {new Intl.DateTimeFormat(undefined, {
                          year: "numeric",
                          month: "short",
                          day: "numeric",
                        }).format(new Date(examsQuery.data.published_at))}
                      </>
                    )}
                  </p>
                </div>
                <span className="badge badge-success no-print">
                  <span className="status-dot" />
                  Published
                </span>
              </div>

              {examsQuery.data.exams.length === 0 ? (
                <EmptyState
                  icon={<CalendarOff size={18} strokeWidth={1.5} />}
                  title="No exams listed for this section"
                  description="No examination sessions are scheduled for this section in the published term."
                />
              ) : (
                <>
                  {/* Desktop & Print Table */}
                  <div className="public-desktop-grid">
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th style={{ width: 150 }}>Date (EC)</th>
                            <th style={{ width: 105 }}>Day</th>
                            <th style={{ width: 110 }}>Time</th>
                            <th style={{ width: 120 }}>Course Code</th>
                            <th>Course Title</th>
                            <th style={{ width: 120 }}>Room</th>
                          </tr>
                        </thead>
                        <tbody>
                          {examsQuery.data.exams.map((row, idx) => (
                            <tr key={`${row.course_code}-${row.date}-${idx}`}>
                              <td>
                                <strong>{row.date_display}</strong>
                                {row.date !== row.date_display && (
                                  <div
                                    className="mono"
                                    style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}
                                  >
                                    {row.date}
                                  </div>
                                )}
                              </td>
                              <td>{row.weekday || "—"}</td>
                              <td className="mono">{row.time}</td>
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

                  {/* Mobile Card Agenda */}
                  <div className="public-mobile-agenda" data-testid="public-exam-mobile-agenda">
                    <div className="stack" style={{ gap: 10 }}>
                      {examsQuery.data.exams.map((row, idx) => (
                        <article
                          key={`mob-${row.course_code}-${row.date}-${idx}`}
                          style={{
                            border: "1px solid var(--border)",
                            borderRadius: "var(--radius-md)",
                            padding: "12px 14px",
                            background: "var(--bg-subtle)",
                          }}
                        >
                          <div
                            className="row"
                            style={{ justifyContent: "space-between", marginBottom: 6 }}
                          >
                            <span style={{ fontSize: "0.8125rem", fontWeight: 600 }}>
                              {row.date_display}
                              {row.weekday ? ` (${row.weekday})` : ""}
                            </span>
                            <span className="badge badge-neutral mono">{row.room}</span>
                          </div>
                          <div style={{ fontWeight: 600, fontSize: "0.9375rem", marginBottom: 4 }}>
                            {row.course_title}
                          </div>
                          <div
                            className="row"
                            style={{
                              justifyContent: "space-between",
                              fontSize: "0.8125rem",
                              color: "var(--text-secondary)",
                            }}
                          >
                            <span className="mono">{row.course_code}</span>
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
