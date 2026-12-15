import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { BduPublicGrid } from "../components/BduGrid";

export function PublicTimetablePage() {
  const { theme, toggleTheme, user } = useAuth();
  const [selectedDeptCode, setSelectedDeptCode] = useState<string>("");
  const [selectedSectionCode, setSelectedSectionCode] = useState<string>("");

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

  return (
    <div style={{ minHeight: "100vh", background: "var(--bg)" }}>
      <header className="topbar no-print" style={{ flexWrap: "wrap" }}>
        <div>
          <strong style={{ fontSize: "1.05rem" }}>Bahir Dar University — ICMS</strong>
          <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
            Public Class Timetable (Published Only)
          </div>
        </div>
        <div className="topbar-right" style={{ flexWrap: "wrap" }}>
          <button type="button" className="btn btn-sm" onClick={toggleTheme}>
            {theme === "dark" ? "Light Mode" : "Dark Mode"}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => window.print()}
            disabled={!sectionQuery.data}
          >
            Print
          </button>
          {user ? (
            <Link to="/staff/home" className="btn btn-sm btn-primary">
              Staff Dashboard
            </Link>
          ) : (
            <Link to="/login" className="btn btn-sm btn-primary">
              Staff Sign In
            </Link>
          )}
        </div>
      </header>

      <main className="content">
        <div className="no-print" style={{ marginBottom: 16 }}>
          <h1 className="page-title">Published Class Timetable</h1>
          <p className="page-subtitle">
            Select your department and section to view the official published schedule. No student
            login is required.
          </p>
        </div>

        {deptsQuery.isLoading && (
          <div className="card">
            <p style={{ color: "var(--text-muted)", margin: 0 }}>
              Loading published departments...
            </p>
          </div>
        )}

        {isUnpublished404 && (
          <div className="card" data-testid="public-empty-state">
            <h2 className="card-title" style={{ marginBottom: 8 }}>
              No Published Timetable Yet
            </h2>
            <p style={{ color: "var(--text-muted)", margin: 0 }}>
              The timetable office has not published a schedule for the current term yet. Please
              check back later.
            </p>
          </div>
        )}

        {deptsQuery.isError && !isUnpublished404 && (
          <div className="alert alert-error" role="alert">
            Could not load published timetable data. Please try again later.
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
                        {d.name} ({d.sections.length} sections)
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
                Could not load timetable for the selected section.
              </div>
            )}

            {sectionQuery.data && (
              <section className="card" data-testid="public-timetable-card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">
                      {sectionQuery.data.department.name} — {sectionQuery.data.section.display_name}
                    </h2>
                    <div style={{ fontSize: "0.84rem", color: "var(--text-muted)" }}>
                      {sectionQuery.data.term_name} · {sectionQuery.data.section.program} · Year{" "}
                      {sectionQuery.data.section.year}
                      {sectionQuery.data.published_at && (
                        <>
                          {" "}
                          · Published{" "}
                          {new Date(sectionQuery.data.published_at).toLocaleDateString()}
                        </>
                      )}
                    </div>
                  </div>
                  <span className="badge badge-success no-print">Published</span>
                </div>

                <BduPublicGrid timetable={sectionQuery.data} />
              </section>
            )}
          </>
        )}
      </main>
    </div>
  );
}
