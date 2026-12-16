import React from "react";
import { Link } from "react-router-dom";
import { ArrowRight, CalendarDays, Lock, ShieldAlert } from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { useDocumentTitle } from "../components/ui";

export function UnauthorizedPage() {
  useDocumentTitle("Session Required");
  return (
    <div className="auth-main" style={{ minHeight: "100vh" }}>
      <div className="auth-card">
        <div className="row" style={{ gap: 8, marginBottom: 8, color: "var(--warning)" }}>
          <Lock size={20} />
          <h1 style={{ margin: 0, fontSize: "1.2rem" }}>401 — Sign in required</h1>
        </div>
        <p style={{ color: "var(--text-muted)", marginBottom: 18 }}>
          Your staff session is missing or has expired. Please sign in to continue.
        </p>
        <Link to="/login" className="btn btn-primary">
          Go to Sign In
        </Link>
      </div>
    </div>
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
    <div className="card" style={{ maxWidth: 560, margin: "32px auto" }}>
      <div className="row" style={{ gap: 8, marginBottom: 8, color: "var(--danger)" }}>
        <ShieldAlert size={20} />
        <h1 style={{ margin: 0, fontSize: "1.2rem" }}>403 — Access denied</h1>
      </div>
      <p style={{ color: "var(--text-secondary)", marginTop: 0 }}>
        Your role ({roleLabel}) does not have permission to access this module.
        {roles && roles.length > 0 && <> Allowed roles: {roles.join(", ")}.</>}
      </p>
      <div className="row">
        <Link to="/staff/home" className="btn btn-primary btn-sm">
          Return to Dashboard
        </Link>
        <Link to="/timetable" className="btn btn-sm">
          Public Timetable
        </Link>
      </div>
    </div>
  );
}

export function StaffHomePage() {
  useDocumentTitle("Staff Overview");
  const { user } = useAuth();
  const canTimetable = user?.role === "admin" || user?.role === "timetable_officer";

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Welcome to ICMS</h1>
          <p className="page-subtitle">
            Signed in as <strong>{user?.username}</strong>. Use the sidebar to open your assigned
            office workspace.
          </p>
        </div>
      </div>

      <div className="info-strip">
        {canTimetable ? (
          <div className="card" style={{ marginBottom: 0 }}>
            <div className="card-header">
              <h2 className="card-title">Timetable &amp; Exam Scheduling</h2>
              <span className="badge badge-success">Active</span>
            </div>
            <p className="card-desc" style={{ marginBottom: 14 }}>
              Manage academic terms, import Excel workbooks, generate schedules, review clashes, and
              publish to students.
            </p>
            <div className="row">
              <Link to="/staff/timetable/terms" className="btn btn-primary btn-sm">
                Terms &amp; Imports
                <ArrowRight size={14} />
              </Link>
              <Link to="/staff/timetable/generate" className="btn btn-sm">
                Generate &amp; Versions
              </Link>
            </div>
          </div>
        ) : (
          <div className="card" style={{ marginBottom: 0 }}>
            <div className="card-header">
              <h2 className="card-title">Assigned Office Workspace</h2>
              <span className="badge badge-neutral">Coming soon</span>
            </div>
            <p className="card-desc" style={{ marginBottom: 0 }}>
              Dormitory Allocation and Cafeteria Gate Check-In modules are currently under
              development. You can still view official published class schedules on the public
              timetable page.
            </p>
          </div>
        )}

        <div className="card" style={{ marginBottom: 0 }}>
          <div className="card-header">
            <h2 className="card-title">Public Class Timetable</h2>
            <span className="badge badge-primary">Public view</span>
          </div>
          <p className="card-desc" style={{ marginBottom: 14 }}>
            Inspect what students see on the unauthenticated public timetable page.
          </p>
          <Link to="/timetable" className="btn btn-sm">
            <CalendarDays size={14} />
            Open Public Timetable
          </Link>
        </div>
      </div>
    </div>
  );
}
