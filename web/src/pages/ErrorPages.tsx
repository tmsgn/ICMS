import React from "react";
import { Link } from "react-router-dom";

export function UnauthorizedPage() {
  return (
    <div className="auth-page">
      <div className="auth-card">
        <h1 className="page-title">401 — Sign in required</h1>
        <p className="page-subtitle">
          You must sign in with a staff account to open this page.
        </p>
        <div className="row">
          <Link to="/login" className="btn btn-primary">
            Go to login
          </Link>
          <Link to="/timetable" className="btn">
            Public timetable
          </Link>
        </div>
      </div>
    </div>
  );
}

export function ForbiddenPage({
  requiredRoles,
  currentRole,
}: {
  requiredRoles?: string[];
  currentRole?: string;
}) {
  return (
    <div className="content">
      <div className="card">
        <h1 className="page-title">403 — Access denied</h1>
        <p className="page-subtitle">
          Your role ({currentRole ?? "unknown"}) does not have permission to access this module.
          {requiredRoles && requiredRoles.length > 0
            ? ` Allowed roles: ${requiredRoles.join(", ")}.`
            : ""}
        </p>
        <div className="row">
          <Link to="/staff/home" className="btn">
            Back to dashboard
          </Link>
          <Link to="/timetable" className="btn">
            Public timetable
          </Link>
        </div>
      </div>
    </div>
  );
}

export function StaffHomePage() {
  return (
    <div className="card">
      <h1 className="page-title">Welcome to ICMS</h1>
      <p className="page-subtitle">
        Use the sidebar to open your assigned office module. Dormitory and Cafeteria screens are coming soon.
      </p>
    </div>
  );
}
