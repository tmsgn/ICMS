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
      navigate(canTimetable ? "/staff/timetable/terms" : "/staff/home", { replace: true });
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
          <BrandMark size={30} />
          <div>
            <div style={{ fontWeight: 600, fontSize: "0.9375rem" }} translate="no">
              Bahir Dar University
            </div>
            <div style={{ fontSize: "0.75rem", color: "var(--aside-muted)" }}>
              Integrated Campus Management System
            </div>
          </div>
        </div>

        <div>
          <h2 className="auth-aside-title">
            Operational scheduling for university staff offices
          </h2>
          <p className="auth-aside-copy">
            Import term workbooks, generate clash-free class and exam timetables, verify every hard
            constraint, and release official schedules to students.
          </p>

          <div className="auth-aside-grid" aria-label="Scheduling workflow">
            <div className="auth-aside-row">
              <span className="auth-aside-time">01 Import</span>
              <span className="auth-aside-desc">
                Preview-then-commit Excel workbook validation before saving
              </span>
            </div>
            <div className="auth-aside-row">
              <span className="auth-aside-time">02 Verify</span>
              <span className="auth-aside-desc">
                Automated room, instructor, and G1/G2 lab-group clash checks
              </span>
            </div>
            <div className="auth-aside-row">
              <span className="auth-aside-time">03 Publish</span>
              <span className="auth-aside-desc">
                Instant release to the unauthenticated public student grid
              </span>
            </div>
          </div>
        </div>

        <div style={{ fontSize: "0.75rem", color: "var(--aside-muted)" }}>
          Bahir Dar University · Multi-Faculty Timetabling — Staff access only
        </div>
      </aside>

      <main className="auth-main">
        <div className="auth-card">
          <div className="auth-topbar">
            <Link to="/" className="btn btn-ghost btn-sm" style={{ paddingLeft: 4 }}>
              <ArrowLeft size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>Back to site</span>
            </Link>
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
          </div>

          <div style={{ marginBottom: 24 }}>
            <h1
              style={{
                margin: "0 0 6px",
                fontSize: "1.5rem",
                fontWeight: 500,
                letterSpacing: "-0.02em",
              }}
            >
              ICMS Staff Sign In
            </h1>
            <p style={{ margin: 0, color: "var(--text-muted)", fontSize: "0.875rem" }}>
              Bahir Dar University · Multi-Faculty Timetabling
            </p>
          </div>

          {expired && (
            <div className="alert alert-warning" role="status">
              <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
              <div className="alert-body">Your session expired. Sign in again to continue.</div>
            </div>
          )}

          {error && (
            <div className="alert alert-error" role="alert">
              <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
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
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>

            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting}
              style={{ width: "100%", height: 40, marginTop: 4 }}
            >
              {submitting ? "Signing in…" : "Sign in"}
            </button>
          </form>

          <div
            style={{
              marginTop: 24,
              paddingTop: 16,
              borderTop: "1px solid var(--border)",
              fontSize: "0.8125rem",
              color: "var(--text-muted)",
            }}
          >
            Students do not need an account.{" "}
            <Link to="/timetable" style={{ fontWeight: 500 }}>
              View published class timetable
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
