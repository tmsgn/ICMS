import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  BedDouble,
  Calendar,
  ClipboardList,
  GraduationCap,
  UtensilsCrossed,
} from "lucide-react";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { PublicLayout } from "../components/PublicLayout";
import { useDocumentTitle } from "../components/ui";

type ScheduleMode = "class" | "exam";

export function LandingPage() {
  useDocumentTitle("Campus Schedule Portal");

  const { user } = useAuth();
  const navigate = useNavigate();

  const [mode, setMode] = useState<ScheduleMode>("class");
  const [selectedFaculty, setSelectedFaculty] = useState<string>("");
  const [selectedDept, setSelectedDept] = useState<string>("");
  const [selectedSection, setSelectedSection] = useState<string>("");

  const facultiesQuery = useQuery({
    queryKey: ["public", "landing", mode, "faculties"],
    queryFn: () =>
      mode === "class" ? api.listPublicFaculties() : api.listPublicExamFaculties(),
    retry: false,
  });

  const faculties = facultiesQuery.data ?? [];
  const hasFaculties = faculties.length > 0;
  const effectiveFaculty = hasFaculties
    ? faculties.some((f) => f.code === selectedFaculty)
      ? selectedFaculty
      : faculties[0].code
    : undefined;

  useEffect(() => {
    if (faculties.length === 0) return;
    if (!selectedFaculty || !faculties.some((f) => f.code === selectedFaculty)) {
      setSelectedFaculty(faculties[0].code);
      setSelectedDept("");
      setSelectedSection("");
    }
  }, [faculties, selectedFaculty]);

  const isFaculties404 =
    facultiesQuery.isError &&
    facultiesQuery.error instanceof ApiError &&
    facultiesQuery.error.status === 404;

  const deptsEnabled =
    isFaculties404 ||
    (facultiesQuery.isSuccess && (!hasFaculties || Boolean(effectiveFaculty)));

  const deptsQuery = useQuery({
    queryKey: ["public", "landing", mode, "departments", effectiveFaculty ?? null],
    queryFn: () =>
      mode === "class"
        ? api.listPublicDepartments(effectiveFaculty)
        : api.listPublicExamDepartments(effectiveFaculty),
    enabled: deptsEnabled,
    retry: false,
  });

  const departments = deptsQuery.data ?? [];
  const activeDept = departments.find((d) => d.code === selectedDept) ?? departments[0] ?? null;
  const sections = activeDept?.sections ?? [];

  useEffect(() => {
    if (departments.length === 0) return;
    if (!selectedDept || !departments.some((d) => d.code === selectedDept)) {
      const first = departments[0];
      setSelectedDept(first.code);
      setSelectedSection(first.sections[0]?.code ?? "");
    }
  }, [departments, selectedDept]);

  useEffect(() => {
    if (!activeDept) return;
    if (
      activeDept.sections.length > 0 &&
      !activeDept.sections.some((s) => s.code === selectedSection)
    ) {
      setSelectedSection(activeDept.sections[0].code);
    }
  }, [activeDept, selectedSection]);

  const handleModeChange = (nextMode: ScheduleMode) => {
    if (nextMode === mode) return;
    setMode(nextMode);
    setSelectedFaculty("");
    setSelectedDept("");
    setSelectedSection("");
  };

  const handleFinderSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const params = new URLSearchParams();
    if (effectiveFaculty) params.set("faculty", effectiveFaculty);
    if (activeDept?.code) params.set("dept", activeDept.code);
    const sectionCode =
      sections.find((s) => s.code === selectedSection)?.code ?? sections[0]?.code ?? "";
    if (sectionCode) params.set("section", sectionCode);
    const basePath = mode === "class" ? "/timetable" : "/exams";
    const qs = params.toString();
    navigate(qs ? `${basePath}?${qs}` : basePath);
  };

  const isLoadingFinder = facultiesQuery.isLoading || (deptsEnabled && deptsQuery.isLoading);
  const hasPublishedSchedule = !isLoadingFinder && departments.length > 0 && sections.length > 0;
  const staffDestination = user
    ? user.role === "admin" || user.role === "timetable_officer"
      ? "/staff/timetable/terms"
      : "/staff/home"
    : "/login";

  return (
    <PublicLayout>
      <section className="portal-hero" aria-labelledby="landing-hero-title">
        <div className="portal-hero-copy">
          <h1 id="landing-hero-title" className="hero-title">
            Official class timetables and campus operations
          </h1>

          <p className="hero-lead">
            Look up published Bahir Dar University class schedules and examination halls by
            faculty, department, and section in Ethiopian local time—no student account required.
          </p>

          <div className="hero-actions">
            <Link to="/timetable" className="btn btn-lg btn-primary">
              <Calendar size={18} strokeWidth={1.6} aria-hidden="true" />
              <span>View Published Timetable</span>
            </Link>
            <Link to="/exams" className="btn btn-lg">
              <GraduationCap size={18} strokeWidth={1.6} aria-hidden="true" />
              <span>View Exam Schedule</span>
            </Link>
          </div>
        </div>

        <aside className="finder-card" aria-labelledby="schedule-finder-title">
          <div className="finder-card-header">
            <div>
              <h2 id="schedule-finder-title" className="finder-card-title">
                Find Your Schedule
              </h2>
              <p className="finder-card-sub">
                Open your section&rsquo;s published class or exam schedule directly
              </p>
            </div>
            {hasPublishedSchedule && (
              <span className="badge badge-success">
                <span className="status-dot" aria-hidden="true" />
                Published
              </span>
            )}
          </div>

          <div className="finder-card-body">
            <div className="finder-tabs" role="tablist" aria-label="Schedule type">
              <button
                type="button"
                role="tab"
                aria-selected={mode === "class"}
                className="tab-btn"
                onClick={() => handleModeChange("class")}
              >
                Class Timetable
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "exam"}
                className="tab-btn"
                onClick={() => handleModeChange("exam")}
              >
                Exam Schedule
              </button>
            </div>

            {isLoadingFinder ? (
              <p
                style={{
                  margin: "8px 0 4px",
                  color: "var(--text-muted)",
                  fontSize: "0.9375rem",
                }}
              >
                Loading published {mode === "class" ? "class timetables" : "exam schedules"}…
              </p>
            ) : hasPublishedSchedule ? (
              <form onSubmit={handleFinderSubmit} className="finder-fields">
                {hasFaculties && (
                  <div className="field">
                    <label htmlFor="finder-faculty">Faculty</label>
                    <select
                      id="finder-faculty"
                      className="select"
                      value={effectiveFaculty ?? ""}
                      onChange={(e) => {
                        setSelectedFaculty(e.target.value);
                        setSelectedDept("");
                        setSelectedSection("");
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
                  <label htmlFor="finder-department">Department</label>
                  <select
                    id="finder-department"
                    className="select"
                    value={activeDept?.code ?? ""}
                    onChange={(e) => {
                      const code = e.target.value;
                      setSelectedDept(code);
                      const dept = departments.find((d) => d.code === code);
                      setSelectedSection(dept?.sections[0]?.code ?? "");
                    }}
                  >
                    {departments.map((d) => (
                      <option key={d.code} value={d.code}>
                        {d.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field">
                  <label htmlFor="finder-section">Section</label>
                  <select
                    id="finder-section"
                    className="select"
                    value={selectedSection || sections[0]?.code || ""}
                    onChange={(e) => setSelectedSection(e.target.value)}
                  >
                    {sections.map((s) => (
                      <option key={s.code} value={s.code}>
                        {s.display_name} — Year {s.year} ({s.program})
                      </option>
                    ))}
                  </select>
                </div>

                <button type="submit" className="btn btn-primary finder-submit">
                  <span>
                    {mode === "class" ? "Open Class Timetable" : "Open Exam Schedule"}
                  </span>
                  <ArrowRight size={16} strokeWidth={1.6} aria-hidden="true" />
                </button>
              </form>
            ) : (
              <div className="stack" style={{ gap: 12 }}>
                <p
                  style={{
                    margin: 0,
                    color: "var(--text-secondary)",
                    fontSize: "0.9375rem",
                    lineHeight: 1.55,
                  }}
                >
                  {mode === "class"
                    ? "No published class timetable is currently available. Check the timetable page once your faculty office releases the term schedule."
                    : "No published exam schedule is currently available. Check the exam schedule page once your faculty office releases examination dates."}
                </p>
                <Link
                  to={mode === "class" ? "/timetable" : "/exams"}
                  className="btn finder-submit"
                >
                  <span>
                    {mode === "class" ? "Open Class Timetable Page" : "Open Exam Schedule Page"}
                  </span>
                  <ArrowRight size={16} strokeWidth={1.6} aria-hidden="true" />
                </Link>
              </div>
            )}
          </div>
        </aside>
      </section>

      <section className="office-directory" aria-labelledby="campus-directory-title">
        <div className="office-directory-head">
          <h2 id="campus-directory-title" className="office-directory-title">
            Schedule Directory &amp; Campus Offices
          </h2>
          <span className="mono" style={{ fontSize: "0.8125rem", color: "var(--text-muted)" }}>
            Bahir Dar University · ICMS
          </span>
        </div>

        <div className="office-directory-grid">
          <div className="office-list" aria-label="Published schedule services">
            <div className="office-row">
              <div className="office-row-main">
                <Calendar size={18} strokeWidth={1.6} className="office-row-icon" aria-hidden="true" />
                <div>
                  <div className="office-row-title">Class Timetables</div>
                  <p className="office-row-desc">
                    Weekly 10-period Ethiopian-clock grids and mobile day agendas for published
                    sections.
                  </p>
                </div>
              </div>
              <div className="office-row-meta">
                <Link to="/timetable" className="btn btn-sm">
                  Open
                </Link>
              </div>
            </div>

            <div className="office-row">
              <div className="office-row-main">
                <GraduationCap
                  size={18}
                  strokeWidth={1.6}
                  className="office-row-icon"
                  aria-hidden="true"
                />
                <div>
                  <div className="office-row-title">Exam Schedules</div>
                  <p className="office-row-desc">
                    Section examination dates in the Ethiopian calendar, time bands, and assigned
                    halls.
                  </p>
                </div>
              </div>
              <div className="office-row-meta">
                <Link to="/exams" className="btn btn-sm">
                  Open
                </Link>
              </div>
            </div>

            <div className="office-row">
              <div className="office-row-main">
                <ClipboardList
                  size={18}
                  strokeWidth={1.6}
                  className="office-row-icon"
                  aria-hidden="true"
                />
                <div>
                  <div className="office-row-title">Timetable Officer Portal</div>
                  <p className="office-row-desc">
                    Staff workspace for workbook imports, constraint validation, manual review, and
                    publication.
                  </p>
                </div>
              </div>
              <div className="office-row-meta">
                <Link to={staffDestination} className="btn btn-sm">
                  {user ? "Open Portal" : "Staff Sign In"}
                </Link>
              </div>
            </div>
          </div>

          <div className="office-list" aria-label="Campus office modules">
            <div className="office-row">
              <div className="office-row-main">
                <ClipboardList
                  size={18}
                  strokeWidth={1.6}
                  className="office-row-icon"
                  aria-hidden="true"
                />
                <div>
                  <div className="office-row-title">Timetable &amp; Exam Office</div>
                  <p className="office-row-desc">
                    Class and examination scheduling across participating faculties.
                  </p>
                </div>
              </div>
              <div className="office-row-meta">
                <span className="badge badge-success">
                  <span className="status-dot" aria-hidden="true" />
                  Active
                </span>
              </div>
            </div>

            <div className="office-row office-row-muted">
              <div className="office-row-main">
                <BedDouble
                  size={18}
                  strokeWidth={1.6}
                  className="office-row-icon"
                  aria-hidden="true"
                />
                <div>
                  <div className="office-row-title">Dormitory Allocation</div>
                  <p className="office-row-desc">
                    Student block, room, and bed allocation and portal export.
                  </p>
                </div>
              </div>
              <div className="office-row-meta">
                <span className="badge badge-neutral">Upcoming</span>
              </div>
            </div>

            <div className="office-row office-row-muted">
              <div className="office-row-main">
                <UtensilsCrossed
                  size={18}
                  strokeWidth={1.6}
                  className="office-row-icon"
                  aria-hidden="true"
                />
                <div>
                  <div className="office-row-title">Cafeteria Gate Check-In</div>
                  <p className="office-row-desc">
                    Entrance ID check-in verification for university dining halls.
                  </p>
                </div>
              </div>
              <div className="office-row-meta">
                <span className="badge badge-neutral">Upcoming</span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
