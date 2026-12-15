import React, { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, ArrowLeft, CheckCircle2, LogIn, Moon, Sun } from "lucide-react";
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
        setError("Could not reach the server. Please check your connection and try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <aside className="auth-aside" aria-label="Bahir Dar University ICMS overview">
        <div className="row" style={{ gap: 10 }}>
          <BrandMark size={32} />
          <div>
            <div style={{ fontWeight: 700, fontSize: "1rem" }}>Bahir Dar University</div>
            <div style={{ fontSize: "0.78rem", color: "#cbd5e1" }}>
              Integrated Campus Management System
            </div>
          </div>
        </div>

        <div>
          <h2 className="auth-aside-title">
            Operational scheduling for university staff offices.
          </h2>
          <p className="auth-aside-copy">
            Import term workbooks, generate clash-free class and exam timetables, review rule
            checks, and publish official schedules directly to students.
          </p>
          <ul className="auth-aside-list">
            <li>
              <CheckCircle2 size={16} />
              Preview-then-commit Excel workbook imports
            </li>
            <li>
              <CheckCircle2 size={16} />
              Automated room, instructor, and lab-group clash checks
            </li>
            <li>
              <CheckCircle2 size={16} />
              One-click publishing to the public student timetable
            </li>
          </ul>
        </div>

        <div style={{ fontSize: "0.78rem", color: "#94a3b8" }}>
          Faculty of Computing · Staff Access Only
        </div>
      </aside>

      <main className="auth-main">
        <div className="auth-card">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 18 }}>
            <Link to="/" className="btn btn-ghost btn-sm" style={{ paddingLeft: 4 }}>
              <ArrowLeft size={14} />
              Back to site
            </Link>
            <button
              type="button"
              className="btn btn-sm"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
              <span>{theme === "dark" ? "Light" : "Dark"}</span>
            </button>
          </div>

          <div className="row" style={{ gap: 10, marginBottom: 14 }}>
            <BrandMark size={28} />
            <div>
              <h1 style={{ margin: 0, fontSize: "1.25rem", fontWeight: 700 }}>
                ICMS Staff Sign In
              </h1>
              <p style={{ margin: 0, color: "var(--text-muted)", fontSize: "0.82rem" }}>
                Bahir Dar University — Faculty of Computing
              </p>
            </div>
          </div>

          {expired && (
            <div className="alert alert-warning" role="status">
              <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <div className="alert-body">Your session expired. Please sign in again.</div>
            </div>
          )}

          {error && (
            <div className="alert alert-error" role="alert">
              <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <div className="alert-body">{error}</div>
            </div>
          )}

          <form onSubmit={handleSubmit} className="stack">
            <div className="field">
              <label htmlFor="username">Username</label>
              <input
                id="username"
                name="username"
                className="input"
                autoComplete="username"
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
              style={{ marginTop: 4 }}
            >
              <LogIn size={15} />
              {submitting ? "Signing in..." : "Sign in"}
            </button>
          </form>

          <div
            style={{
              marginTop: 20,
              paddingTop: 14,
              borderTop: "1px solid var(--border)",
              fontSize: "0.82rem",
              color: "var(--text-muted)",
            }}
          >
            Students do not need an account.{" "}
            <Link to="/timetable" style={{ fontWeight: 600 }}>
              View published class timetable &rarr;
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
