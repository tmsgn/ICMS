import React from "react";
import { Link } from "react-router-dom";
import { CalendarDays, Lock, ShieldAlert } from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { useDocumentTitle } from "../components/ui";

export function UnauthorizedPage() {
  useDocumentTitle("Session Required");
  return (
    <div className="auth-main" style={{ minHeight: "100vh" }}>
      <div className="auth-card card">
        <div className="row" style={{ gap: 8, marginBottom: 8, color: "var(--warning)" }}>
          <Lock size={18} strokeWidth={1.5} aria-hidden="true" />
          <h1 style={{ margin: 0, fontSize: "1.125rem", fontWeight: 600 }}>
            401 — Sign in required
          </h1>
        </div>
        <p style={{ color: "var(--text-secondary)", margin: "0 0 20px", fontSize: "0.875rem" }}>
          Your staff session is missing or has expired. Sign in to continue.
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
        <ShieldAlert size={18} strokeWidth={1.5} aria-hidden="true" />
        <h1 style={{ margin: 0, fontSize: "1.125rem", fontWeight: 600 }}>403 — Access denied</h1>
      </div>
      <p style={{ color: "var(--text-secondary)", margin: "0 0 20px", fontSize: "0.875rem" }}>
        Your role ({roleLabel}) does not have permission to access this module.
        {roles && roles.length > 0 && <> Allowed roles: {roles.join(", ")}.</>}
      </p>
      <div className="row">
        <Link to="/staff/home" className="btn btn-primary btn-sm">
          Return to Overview
        </Link>
        <Link to="/timetable" className="btn btn-sm">
          Public Timetable
        </Link>
      </div>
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
          <div className="card" style={{ marginBottom: 0 }}>
            <div className="card-header">
              <h2 className="card-title">Timetable &amp; Exam Scheduling</h2>
              <span className="badge badge-success">
                <span className="status-dot" />
                Active
              </span>
            </div>
            <p className="card-desc" style={{ marginBottom: 16 }}>
              Manage academic terms, import Excel workbooks, generate clash-free schedules, adjust
              sessions, and publish to students.
            </p>
            <div className="row">
              <Link to="/staff/timetable/terms" className="btn btn-primary btn-sm">
                Terms &amp; Imports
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
              Dormitory Allocation and Cafeteria Gate Check-In modules are under development. You
              can inspect official published class schedules on the public timetable page.
            </p>
          </div>
        )}

        <div className="card" style={{ marginBottom: 0 }}>
          <div className="card-header">
            <h2 className="card-title">Public Class Timetable</h2>
            <span className="badge badge-primary">Public view</span>
          </div>
          <p className="card-desc" style={{ marginBottom: 16 }}>
            Review the read-only schedule view published to students across desktop and mobile.
          </p>
          <Link to="/timetable" className="btn btn-sm">
            <CalendarDays size={15} strokeWidth={1.5} aria-hidden="true" />
            <span>Open Public Timetable</span>
          </Link>
        </div>
      </div>
    </div>
  );
}
