import React from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

const TIMETABLE_ROLES = new Set(["admin", "timetable_officer"]);

export function AppShell() {
  const { user, theme, toggleTheme, logout } = useAuth();
  const canUseTimetable = Boolean(user && TIMETABLE_ROLES.has(user.role));

  return (
    <div className="shell">
      <aside className="sidebar no-print" aria-label="Primary navigation">
        <div className="brand">
          <h1 className="brand-title">BDU ICMS</h1>
          <p className="brand-sub">Integrated Campus Management</p>
        </div>

        {canUseTimetable && (
          <div>
            <div className="nav-section-label">Timetable</div>
            <nav className="nav-list">
              <NavLink
                to="/staff/timetable/terms"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                Terms &amp; Imports
              </NavLink>
              <NavLink
                to="/staff/timetable/generate"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                Generate &amp; Versions
              </NavLink>
              <NavLink
                to="/staff/timetable/exams"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                Exam Schedule
              </NavLink>
              <NavLink
                to="/timetable"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                Public View
              </NavLink>
            </nav>
          </div>
        )}

        <div>
          <div className="nav-section-label">Other Modules</div>
          <div className="nav-list">
            <div className="nav-placeholder" aria-disabled="true" title="Dormitory module coming soon">
              <span>Dormitory</span>
              <span className="badge badge-neutral">coming soon</span>
            </div>
            <div className="nav-placeholder" aria-disabled="true" title="Cafeteria check-in coming soon">
              <span>Cafeteria</span>
              <span className="badge badge-neutral">coming soon</span>
            </div>
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar no-print">
          <div className="row">
            <strong>Staff Dashboard</strong>
          </div>
          <div className="topbar-right">
            {user && (
              <>
                <span className="badge badge-primary">{user.role}</span>
                <span>{user.username}</span>
              </>
            )}
            <button type="button" className="btn btn-sm" onClick={toggleTheme}>
              {theme === "light" ? "Dark theme" : "Light theme"}
            </button>
            <button type="button" className="btn btn-sm" onClick={logout}>
              Log out
            </button>
          </div>
        </header>

        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
