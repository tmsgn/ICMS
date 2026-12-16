import React, { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarOff, Columns3, List, Printer } from "lucide-react";
import { api, ApiError } from "../api/client";
import { BduPublicDayAgenda, BduPublicGrid } from "../components/BduGrid";
import { PublicLayout } from "../components/PublicLayout";
import { EmptyState, useDocumentTitle } from "../components/ui";

export function PublicTimetablePage() {
  useDocumentTitle("Published Class Timetable");

  const [selectedDeptCode, setSelectedDeptCode] = useState<string>("");
  const [selectedSectionCode, setSelectedSectionCode] = useState<string>("");
  const [forceWeekOnMobile, setForceWeekOnMobile] = useState(false);

  const deptsQuery = useQuery({
    queryKey: ["public", "timetable", "departments"],
    queryFn: () => api.listPublicDepartments(),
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

  const sectionQuery = useQuery({
    queryKey: ["public", "timetable", "section", selectedDeptCode, selectedSectionCode],
    queryFn: () => api.getPublicSectionTimetable(selectedDeptCode, selectedSectionCode),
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
      disabled={!sectionQuery.data}
    >
      <Printer size={14} />
      Print
    </button>
  );

  return (
    <PublicLayout headerActions={printAction}>
      <div className="page-header no-print">
        <div>
          <h1 className="page-title">Published Class Timetable</h1>
          <p className="page-subtitle">
            Choose your department and section to view the official published schedule. Times are
            shown in Ethiopian local time.
          </p>
        </div>
      </div>

      {deptsQuery.isLoading && (
        <div className="card">
          <p style={{ color: "var(--text-muted)", margin: 0 }}>
            Loading published departments...
          </p>
        </div>
      )}

      {isUnpublished404 && (
        <EmptyState
          testId="public-empty-state"
          icon={<CalendarOff size={20} />}
          title="No published timetable yet"
          description="The timetable office has not published a class schedule for the current term yet. Check back once the schedule is released."
        />
      )}

      {deptsQuery.isError && !isUnpublished404 && (
        <div className="alert alert-error" role="alert">
          <div className="alert-body">
            Unable to load published timetable data right now. Please try again shortly.
          </div>
        </div>
      )}

      {!deptsQuery.isLoading && departments.length > 0 && (
        <>
          <section className="card no-print" aria-label="Department and Section Picker">
            <div className="form-grid">
              <div className="field">
                <label htmlFor="public-department">Department</label>
                <select
                  id="public-department"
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
                <label htmlFor="public-section">Section</label>
                <select
                  id="public-section"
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
          </section>

          {sectionQuery.isLoading && (
            <div className="card">
              <p style={{ color: "var(--text-muted)", margin: 0 }}>
                Loading section timetable...
              </p>
            </div>
          )}

          {sectionQuery.isError && (
            <div className="alert alert-error" role="alert">
              <div className="alert-body">
                Could not load the timetable for the selected section.
              </div>
            </div>
          )}

          {sectionQuery.data && (
            <section
              className={`card ${forceWeekOnMobile ? "public-force-week" : ""}`}
              data-testid="public-timetable-card"
            >
              <div className="card-header">
                <div>
                  <h2 className="card-title">
                    {sectionQuery.data.department.name} — {sectionQuery.data.section.display_name}
                  </h2>
                  <p className="card-desc">
                    {sectionQuery.data.term_name} · {sectionQuery.data.section.program} · Year{" "}
                    {sectionQuery.data.section.year}
                    {sectionQuery.data.published_at && (
                      <>
                        {" "}
                        · Published{" "}
                        {new Date(sectionQuery.data.published_at).toLocaleDateString()}
                      </>
                    )}
                  </p>
                </div>

                <div className="row no-print">
                  <span className="badge badge-success">
                    <span className="status-dot" />
                    Published
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm mobile-only-inline"
                    onClick={() => setForceWeekOnMobile((v) => !v)}
                    aria-label={forceWeekOnMobile ? "Switch to day view" : "Switch to week grid"}
                  >
                    {forceWeekOnMobile ? <List size={14} /> : <Columns3 size={14} />}
                    <span>{forceWeekOnMobile ? "Day view" : "Week grid"}</span>
                  </button>
                </div>
              </div>

              {/* Desktop BDU grid (also shown in print or when user toggles Week grid on phone) */}
              <div className="public-desktop-grid">
                <BduPublicGrid timetable={sectionQuery.data} />
              </div>

              {/* Mobile day-by-day agenda view (default <= 720px) */}
              <div className="public-mobile-agenda">
                <BduPublicDayAgenda timetable={sectionQuery.data} />
              </div>
            </section>
          )}
        </>
      )}
    </PublicLayout>
  );
}
