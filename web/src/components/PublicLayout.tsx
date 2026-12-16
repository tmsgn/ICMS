import React from "react";
import { Link, NavLink } from "react-router-dom";
import { Calendar, LogIn, Moon, Sun, LayoutDashboard } from "lucide-react";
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
      <header className="site-header no-print">
        <div className="site-header-inner">
          <Link to="/" className="site-brand">
            <BrandMark size={30} />
            <div>
              <div className="site-brand-name">Bahir Dar University</div>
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
              <span className="row" style={{ gap: 5 }}>
                <Calendar size={14} strokeWidth={1.85} />
                Class Timetable
              </span>
            </NavLink>
            {headerActions}
            <button
              type="button"
              className="btn btn-sm"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
              <span>{theme === "dark" ? "Light" : "Dark"}</span>
            </button>
            {user ? (
              <Link to="/staff/home" className="btn btn-sm btn-primary">
                <LayoutDashboard size={14} />
                Staff Portal
              </Link>
            ) : (
              <Link to="/login" className="btn btn-sm btn-primary">
                <LogIn size={14} />
                Staff Sign In
              </Link>
            )}
          </nav>
        </div>
      </header>

      <main className="site-main">{children}</main>

      <footer className="site-footer no-print">
        <div className="site-footer-inner">
          <div>
            <strong>Bahir Dar University — Faculty of Computing</strong> · Integrated Campus
            Management System (ICMS)
          </div>
          <div className="row" style={{ gap: 14 }}>
            <Link to="/timetable">Published Timetables</Link>
            <Link to="/login">Staff Portal</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
