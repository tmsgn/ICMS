import React, { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarOff, Columns3, List, Printer } from "lucide-react";
import { api, ApiError } from "../api/client";
import { BduPublicDayAgenda, BduPublicGrid } from "../components/BduGrid";
import { PublicLayout } from "../components/PublicLayout";
import { EmptyState, useDocumentTitle } from "../components/ui";
import { formatLocalDate } from "../utils/datetime";

export function PublicTimetablePage() {
  useDocumentTitle("Published Class Timetable");

  const [selectedFacultyCode, setSelectedFacultyCode] = useState<string>("");
  const [selectedDeptCode, setSelectedDeptCode] = useState<string>("");
  const [selectedSectionCode, setSelectedSectionCode] = useState<string>("");
  const [forceWeekOnMobile, setForceWeekOnMobile] = useState(false);

  const facultiesQuery = useQuery({
    queryKey: ["public", "timetable", "faculties"],
    queryFn: () => api.listPublicFaculties(),
    retry: false,
  });

  const faculties = facultiesQuery.data ?? [];
  const hasFaculties = faculties.length > 0;
  const effectiveFacultyCode = hasFaculties
    ? faculties.some((f) => f.code === selectedFacultyCode)
      ? selectedFacultyCode
      : faculties[0].code
    : undefined;

  useEffect(() => {
    if (faculties.length === 0) return;
    if (!selectedFacultyCode || !faculties.some((f) => f.code === selectedFacultyCode)) {
      setSelectedFacultyCode(faculties[0].code);
      setSelectedDeptCode("");
      setSelectedSectionCode("");
    }
  }, [faculties, selectedFacultyCode]);

  const deptsEnabled =
    facultiesQuery.isError || (facultiesQuery.isSuccess && (!hasFaculties || Boolean(effectiveFacultyCode)));

  const deptsQuery = useQuery({
    queryKey: ["public", "timetable", "departments", effectiveFacultyCode ?? null],
    queryFn: () => api.listPublicDepartments(effectiveFacultyCode),
    enabled: deptsEnabled,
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
    queryKey: [
      "public",
      "timetable",
      "section",
      effectiveFacultyCode ?? null,
      selectedDeptCode,
      selectedSectionCode,
    ],
    queryFn: () =>
      api.getPublicSectionTimetable(selectedDeptCode, selectedSectionCode, effectiveFacultyCode),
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

  const printAction = (
    <button
      type="button"
      className="btn btn-sm"
      onClick={() => window.print()}
      disabled={!sectionQuery.data}
    >
      <Printer size={15} strokeWidth={1.5} aria-hidden="true" />
      <span>Print</span>
    </button>
  );

  return (
    <PublicLayout headerActions={printAction}>
      <div className="page-header no-print">
        <div>
          <h1 className="page-title">Published Class Timetable</h1>
          <p className="page-subtitle">
            Official weekly class schedules in Ethiopian local time
          </p>
        </div>
      </div>

      {isLoadingList && (
        <div className="card">
          <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading published departments…</p>
        </div>
      )}

      {(isUnpublished404 || isEmptyPublished) && (
        <EmptyState
          testId="public-empty-state"
          icon={<CalendarOff size={18} strokeWidth={1.5} />}
          title="No published timetable yet"
          description="The timetable office has not published a class schedule for the current term yet. Check back once the schedule is released."
        />
      )}

      {deptsQuery.isError && !isUnpublished404 && (
        <div className="alert alert-error" role="alert">
          <div className="alert-body">
            Unable to load published timetable data right now. Try again shortly.
          </div>
        </div>
      )}

      {!isLoadingList && (hasFaculties || departments.length > 0) && (
        <>
          <section
            className="public-picker-bar no-print"
            aria-label={hasFaculties ? "Faculty, Department, and Section Picker" : "Department and Section Picker"}
          >
            <div className="public-picker-fields">
              {hasFaculties && (
                <div className="field">
                  <label htmlFor="public-faculty">Faculty</label>
                  <select
                    id="public-faculty"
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
                <label htmlFor="public-department">Department</label>
                <select
                  id="public-department"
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
                <label htmlFor="public-section">Section</label>
                <select
                  id="public-section"
                  className="select"
                  value={selectedSectionCode}
                  disabled={sections.length === 0}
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

          {sectionQuery.isLoading && (
            <div className="card">
              <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading section timetable…</p>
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
                    {sectionQuery.data.faculty?.name && (
                      <span>{sectionQuery.data.faculty.name} · </span>
                    )}
                    {sectionQuery.data.department.name} — {sectionQuery.data.section.display_name}
                  </h2>
                  <p className="card-desc">
                    {sectionQuery.data.term_name} · {sectionQuery.data.section.program} · Year{" "}
                    {sectionQuery.data.section.year}
                    {sectionQuery.data.published_at && (
                      <>
                        {" "}
                        · Published {formatLocalDate(sectionQuery.data.published_at)}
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
                    {forceWeekOnMobile ? (
                      <List size={15} strokeWidth={1.5} aria-hidden="true" />
                    ) : (
                      <Columns3 size={15} strokeWidth={1.5} aria-hidden="true" />
                    )}
                    <span>{forceWeekOnMobile ? "Day view" : "Week grid"}</span>
                  </button>
                </div>
              </div>

              <div className="public-desktop-grid">
                <BduPublicGrid timetable={sectionQuery.data} />
              </div>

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
