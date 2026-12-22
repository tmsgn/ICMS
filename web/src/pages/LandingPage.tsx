import React from "react";
import { Link } from "react-router-dom";
import {
  BedDouble,
  CheckCircle2,
  ClipboardList,
  Printer,
  Smartphone,
  UtensilsCrossed,
} from "lucide-react";
import { PublicLayout } from "../components/PublicLayout";
import { useDocumentTitle } from "../components/ui";

export function LandingPage() {
  useDocumentTitle("Campus Portal");

  return (
    <PublicLayout>
      <section className="landing-hero" aria-labelledby="landing-hero-title">
        <div className="landing-hero-copy">
          <div className="landing-kicker">
            <span className="landing-kicker-dot" aria-hidden="true" />
            <span>Bahir Dar University, Academic Operations</span>
          </div>

          <h1 id="landing-hero-title" className="hero-title">
            Official class timetables and campus operations
          </h1>

          <p className="hero-lead">
            Students check published class schedules in Ethiopian local time without creating an
            account. Staff offices import term workbooks, validate constraints, and release official
            schedules from one workspace.
          </p>

          <div className="hero-actions">
            <Link to="/timetable" className="btn btn-lg btn-primary">
              View Published Timetable
            </Link>
            <Link to="/exams" className="btn btn-lg">
              View Exam Schedule
            </Link>
            <Link to="/login" className="btn btn-lg">
              Staff Sign In
            </Link>
          </div>

          <div className="hero-facts" aria-label="Schedule specifications">
            <div>
              <div className="hero-fact-value">10 periods</div>
              <div className="hero-fact-label">Ethiopian local clock</div>
            </div>
            <div>
              <div className="hero-fact-value">18 rule checks</div>
              <div className="hero-fact-label">Verified before release</div>
            </div>
            <div>
              <div className="hero-fact-value">No login</div>
              <div className="hero-fact-label">Direct student access</div>
            </div>
          </div>
        </div>

        {/* Live-coded Product Preview Moment */}
        <div className="preview-window" aria-label="Sample published class timetable preview">
          <div className="preview-window-bar">
            <div>
              <div className="preview-window-title">Computer Science — Year 2, Section A</div>
              <div className="preview-window-sub">Semester I · Official BDU 10-period grid</div>
            </div>
            <span className="badge badge-success">
              <span className="status-dot" />
              Published
            </span>
          </div>

          <table className="preview-schedule" aria-hidden="true">
            <thead>
              <tr>
                <th style={{ width: 88 }}>Time (EC)</th>
                <th className="preview-col-hide-sm">Monday</th>
                <th>Tuesday</th>
                <th className="preview-col-hide-sm">Thursday</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="preview-time-cell">
                  2:00–2:50
                  <span className="preview-time-code">P1 – P2</span>
                </td>
                <td className="preview-col-hide-sm" />
                <td>
                  <div className="preview-slot preview-slot-lab">
                    <div className="preview-slot-course">Fundamentals of Programming II</div>
                    <div className="preview-slot-meta">Lab · Advanced Lab</div>
                  </div>
                </td>
                <td className="preview-col-hide-sm">
                  <div className="preview-slot preview-slot-lab">
                    <div className="preview-slot-course">Database Systems</div>
                    <div className="preview-slot-meta">Lab G2 · DB Lab</div>
                  </div>
                </td>
              </tr>
              <tr>
                <td className="preview-time-cell">
                  3:50–4:30
                  <span className="preview-time-code">P3 – P5</span>
                </td>
                <td className="preview-col-hide-sm">
                  <div className="preview-slot">
                    <div className="preview-slot-course">Economics</div>
                    <div className="preview-slot-meta">Lec · NDB-6</div>
                  </div>
                </td>
                <td>
                  <div className="preview-slot preview-slot-tut">
                    <div className="preview-slot-course">Probability &amp; Statistics</div>
                    <div className="preview-slot-meta">Tut · NDC-11</div>
                  </div>
                </td>
                <td className="preview-col-hide-sm">
                  <div className="preview-slot preview-slot-lab">
                    <div className="preview-slot-course">Database Systems</div>
                    <div className="preview-slot-meta">Lab G1 · DB Lab</div>
                  </div>
                </td>
              </tr>
              <tr className="preview-lunch-row">
                <td colSpan={4}>6:30–7:30 — Lunch break</td>
              </tr>
              <tr>
                <td className="preview-time-cell">
                  7:35–8:25
                  <span className="preview-time-code">P6 – P7</span>
                </td>
                <td className="preview-col-hide-sm">
                  <div className="preview-slot">
                    <div className="preview-slot-course">Fundamentals of Programming II</div>
                    <div className="preview-slot-meta">Lec · NDB-3</div>
                  </div>
                </td>
                <td>
                  <div className="preview-slot preview-slot-lab">
                    <div className="preview-slot-course">Data Communication</div>
                    <div className="preview-slot-meta">Lab G2 · Data Lab</div>
                  </div>
                </td>
                <td className="preview-col-hide-sm">
                  <div className="preview-slot">
                    <div className="preview-slot-course">Inclusiveness</div>
                    <div className="preview-slot-meta">Lec · NDB-9</div>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>

          <div className="preview-window-foot">
            <span>0 clashes across rooms, instructors, and lab groups</span>
            <span className="mono">A4 landscape print ready</span>
          </div>
        </div>
      </section>

      <section aria-label="System highlights" className="capability-band">
        <article className="capability-col">
          <div className="capability-head">
            <Smartphone size={16} strokeWidth={1.5} aria-hidden="true" />
            <h2>Readable on any device</h2>
          </div>
          <p>
            Select a department and section to inspect the weekly grid. On phones, schedules switch
            automatically to a day-by-day agenda without pinching or sideways scrolling.
          </p>
        </article>

        <article className="capability-col">
          <div className="capability-head">
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
            <h2>Verified before publication</h2>
          </div>
          <p>
            Every draft passes automated clash checks for rooms, instructors, student lab groups,
            and Ethiopian-clock teaching bands before it can be released to students.
          </p>
        </article>

        <article className="capability-col">
          <div className="capability-head">
            <Printer size={16} strokeWidth={1.5} aria-hidden="true" />
            <h2>Noticeboard and print ready</h2>
          </div>
          <p>
            Print any section schedule directly from the browser in landscape A4, or export official
            faculty PDF and Excel sheets from the staff portal.
          </p>
        </article>
      </section>

      <section aria-label="Campus modules" className="office-ledger">
        <div className="ledger-panel">
          <div className="card-header">
            <h2 className="card-title">For Students</h2>
            <span className="badge badge-success">No login required</span>
          </div>
          <p style={{ margin: "0 0 20px", color: "var(--text-secondary)", fontSize: "0.875rem", lineHeight: 1.6 }}>
            Students do not need an ICMS account. Only official, officer-published class timetables
            appear on the public timetable page; drafts remain internal to staff offices.
          </p>
          <Link to="/timetable" className="btn btn-sm btn-primary">
            Open Class Timetable
          </Link>
        </div>

        <div className="ledger-panel">
          <div className="card-header">
            <h2 className="card-title">Campus Office Modules</h2>
            <span className="mono" style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
              Staff access
            </span>
          </div>
          <div className="ledger-list">
            <div className="ledger-row">
              <span className="ledger-row-main">
                <ClipboardList size={16} strokeWidth={1.5} aria-hidden="true" />
                <span style={{ fontWeight: 500 }}>Timetable &amp; Exam Scheduling</span>
              </span>
              <span className="badge badge-success">
                <span className="status-dot" />
                Live
              </span>
            </div>
            <div className="ledger-row ledger-row-muted">
              <span className="ledger-row-main">
                <BedDouble size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Dormitory Allocation</span>
              </span>
              <span className="mono" style={{ fontSize: "0.75rem" }}>
                Coming soon
              </span>
            </div>
            <div className="ledger-row ledger-row-muted">
              <span className="ledger-row-main">
                <UtensilsCrossed size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Cafeteria Gate Check-In</span>
              </span>
              <span className="mono" style={{ fontSize: "0.75rem" }}>
                Coming soon
              </span>
            </div>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
