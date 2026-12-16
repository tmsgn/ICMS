import React from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  BedDouble,
  CalendarDays,
  CalendarRange,
  ExternalLink,
  GraduationCap,
  Home,
  LogOut,
  Moon,
  SlidersHorizontal,
  Sun,
  UtensilsCrossed,
} from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { BrandMark } from "./ui";

const ROLE_LABELS: Record<string, string> = {
  admin: "Administrator",
  timetable_officer: "Timetable Officer",
  dorm_officer: "Dormitory Officer",
  cafeteria_officer: "Cafeteria Officer",
  cafeteria_gate: "Cafeteria Gate",
};

export function AppShell() {
  const { user, logout, theme, toggleTheme } = useAuth();
  const navigate = useNavigate();

  const canTimetable = user?.role === "admin" || user?.role === "timetable_officer";

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="shell">
      <aside className="sidebar no-print" aria-label="Primary navigation">
        <Link to="/staff/home" className="brand" style={{ color: "inherit", textDecoration: "none" }}>
          <BrandMark size={28} />
          <div>
            <div className="brand-title">BDU ICMS</div>
            <div className="brand-sub">Staff Operations Portal</div>
          </div>
        </Link>

        {canTimetable && (
          <div>
            <div className="nav-section-label">Timetable Office</div>
            <nav className="nav-list" aria-label="Timetable module">
              <NavLink
                to="/staff/timetable/terms"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <CalendarRange size={16} strokeWidth={1.8} />
                Terms &amp; Imports
              </NavLink>
              <NavLink
                to="/staff/timetable/generate"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <SlidersHorizontal size={16} strokeWidth={1.8} />
                Generate &amp; Versions
              </NavLink>
              <NavLink
                to="/staff/timetable/exams"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <GraduationCap size={16} strokeWidth={1.8} />
                Exam Schedule
              </NavLink>
              <Link to="/timetable" className="nav-link">
                <ExternalLink size={16} strokeWidth={1.8} />
                Public Timetable
              </Link>
            </nav>
          </div>
        )}

        {!canTimetable && (
          <div>
            <div className="nav-section-label">Workspace</div>
            <nav className="nav-list" aria-label="Staff navigation">
              <NavLink
                to="/staff/home"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <Home size={16} strokeWidth={1.8} />
                Overview
              </NavLink>
              <Link to="/timetable" className="nav-link">
                <CalendarDays size={16} strokeWidth={1.8} />
                Public Timetable
              </Link>
            </nav>
          </div>
        )}

        <div>
          <div className="nav-section-label">Other Campus Offices</div>
          <div className="nav-list">
            <div className="nav-placeholder" aria-disabled="true" title="Coming soon">
              <span className="nav-placeholder-left">
                <BedDouble size={16} strokeWidth={1.75} />
                Dormitory
              </span>
              <span className="badge badge-neutral">coming soon</span>
            </div>
            <div className="nav-placeholder" aria-disabled="true" title="Coming soon">
              <span className="nav-placeholder-left">
                <UtensilsCrossed size={16} strokeWidth={1.75} />
                Cafeteria
              </span>
              <span className="badge badge-neutral">coming soon</span>
            </div>
          </div>
        </div>

        <div className="sidebar-footer">
          Bahir Dar University · Faculty of Computing
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar no-print">
          <span className="topbar-title">Staff Dashboard</span>
          <div className="topbar-right">
            {user && (
              <>
                <span className="badge badge-primary" title={user.role}>
                  {ROLE_LABELS[user.role] ?? user.role}
                </span>
                <span style={{ fontSize: "0.84rem", fontWeight: 500 }}>{user.username}</span>
              </>
            )}
            <button
              type="button"
              className="btn btn-sm"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
              <span>{theme === "dark" ? "Light" : "Dark"}</span>
            </button>
            <button type="button" className="btn btn-sm" onClick={handleLogout}>
              <LogOut size={14} />
              <span>Log out</span>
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
