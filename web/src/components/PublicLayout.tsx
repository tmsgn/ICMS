import React, { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import {
  Calendar,
  GraduationCap,
  LayoutDashboard,
  Menu,
  Moon,
  Sun,
  X,
} from "lucide-react";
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
  const location = useLocation();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const headerRef = useRef<HTMLElement | null>(null);
  const menuBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMobileMenuOpen(false);
        menuBtnRef.current?.focus();
      }
    };
    const onPointerDown = (e: MouseEvent) => {
      if (headerRef.current && !headerRef.current.contains(e.target as Node)) {
        setMobileMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onPointerDown);
    };
  }, [mobileMenuOpen]);

  return (
    <div className="site-wrap">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <header className="site-header no-print" ref={headerRef}>
        <div className="site-header-inner">
          <Link to="/" className="site-brand" onClick={() => setMobileMenuOpen(false)}>
            <BrandMark size={30} />
            <div className="site-brand-text">
              <div className="site-brand-name" translate="no">
                Bahir Dar University
              </div>
              <div className="site-brand-sub">Integrated Campus Management System</div>
            </div>
          </Link>

          <button
            ref={menuBtnRef}
            type="button"
            className="btn btn-sm site-mobile-menu-btn"
            aria-expanded={mobileMenuOpen}
            aria-controls="public-site-nav"
            aria-label={mobileMenuOpen ? "Close navigation menu" : "Open navigation menu"}
            data-testid="public-menu-btn"
            onClick={() => setMobileMenuOpen((open) => !open)}
          >
            {mobileMenuOpen ? (
              <X size={16} strokeWidth={1.75} aria-hidden="true" />
            ) : (
              <Menu size={16} strokeWidth={1.75} aria-hidden="true" />
            )}
            <span>{mobileMenuOpen ? "Close" : "Menu"}</span>
          </button>

          <nav
            id="public-site-nav"
            className={`site-nav${mobileMenuOpen ? " site-nav-open" : ""}`}
            aria-label="Public navigation"
          >
            <div className="site-nav-links">
              <NavLink
                to="/"
                end
                className={({ isActive }) => `site-nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileMenuOpen(false)}
              >
                Overview
              </NavLink>
              <NavLink
                to="/timetable"
                className={({ isActive }) => `site-nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileMenuOpen(false)}
              >
                <Calendar size={16} strokeWidth={1.6} aria-hidden="true" />
                <span>Class Timetable</span>
              </NavLink>
              <NavLink
                to="/exams"
                className={({ isActive }) => `site-nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileMenuOpen(false)}
              >
                <GraduationCap size={16} strokeWidth={1.6} aria-hidden="true" />
                <span>Exam Schedule</span>
              </NavLink>
            </div>

            <span className="site-nav-divider" aria-hidden="true" />

            <div className="site-nav-actions">
              {headerActions}
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={toggleTheme}
                aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              >
                {theme === "dark" ? (
                  <Sun size={16} strokeWidth={1.6} aria-hidden="true" />
                ) : (
                  <Moon size={16} strokeWidth={1.6} aria-hidden="true" />
                )}
                <span>{theme === "dark" ? "Light" : "Dark"}</span>
              </button>
              {user ? (
                <Link
                  to="/staff/home"
                  className="btn btn-sm btn-primary"
                  onClick={() => setMobileMenuOpen(false)}
                >
                  <LayoutDashboard size={15} strokeWidth={1.6} aria-hidden="true" />
                  <span>Staff Portal</span>
                </Link>
              ) : (
                <Link
                  to="/login"
                  className="btn btn-sm btn-primary"
                  onClick={() => setMobileMenuOpen(false)}
                >
                  <span>Staff Sign In</span>
                </Link>
              )}
            </div>
          </nav>
        </div>
      </header>

      <main id="main-content" className="site-main">
        {children}
      </main>

      <footer className="site-footer no-print">
        <div className="site-footer-inner">
          <div className="site-footer-copy">
            <span className="site-footer-brand" translate="no">
              Bahir Dar University · Multi-Faculty Timetabling
            </span>
            <span className="site-footer-sep" aria-hidden="true">
              {" "}
              —{" "}
            </span>
            <span>Integrated Campus Management System</span>
          </div>
          <nav className="site-footer-links" aria-label="Footer links">
            <Link to="/timetable">Class Timetables</Link>
            <Link to="/exams">Exam Schedules</Link>
            <Link to="/login">Staff Portal</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
