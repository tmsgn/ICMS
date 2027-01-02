import React, { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, ArrowLeft, Moon, Sun } from "lucide-react";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { BrandMark, useDocumentTitle } from "../components/ui";

export function LoginPage() {
  useDocumentTitle("Staff Sign In");

  const { login, theme, toggleTheme } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const expired = params.get("expired") === "1";

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const user = await login(username.trim(), password);
      const canTimetable = user.role === "admin" || user.role === "timetable_officer";
      const home =
        user.role === "dorm_officer"
          ? "/staff/dorm/cycles"
          : user.role === "dorm_proctor"
            ? "/staff/dorm/proctor"
            : canTimetable
              ? "/staff/timetable/terms"
              : "/staff/home";
      navigate(home, { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Could not reach the server. Check your connection and try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <aside className="auth-aside" aria-label="Bahir Dar University ICMS overview">
        <div className="row" style={{ gap: 12 }}>
          <BrandMark size={32} />
          <div>
            <div style={{ fontWeight: 600, fontSize: "1rem", color: "var(--aside-text)" }} translate="no">
              Bahir Dar University
            </div>
            <div style={{ fontSize: "0.8125rem", color: "var(--aside-muted)" }}>
              Integrated Campus Management System
            </div>
          </div>
        </div>

        <div>
          <h2 className="auth-aside-title">
            Operational scheduling for university staff offices
          </h2>
          <p className="auth-aside-copy">
            Import term workbooks, generate clash-free class and exam timetables, verify hard
            constraints, and publish official schedules to students.
          </p>

          <div className="auth-pillars" aria-label="Core scheduling capabilities">
            <div className="auth-pillar-row">
              <span className="auth-pillar-label">Workbook Import</span>
              <span className="auth-pillar-desc">
                Preview-then-commit Excel validation for sections, rooms, and course offerings
              </span>
            </div>
            <div className="auth-pillar-row">
              <span className="auth-pillar-label">Constraint Check</span>
              <span className="auth-pillar-desc">
                Automated room, instructor, and lab-group verification before release
              </span>
            </div>
            <div className="auth-pillar-row">
              <span className="auth-pillar-label">Official Release</span>
              <span className="auth-pillar-desc">
                Publish approved class grids and exam schedules to the public student portal
              </span>
            </div>
          </div>
        </div>

        <div style={{ fontSize: "0.8125rem", color: "var(--aside-muted)" }}>
          Bahir Dar University · Multi-Faculty Timetabling — Staff access only
        </div>
      </aside>

      <main className="auth-main">
        <div className="auth-card">
          <div className="auth-topbar">
            <Link to="/" className="btn btn-ghost btn-sm" style={{ paddingLeft: 4 }}>
              <ArrowLeft size={16} strokeWidth={1.6} aria-hidden="true" />
              <span>Back to portal</span>
            </Link>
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
          </div>

          <div style={{ marginBottom: 24 }}>
            <h1 className="auth-title">ICMS Staff Sign In</h1>
            <p className="auth-subtitle">Bahir Dar University · Multi-Faculty Timetabling</p>
          </div>

          {expired && (
            <div className="alert alert-warning" role="status">
              <AlertCircle size={18} strokeWidth={1.6} aria-hidden="true" />
              <div className="alert-body">Your session expired. Sign in again to continue.</div>
            </div>
          )}

          {error && (
            <div className="alert alert-error" role="alert">
              <AlertCircle size={18} strokeWidth={1.6} aria-hidden="true" />
              <div className="alert-body">{error}</div>
            </div>
          )}

          <form onSubmit={handleSubmit} className="stack" style={{ gap: 16 }}>
            <div className="field">
              <label htmlFor="username">Username</label>
              <input
                id="username"
                name="username"
                className="input"
                autoComplete="username"
                spellCheck={false}
                placeholder="e.g. timetable_officer…"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
              />
            </div>

            <div className="field">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                name="password"
                type="password"
                className="input"
                autoComplete="current-password"
                placeholder="Enter your staff password…"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>

            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting}
              style={{ width: "100%", height: 42, marginTop: 4 }}
            >
              {submitting ? "Signing in…" : "Sign in"}
            </button>
          </form>

          <div
            style={{
              marginTop: 24,
              paddingTop: 16,
              borderTop: "1px solid var(--border)",
              fontSize: "0.875rem",
              color: "var(--text-muted)",
              lineHeight: 1.5,
            }}
          >
            Students do not need an account. View the{" "}
            <Link to="/timetable" style={{ fontWeight: 600 }}>
              class timetable
            </Link>{" "}
            or{" "}
            <Link to="/exams" style={{ fontWeight: 600 }}>
              exam schedule
            </Link>
            .
          </div>
        </div>
      </main>
    </div>
  );
}
