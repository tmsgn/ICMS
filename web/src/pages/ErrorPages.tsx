import React from "react";
import { Link } from "react-router-dom";
import { CalendarDays, GraduationCap, Lock, ShieldAlert } from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { useDocumentTitle } from "../components/ui";

export function UnauthorizedPage() {
  useDocumentTitle("Session Required");
  return (
    <main className="error-shell">
      <section className="error-card" aria-labelledby="unauth-title">
        <div className="error-code" aria-hidden="true">
          401
        </div>
        <div className="row" style={{ gap: 8, marginBottom: 8, color: "var(--warning)" }}>
          <Lock size={20} strokeWidth={1.6} aria-hidden="true" />
          <h1 id="unauth-title" className="error-title" style={{ margin: 0 }}>
            401 — Sign in required
          </h1>
        </div>
        <p className="error-desc">
          Your staff session is missing or has expired. Sign in again to access your office
          workspace.
        </p>
        <div className="row">
          <Link to="/login" className="btn btn-primary">
            Go to Sign In
          </Link>
          <Link to="/timetable" className="btn">
            Public Timetable
          </Link>
        </div>
      </section>
    </main>
  );
}

export function ForbiddenPage({
  allowedRoles,
  requiredRoles,
  currentRole,
}: {
  allowedRoles?: string[];
  requiredRoles?: string[];
  currentRole?: string;
}) {
  useDocumentTitle("Access Denied");
  const { user } = useAuth();
  const roles = requiredRoles ?? allowedRoles;
  const roleLabel = currentRole ?? user?.role ?? "unknown";

  return (
    <div className="error-shell" style={{ minHeight: "calc(100vh - 140px)" }}>
      <section className="error-card" aria-labelledby="forbidden-title">
        <div className="error-code" aria-hidden="true">
          403
        </div>
        <div className="row" style={{ gap: 8, marginBottom: 8, color: "var(--danger)" }}>
          <ShieldAlert size={20} strokeWidth={1.6} aria-hidden="true" />
          <h1 id="forbidden-title" className="error-title" style={{ margin: 0 }}>
            403 — Access denied
          </h1>
        </div>
        <p className="error-desc">
          Your role ({roleLabel}) does not have permission to access this module.
          {roles && roles.length > 0 && <> Allowed roles: {roles.join(", ")}.</>}
        </p>
        <div className="row">
          <Link to="/staff/home" className="btn btn-primary">
            Return to Overview
          </Link>
          <Link to="/timetable" className="btn">
            Public Timetable
          </Link>
        </div>
      </section>
    </div>
  );
}

export function StaffHomePage() {
  useDocumentTitle("Staff Operations");
  const { user } = useAuth();
  const canTimetable = user?.role === "admin" || user?.role === "timetable_officer";

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Staff Operations</h1>
          <p className="page-subtitle">
            Signed in as <strong translate="no">{user?.username}</strong>. Select an active office
            workspace from the sidebar or below.
          </p>
        </div>
      </div>

      <div className="info-strip">
        {canTimetable ? (
          <section className="card" style={{ marginBottom: 0 }}>
            <div className="card-header">
              <h2 className="card-title">Timetable &amp; Exam Scheduling</h2>
              <span className="badge badge-success">
                <span className="status-dot" aria-hidden="true" />
                Active
              </span>
            </div>
            <p className="card-desc" style={{ marginBottom: 18 }}>
              Manage academic terms, import Excel workbooks, generate clash-free class and exam
              schedules, review versions, and publish to students.
            </p>
            <div className="row">
              <Link to="/staff/timetable/terms" className="btn btn-primary btn-sm">
                Terms &amp; Imports
              </Link>
              <Link to="/staff/timetable/generate" className="btn btn-sm">
                Generate &amp; Versions
              </Link>
              <Link to="/staff/timetable/exams" className="btn btn-sm">
                Exam Schedule
              </Link>
            </div>
          </section>
        ) : (
          <section className="card" style={{ marginBottom: 0 }}>
            <div className="card-header">
              <h2 className="card-title">Assigned Office Workspace</h2>
              <span className="badge badge-neutral">Upcoming</span>
            </div>
            <p className="card-desc" style={{ marginBottom: 0 }}>
              Dormitory Allocation and Cafeteria Gate Check-In modules are under development. You
              can inspect official published schedules on the public student pages.
            </p>
          </section>
        )}

        <section className="card" style={{ marginBottom: 0 }}>
          <div className="card-header">
            <h2 className="card-title">Public Student Schedules</h2>
            <span className="badge badge-primary">Public view</span>
          </div>
          <p className="card-desc" style={{ marginBottom: 18 }}>
            Review the read-only class timetable and examination schedules published to students
            across desktop and mobile.
          </p>
          <div className="row">
            <Link to="/timetable" className="btn btn-sm">
              <CalendarDays size={15} strokeWidth={1.6} aria-hidden="true" />
              <span>Open Public Timetable</span>
            </Link>
            <Link to="/exams" className="btn btn-sm">
              <GraduationCap size={15} strokeWidth={1.6} aria-hidden="true" />
              <span>Open Exam Schedule</span>
            </Link>
          </div>
        </section>
      </div>
    </div>
  );
}
