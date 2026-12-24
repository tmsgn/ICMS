import React from "react";
import { Link, NavLink } from "react-router-dom";
import { Calendar, GraduationCap, Moon, Sun, LayoutDashboard } from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { BrandMark } from "./ui";

export function PublicLayout({
  children,
  headerActions,
}: {
  children: React.ReactNode;
  headerActions?: React.ReactNode;
}) {
  const { theme, toggleTheme, user } = useAuth();

  return (
    <div className="site-wrap">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <header className="site-header no-print">
        <div className="site-header-inner">
          <Link to="/" className="site-brand">
            <BrandMark size={28} />
            <div>
              <div className="site-brand-name" translate="no">
                Bahir Dar University
              </div>
              <div className="site-brand-sub">Integrated Campus Management System</div>
            </div>
          </Link>

          <nav className="site-nav" aria-label="Public navigation">
            <NavLink
              to="/"
              end
              className={({ isActive }) => `site-nav-link${isActive ? " active" : ""}`}
            >
              Overview
            </NavLink>
            <NavLink
              to="/timetable"
              className={({ isActive }) => `site-nav-link${isActive ? " active" : ""}`}
            >
              <Calendar size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>Class Timetable</span>
            </NavLink>
            <NavLink
              to="/exams"
              className={({ isActive }) => `site-nav-link${isActive ? " active" : ""}`}
            >
              <GraduationCap size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>Exam Schedule</span>
            </NavLink>
            {headerActions}
            <span className="site-nav-divider" aria-hidden="true" />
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
            {user ? (
              <Link to="/staff/home" className="btn btn-sm btn-primary">
                <LayoutDashboard size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>Staff Portal</span>
              </Link>
            ) : (
              <Link to="/login" className="btn btn-sm btn-primary">
                <span>Staff Sign In</span>
              </Link>
            )}
          </nav>
        </div>
      </header>

      <main id="main-content" className="site-main">
        {children}
      </main>

      <footer className="site-footer no-print">
        <div className="site-footer-inner">
          <div>
            <span style={{ color: "var(--text)", fontWeight: 500 }}>
              Bahir Dar University · Multi-Faculty Timetabling
            </span>{" "}
            — Integrated Campus Management System
          </div>
          <div className="row" style={{ gap: 16 }}>
            <Link to="/timetable">Class Timetables</Link>
            <Link to="/exams">Exam Schedules</Link>
            <Link to="/login">Staff Portal</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
