import React from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  BedDouble,
  CalendarDays,
  CalendarRange,
  ChevronRight,
  ExternalLink,
  GraduationCap,
  Home,
  LogOut,
  Moon,
  Settings2,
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

function getWorkspaceBreadcrumb(pathname: string): { section: string; page: string } {
  if (pathname.startsWith("/staff/timetable/terms")) {
    return { section: "Timetable office", page: "Terms & Imports" };
  }
  if (pathname.startsWith("/staff/timetable/generate")) {
    return { section: "Timetable office", page: "Generate & Versions" };
  }
  if (pathname.startsWith("/staff/timetable/versions/")) {
    const id = pathname.split("/").pop();
    return { section: "Timetable office", page: id ? `Schedule Viewer #${id}` : "Schedule Viewer" };
  }
  if (pathname.startsWith("/staff/timetable/exams")) {
    return { section: "Timetable office", page: "Exam Schedule" };
  }
  if (pathname.startsWith("/staff/timetable/settings")) {
    return { section: "Timetable office", page: "Solver Settings" };
  }
  return { section: "Workspace", page: "Overview" };
}

export function AppShell() {
  const { user, logout, theme, toggleTheme } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const canTimetable = user?.role === "admin" || user?.role === "timetable_officer";
  const crumb = getWorkspaceBreadcrumb(location.pathname);

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <aside className="sidebar no-print" aria-label="Primary navigation">
        <Link to="/staff/home" className="brand">
          <BrandMark size={28} />
          <div>
            <div className="brand-title" translate="no">
              BDU ICMS
            </div>
            <div className="brand-sub">Staff Operations</div>
          </div>
        </Link>

        {canTimetable && (
          <div className="nav-group">
            <div className="nav-section-label">Timetable office</div>
            <nav className="nav-list" aria-label="Timetable module">
              <NavLink
                to="/staff/timetable/terms"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <CalendarRange size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Terms &amp; Imports</span>
              </NavLink>
              <NavLink
                to="/staff/timetable/generate"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <SlidersHorizontal size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Generate &amp; Versions</span>
              </NavLink>
              <NavLink
                to="/staff/timetable/exams"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <GraduationCap size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Exam Schedule</span>
              </NavLink>
              <NavLink
                to="/staff/timetable/settings"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <Settings2 size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Solver Settings</span>
              </NavLink>
              <Link to="/timetable" className="nav-link">
                <ExternalLink size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Public Timetable</span>
              </Link>
            </nav>
          </div>
        )}

        {!canTimetable && (
          <div className="nav-group">
            <div className="nav-section-label">Workspace</div>
            <nav className="nav-list" aria-label="Staff navigation">
              <NavLink
                to="/staff/home"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <Home size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Overview</span>
              </NavLink>
              <Link to="/timetable" className="nav-link">
                <CalendarDays size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Public Timetable</span>
              </Link>
            </nav>
          </div>
        )}

        <div className="nav-group">
          <div className="nav-section-label">Campus offices</div>
          <div className="nav-list">
            <div className="nav-placeholder" aria-disabled="true" title="Coming soon">
              <span className="nav-placeholder-left">
                <BedDouble size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Dormitory</span>
              </span>
              <span className="nav-placeholder-tag">coming soon</span>
            </div>
            <div className="nav-placeholder" aria-disabled="true" title="Coming soon">
              <span className="nav-placeholder-left">
                <UtensilsCrossed size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Cafeteria</span>
              </span>
              <span className="nav-placeholder-tag">coming soon</span>
            </div>
          </div>
        </div>

        <div className="sidebar-footer">
          <div>Bahir Dar University</div>
          <div>
            {user?.role === "admin"
              ? "All Faculties"
              : user?.faculty_name || user?.faculty_code || "Staff Operations"}
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar no-print">
          <div className="topbar-crumb" aria-label="Current location">
            <span>{crumb.section}</span>
            <ChevronRight size={14} strokeWidth={1.5} aria-hidden="true" />
            <span className="topbar-crumb-current">{crumb.page}</span>
          </div>

          <div className="topbar-right">
            {user && (
              <div className="topbar-user">
                <span className="topbar-username" translate="no">
                  {user.username}
                </span>
                <span className="topbar-role" title={user.role}>
                  {ROLE_LABELS[user.role] ?? user.role}
                </span>
                {(user.role === "admin" || user.faculty_name || user.faculty_code) && (
                  <span
                    className="badge badge-neutral topbar-faculty-badge"
                    data-testid="topbar-faculty-badge"
                    title={
                      user.role === "admin"
                        ? "Access to all faculties"
                        : user.faculty_code ?? undefined
                    }
                  >
                    {user.role === "admin"
                      ? "All Faculties"
                      : user.faculty_name || user.faculty_code}
                  </span>
                )}
              </div>
            )}
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            >
              {theme === "dark" ? (
                <Sun size={15} strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <Moon size={15} strokeWidth={1.5} aria-hidden="true" />
              )}
              <span>{theme === "dark" ? "Light" : "Dark"}</span>
            </button>
            <button type="button" className="btn btn-sm" onClick={handleLogout}>
              <LogOut size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>Log out</span>
            </button>
          </div>
        </header>

        <main id="main-content" className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
