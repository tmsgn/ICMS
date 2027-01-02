import React, { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  BedDouble,
  Building2,
  ClipboardCheck,
  ListChecks,
  Users,
  CalendarDays,
  CalendarRange,
  ChevronRight,
  Compass,
  ExternalLink,
  GraduationCap,
  HelpCircle,
  Home,
  LogOut,
  Menu,
  Moon,
  RotateCcw,
  Settings2,
  SlidersHorizontal,
  Sun,
  UtensilsCrossed,
  X,
} from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { useGuide } from "../context/GuideContext";
import {
  hasSeenSpotlightTour,
  scheduleFirstLoginTour,
  setSpotlightTourSeen,
} from "../utils/walkthrough";
import { SpotlightTour } from "./SpotlightTour";
import { BrandMark } from "./ui";

const ROLE_LABELS: Record<string, string> = {
  admin: "Administrator",
  timetable_officer: "Timetable Officer",
  dorm_officer: "Dormitory Officer",
  cafeteria_officer: "Cafeteria Officer",
  cafeteria_gate: "Cafeteria Gate",
  dorm_proctor: "Dormitory Proctor",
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
  if (pathname.startsWith("/staff/dorm/inventory")) return { section: "Dormitory office", page: "Inventory" };
  if (pathname.startsWith("/staff/dorm/proctors")) return { section: "Dormitory office", page: "Proctors" };
  if (/^\/staff\/dorm\/cycles\/\d+/.test(pathname)) return { section: "Dormitory office", page: "Allocation review" };
  if (pathname.startsWith("/staff/dorm/cycles")) return { section: "Dormitory office", page: "Allocation cycles" };
  if (pathname.startsWith("/staff/dorm/proctor")) return { section: "Dormitory", page: "My blocks" };
  return { section: "Workspace", page: "Overview" };
}

export function AppShell() {
  const { user, logout, theme, toggleTheme } = useAuth();
  const guide = useGuide();
  const navigate = useNavigate();
  const location = useLocation();

  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [helpMenuOpen, setHelpMenuOpen] = useState(false);
  const helpMenuWrapRef = useRef<HTMLDivElement | null>(null);
  const mobileMenuBtnRef = useRef<HTMLButtonElement | null>(null);
  const autoTourCheckedRef = useRef(false);

  const canTimetable = user?.role === "admin" || user?.role === "timetable_officer";
  const canDormOffice = user?.role === "admin" || user?.role === "dorm_officer";
  const isProctor = user?.role === "dorm_proctor";
  const crumb = getWorkspaceBreadcrumb(location.pathname);

  const hasInlineGuide =
    location.pathname.startsWith("/staff/timetable/terms") ||
    location.pathname.startsWith("/staff/timetable/generate") ||
    location.pathname.startsWith("/staff/timetable/exams") ||
    location.pathname.startsWith("/staff/timetable/versions/");

  const currentGuideFlow = location.pathname.startsWith("/staff/timetable/exams")
    ? "exam"
    : location.pathname.startsWith("/staff/timetable/versions/")
      ? guide.activeFlow
      : "class";

  const isGuideOpen = hasInlineGuide && !guide.isHidden(currentGuideFlow);

  // Close mobile drawer & help menu on navigation
  useEffect(() => {
    setMobileNavOpen(false);
    setHelpMenuOpen(false);
  }, [location.pathname, location.search]);

  // Close mobile drawer on Escape
  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMobileNavOpen(false);
        mobileMenuBtnRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileNavOpen]);

  // Close Help popover on Escape or outside click
  useEffect(() => {
    if (!helpMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setHelpMenuOpen(false);
    };
    const onPointerDown = (e: MouseEvent) => {
      if (
        helpMenuWrapRef.current &&
        !helpMenuWrapRef.current.contains(e.target as Node)
      ) {
        setHelpMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onPointerDown);
    };
  }, [helpMenuOpen]);

  const { inProvider, openGuide, openTour } = guide;
  const username = user?.username ?? null;

  // Auto-open the spotlight tour once on an officer's first login.
  useEffect(() => {
    if (!canTimetable || !username || !inProvider) return;
    if (autoTourCheckedRef.current) return;
    if (!location.pathname.startsWith("/staff/timetable/terms")) return;

    if (hasSeenSpotlightTour(username)) {
      autoTourCheckedRef.current = true;
      return;
    }

    return scheduleFirstLoginTour({
      onTrigger: () => {
        autoTourCheckedRef.current = true;
        openGuide("class");
        openTour();
      },
      onCancel: () => {
        autoTourCheckedRef.current = true;
      },
    });
  }, [canTimetable, username, inProvider, openGuide, openTour, location.pathname]);

  const handleCloseTour = () => {
    if (user) {
      setSpotlightTourSeen(user.username, true);
    } else {
      setSpotlightTourSeen(null, true);
    }
    guide.closeTour();
  };

  const handleToggleGuideFromMenu = () => {
    setHelpMenuOpen(false);
    if (!hasInlineGuide) {
      guide.openGuide("class");
      navigate("/staff/timetable/terms");
      return;
    }
    const wasHidden = guide.isHidden(currentGuideFlow);
    guide.toggleGuide(currentGuideFlow);
    if (wasHidden) {
      window.setTimeout(() => {
        const panel = document.querySelector<HTMLElement>(
          `[data-testid="getting-started-${currentGuideFlow}"]`
        );
        if (panel) {
          const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
          panel.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
        }
      }, 40);
    }
  };

  const handleReplayTourFromMenu = () => {
    setHelpMenuOpen(false);
    setMobileNavOpen(false);
    guide.openGuide("class");
    if (!location.pathname.startsWith("/staff/timetable/terms")) {
      navigate("/staff/timetable/terms");
      window.setTimeout(() => {
        guide.openTour();
      }, 180);
    } else {
      guide.openTour();
    }
  };

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {mobileNavOpen && (
        <div
          className="mobile-nav-backdrop no-print"
          aria-hidden="true"
          onClick={() => setMobileNavOpen(false)}
        />
      )}

      <aside
        id="staff-sidebar-nav"
        className={`sidebar no-print${mobileNavOpen ? " sidebar-mobile-open" : ""}`}
        aria-label="Primary navigation"
      >
        <div className="sidebar-brand-row">
          <Link to="/staff/home" className="brand" onClick={() => setMobileNavOpen(false)}>
            <BrandMark size={30} />
            <div className="brand-copy">
              <div className="brand-title" translate="no">
                BDU ICMS
              </div>
              <div className="brand-sub">Staff Operations</div>
            </div>
          </Link>
          <button
            type="button"
            className="btn btn-sm btn-ghost mobile-nav-close-btn"
            aria-label="Close navigation menu"
            data-testid="mobile-menu-close-btn"
            onClick={() => {
              setMobileNavOpen(false);
              mobileMenuBtnRef.current?.focus();
            }}
          >
            <X size={16} strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>

        {canTimetable ? (
          <div className="nav-group">
            <div className="nav-section-label">Timetable office</div>
            <nav
              className="nav-list"
              aria-label="Timetable module"
              data-tour-target="nav-timetable"
            >
              <NavLink
                to="/staff/timetable/terms"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <CalendarRange size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Terms &amp; Imports</span>
              </NavLink>
              <NavLink
                to="/staff/timetable/generate"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <SlidersHorizontal size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Generate &amp; Versions</span>
              </NavLink>
              <NavLink
                to="/staff/timetable/exams"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <GraduationCap size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Exam Schedule</span>
              </NavLink>
              <NavLink
                to="/staff/timetable/settings"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <Settings2 size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Solver Settings</span>
              </NavLink>
            </nav>
          </div>
        ) : (
          <div className="nav-group">
            <div className="nav-section-label">Workspace</div>
            <nav className="nav-list" aria-label="Staff navigation">
              <NavLink
                to="/staff/home"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <Home size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Overview</span>
              </NavLink>
            </nav>
          </div>
        )}

        {canDormOffice && (
          <div className="nav-group">
            <div className="nav-section-label">Dormitory office</div>
            <nav className="nav-list" aria-label="Dormitory module">
              <NavLink
                to="/staff/dorm/inventory"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <Building2 size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Inventory</span>
              </NavLink>
              <NavLink
                to="/staff/dorm/proctors"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <Users size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Proctors</span>
              </NavLink>
              <NavLink
                to="/staff/dorm/cycles"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <ListChecks size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>Allocation cycles</span>
              </NavLink>
            </nav>
          </div>
        )}
        {isProctor && (
          <div className="nav-group">
            <div className="nav-section-label">Dormitory</div>
            <nav className="nav-list" aria-label="Dormitory proctor">
              <NavLink
                to="/staff/dorm/proctor"
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
                onClick={() => setMobileNavOpen(false)}
              >
                <ClipboardCheck size={17} strokeWidth={1.6} aria-hidden="true" />
                <span>My blocks</span>
              </NavLink>
            </nav>
          </div>
        )}

        <div className="nav-group">
          <div className="nav-section-label">Published student views</div>
          <nav className="nav-list" aria-label="Public schedule views">
            <Link
              to="/timetable"
              className="nav-link"
              onClick={() => setMobileNavOpen(false)}
            >
              {canTimetable ? (
                <ExternalLink size={16} strokeWidth={1.6} aria-hidden="true" />
              ) : (
                <CalendarDays size={16} strokeWidth={1.6} aria-hidden="true" />
              )}
              <span>Public Timetable</span>
            </Link>
            <Link
              to="/exams"
              className="nav-link"
              onClick={() => setMobileNavOpen(false)}
            >
              <ExternalLink size={16} strokeWidth={1.6} aria-hidden="true" />
              <span>Public Exam Schedule</span>
            </Link>
          </nav>
        </div>

        <div className="nav-group nav-group-upcoming">
          <div className="nav-section-label">Other campus offices</div>
          <div className="nav-list nav-list-compact">
            {!canDormOffice && !isProctor && (
              <div className="nav-placeholder" aria-disabled="true" title="Coming soon">
                <span className="nav-placeholder-left">
                  <BedDouble size={15} strokeWidth={1.5} aria-hidden="true" />
                  <span>Dormitory</span>
                </span>
                <span className="nav-placeholder-tag">coming soon</span>
              </div>
            )}
            <div className="nav-placeholder" aria-disabled="true" title="Coming soon">
              <span className="nav-placeholder-left">
                <UtensilsCrossed size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>Cafeteria</span>
              </span>
              <span className="nav-placeholder-tag">coming soon</span>
            </div>
          </div>
        </div>

        <div className="sidebar-footer">
          <div className="sidebar-footer-org" translate="no">
            Bahir Dar University
          </div>
          <div>
            {user?.role === "admin"
              ? "All Faculties"
              : user?.faculty_name || user?.faculty_code || "Staff Operations"}
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar no-print">
          <div className="topbar-left">
            <button
              ref={mobileMenuBtnRef}
              type="button"
              className="btn btn-sm mobile-menu-btn"
              onClick={() => setMobileNavOpen((open) => !open)}
              aria-expanded={mobileNavOpen}
              aria-controls="staff-sidebar-nav"
              data-testid="mobile-menu-btn"
            >
              {mobileNavOpen ? (
                <X size={16} strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Menu size={16} strokeWidth={1.75} aria-hidden="true" />
              )}
              <span>Menu</span>
            </button>

            <div className="topbar-crumb" aria-label="Current location">
              <span className="topbar-crumb-section">{crumb.section}</span>
              <ChevronRight size={14} strokeWidth={1.6} aria-hidden="true" />
              <span className="topbar-crumb-current">{crumb.page}</span>
            </div>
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
            {canTimetable && (
              <div className="help-menu-wrap" ref={helpMenuWrapRef}>
                <button
                  type="button"
                  className={`btn btn-sm ${isGuideOpen || helpMenuOpen ? "btn-help-active" : "btn-ghost"}`}
                  onClick={() => setHelpMenuOpen((open) => !open)}
                  aria-expanded={helpMenuOpen}
                  aria-haspopup="menu"
                  data-testid="topbar-help-btn"
                >
                  <HelpCircle size={15} strokeWidth={1.6} aria-hidden="true" />
                  <span>Help</span>
                </button>

                {helpMenuOpen && (
                  <div
                    className="help-menu"
                    role="menu"
                    aria-label="Help options"
                    data-testid="help-menu"
                  >
                    <button
                      type="button"
                      role="menuitem"
                      className="help-menu-item"
                      onClick={handleToggleGuideFromMenu}
                      data-testid="help-toggle-guide-btn"
                    >
                      <Compass size={15} strokeWidth={1.6} aria-hidden="true" />
                      <span>
                        {isGuideOpen
                          ? "Hide Getting started checklist"
                          : "Show Getting started checklist"}
                      </span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="help-menu-item"
                      onClick={handleReplayTourFromMenu}
                      data-testid="help-replay-tour-btn"
                    >
                      <RotateCcw size={15} strokeWidth={1.6} aria-hidden="true" />
                      <span>Replay quick tour</span>
                    </button>
                  </div>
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
                <Sun size={15} strokeWidth={1.6} aria-hidden="true" />
              ) : (
                <Moon size={15} strokeWidth={1.6} aria-hidden="true" />
              )}
              <span>{theme === "dark" ? "Light" : "Dark"}</span>
            </button>
            <button type="button" className="btn btn-sm" onClick={handleLogout}>
              <LogOut size={15} strokeWidth={1.6} aria-hidden="true" />
              <span>Log out</span>
            </button>
          </div>
        </header>

        <main id="main-content" className="content">
          <Outlet />
        </main>
      </div>

      {canTimetable && (
        <SpotlightTour open={guide.tourOpen} onClose={handleCloseTour} />
      )}
    </div>
  );
}
