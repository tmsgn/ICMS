import React from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BedDouble,
  CalendarDays,
  CheckCircle2,
  ClipboardList,
  LogIn,
  Printer,
  ShieldCheck,
  Smartphone,
  UtensilsCrossed,
} from "lucide-react";
import { PublicLayout } from "../components/PublicLayout";
import { useDocumentTitle } from "../components/ui";

export function LandingPage() {
  useDocumentTitle("Campus Portal");

  return (
    <PublicLayout>
      <section className="hero-section">
        <div className="hero-eyebrow">
          <CalendarDays size={14} strokeWidth={2} />
          Bahir Dar University · Academic Operations
        </div>
        <h1 className="hero-title">
          Official class timetables and campus operations, in one place.
        </h1>
        <p className="hero-lead">
          ICMS connects Bahir Dar University&rsquo;s academic offices with students. Students can
          check published class schedules immediately with no account required; staff officers manage
          terms, generate conflict-free timetables, and publish official schedules.
        </p>
        <div className="hero-actions">
          <Link to="/timetable" className="btn btn-primary">
            View Published Timetable
            <ArrowRight size={15} />
          </Link>
          <Link to="/login" className="btn">
            <LogIn size={15} />
            Staff Sign In
          </Link>
        </div>
      </section>

      <section aria-label="System highlights" className="feature-grid">
        <article className="feature-card">
          <div className="feature-icon">
            <Smartphone size={18} strokeWidth={1.8} />
          </div>
          <h2>Built for students on any device</h2>
          <p>
            Select your department and section to view your official weekly schedule. On phones,
            classes automatically switch to a clean day-by-day view—no pinching or squinting.
          </p>
        </article>

        <article className="feature-card">
          <div className="feature-icon">
            <CheckCircle2 size={18} strokeWidth={1.8} />
          </div>
          <h2>Verified before publication</h2>
          <p>
            Every published schedule passes automated clash checks for rooms, instructors, lab
            groups, and Ethiopian-clock teaching periods before it becomes visible to students.
          </p>
        </article>

        <article className="feature-card">
          <div className="feature-icon">
            <Printer size={18} strokeWidth={1.8} />
          </div>
          <h2>Print &amp; noticeboard ready</h2>
          <p>
            Print any section schedule directly from the browser in landscape A4, or download
            official faculty PDF and Excel sheets from the staff portal.
          </p>
        </article>
      </section>

      <section aria-label="Campus modules" className="info-strip">
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="card-header">
            <h2 className="card-title">For Students</h2>
            <span className="badge badge-success">No login required</span>
          </div>
          <p style={{ margin: "0 0 14px", color: "var(--text-secondary)", fontSize: "0.875rem" }}>
            Students do not need an ICMS account. Only official, officer-published class timetables
            appear on the public timetable page—draft schedules are never shown.
          </p>
          <Link to="/timetable" className="btn btn-sm btn-primary">
            Open Class Timetable
            <ArrowRight size={14} />
          </Link>
        </div>

        <div className="card" style={{ marginBottom: 0 }}>
          <div className="card-header">
            <h2 className="card-title">Campus Office Modules</h2>
            <span className="badge badge-primary">
              <ShieldCheck size={12} />
              Staff access
            </span>
          </div>
          <div className="stack" style={{ gap: 8 }}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span className="row" style={{ gap: 8 }}>
                <ClipboardList size={15} />
                <strong>Timetable &amp; Exam Scheduling</strong>
              </span>
              <span className="badge badge-success">Live</span>
            </div>
            <div className="row" style={{ justifyContent: "space-between", color: "var(--text-muted)" }}>
              <span className="row" style={{ gap: 8 }}>
                <BedDouble size={15} />
                Dormitory Allocation
              </span>
              <span className="badge badge-neutral">Coming soon</span>
            </div>
            <div className="row" style={{ justifyContent: "space-between", color: "var(--text-muted)" }}>
              <span className="row" style={{ gap: 8 }}>
                <UtensilsCrossed size={15} />
                Cafeteria Gate Check-In
              </span>
              <span className="badge badge-neutral">Coming soon</span>
            </div>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
