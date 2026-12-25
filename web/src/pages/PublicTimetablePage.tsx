import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { CalendarOff, ChevronDown, ChevronUp, Columns3, List, Printer } from "lucide-react";
import { api, ApiError, PublicGridCell, PublicSectionTimetable } from "../api/client";
import { GridLegend } from "../components/BduGrid";
import { PublicLayout } from "../components/PublicLayout";
import { EmptyState, useDocumentTitle } from "../components/ui";
import { formatLocalDate } from "../utils/datetime";

type SessionTone = "lec" | "tut" | "lab";

const LAB_TYPE_RE = /^(lab|laboratory|prac|practical)$/i;
const TUT_TYPE_RE = /^(tut|tutorial)$/i;
const LEC_TYPE_RE = /^(lec|lecture|lec\s*(\+|&|and)\s*tut|lec_tut)$/i;
const GROUP_TOKEN_RE = /^(g\d+|group\s*\d+|gr\.?\s*\d+)$/i;

function isPracticalToken(raw: string): boolean {
  return /\bprac\b|\bpractical\b/i.test(raw);
}

interface ParsedPublicEntry {
  course: string;
  sessionType: string | null;
  group: string | null;
  room: string | null;
  instructor: string | null;
  extra: string[];
  tone: SessionTone;
}

function parsePublicEntry(lines: string[]): ParsedPublicEntry {
  const clean = lines.map((l) => l.trim()).filter(Boolean);
  const course = clean[0] ?? "";
  const second = clean[1] ?? "";

  if (LAB_TYPE_RE.test(second)) {
    const rest = clean.slice(2);
    let group: string | null = null;
    let cursor = 0;
    if (rest[cursor] && GROUP_TOKEN_RE.test(rest[cursor])) {
      group = rest[cursor];
      cursor += 1;
    }
    const room = rest[cursor] ?? null;
    const instructor = rest[cursor + 1] ?? null;
    const extra = rest.slice(cursor + 2);
    return { course, sessionType: second, group, room, instructor, extra, tone: "lab" };
  }

  if (TUT_TYPE_RE.test(second) || LEC_TYPE_RE.test(second)) {
    const tone: SessionTone = TUT_TYPE_RE.test(second) ? "tut" : "lec";
    const rest = clean.slice(2);
    if (rest.length >= 2) {
      return {
        course,
        sessionType: second,
        group: null,
        instructor: rest[0] || null,
        room: rest[1] || null,
        extra: rest.slice(2),
        tone,
      };
    }
    return {
      course,
      sessionType: second,
      group: null,
      instructor: null,
      room: rest[0] ?? null,
      extra: [],
      tone,
    };
  }

  // Fallback for compact payloads without explicit type line (e.g. [Course, Teacher, Room] or [Course, Room])
  const rest = clean.slice(1);
  if (rest.length === 1) {
    return {
      course,
      sessionType: null,
      group: null,
      instructor: null,
      room: rest[0],
      extra: [],
      tone: "lec",
    };
  }
  return {
    course,
    sessionType: null,
    group: null,
    instructor: rest[0] ?? null,
    room: rest[1] ?? null,
    extra: rest.slice(2),
    tone: "lec",
  };
}

function splitEntryGroups(rawLines: string[]): string[][] {
  const groups: string[][] = [[]];
  for (const line of rawLines) {
    if (line === "") {
      groups.push([]);
    } else {
      groups[groups.length - 1].push(line);
    }
  }
  return groups.filter((g) => g.length > 0);
}

function toneCellClass(tone: SessionTone): string {
  if (tone === "lab") return "bdu-cell-lab";
  if (tone === "tut") return "bdu-cell-tut";
  return "bdu-cell-lec";
}

function toneAgendaClass(tone: SessionTone): string {
  if (tone === "lab") return "agenda-card-lab";
  if (tone === "tut") return "agenda-card-tut";
  return "agenda-card-lec";
}

interface DayAgendaItem {
  timeRange: string;
  isLunch?: boolean;
  isReserved?: boolean;
  lines: string[];
  rowIndex: number;
}

function extractPublicDayAgenda(timetable: PublicSectionTimetable): Record<string, DayAgendaItem[]> {
  const days = timetable.days;
  const result: Record<string, DayAgendaItem[]> = {};
  for (const d of days) result[d] = [];

  const rowTimeLabels: string[] = timetable.rows.map((row) => {
    const timeCell = row.find((c) => c.type === "time");
    if (timeCell) return timeCell.label || timeCell.time || "";
    const lunchCell = row.find((c) => c.type === "lunch");
    return lunchCell?.time || "";
  });

  const occupied = new Set<string>();

  timetable.rows.forEach((row, rIdx) => {
    const lunchCell = row.find((c) => c.type === "lunch");
    if (lunchCell) {
      for (const d of days) {
        result[d].push({
          timeRange: lunchCell.time || "",
          isLunch: true,
          lines: [lunchCell.label || "Lunch break"],
          rowIndex: rIdx,
        });
      }
      return;
    }

    let dayCol = 0;
    for (const cell of row) {
      if (cell.type === "time") continue;
      while (dayCol < days.length && occupied.has(`${rIdx}:${dayCol}`)) {
        dayCol += 1;
      }
      if (dayCol >= days.length) break;

      const rowspan = cell.rowspan ?? 1;
      const colspan = cell.colspan ?? 1;
      for (let rr = rIdx; rr < rIdx + rowspan; rr++) {
        for (let cc = dayCol; cc < dayCol + colspan; cc++) {
          occupied.add(`${rr}:${cc}`);
        }
      }

      if (cell.type === "session" || cell.type === "reserved") {
        const startLabel = rowTimeLabels[rIdx] || "";
        const endLabel =
          rowTimeLabels[Math.min(rowTimeLabels.length - 1, rIdx + rowspan - 1)] || startLabel;
        const startPart = startLabel.split("-")[0] || startLabel;
        const endPart = endLabel.split("-")[1] || endLabel;
        const timeRange =
          rowspan > 1 && startPart && endPart ? `${startPart}-${endPart}` : startLabel;

        if (cell.type === "reserved") {
          const resLabel = cell.label || cell.lines?.[0] || "Reserved";
          for (let cc = dayCol; cc < Math.min(days.length, dayCol + colspan); cc++) {
            result[days[cc]].push({
              timeRange,
              isReserved: true,
              lines: [resLabel],
              rowIndex: rIdx,
            });
          }
        } else {
          const groups = splitEntryGroups(cell.lines ?? []);
          for (let cc = dayCol; cc < Math.min(days.length, dayCol + colspan); cc++) {
            const dayName = days[cc];
            for (const g of groups) {
              result[dayName].push({ timeRange, lines: g, rowIndex: rIdx });
            }
          }
        }
      }
      dayCol += colspan;
    }
  });

  return result;
}

function defaultDayIndex(days: string[]): number {
  const jsDay = new Date().getDay();
  if (jsDay >= 1 && jsDay <= days.length) return jsDay - 1;
  return 0;
}

function PublicScheduleGrid({ timetable }: { timetable: PublicSectionTimetable }) {
  const showReserved = useMemo(
    () => timetable.rows.some((row) => row.some((c) => c.type === "reserved")),
    [timetable.rows]
  );
  const isSixDay = timetable.days.length >= 6;

  return (
    <div>
      <GridLegend showReserved={showReserved} />
      <div className="bdu-grid-wrap">
        <table
          className={`bdu-grid${isSixDay ? " bdu-grid-6day" : ""}`}
          aria-label={`${timetable.section.display_name} Timetable`}
        >
          <thead>
            <tr>
              <th className="bdu-time-col">Time (EC)</th>
              {timetable.days.map((day) => (
                <th key={day}>{day}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {timetable.rows.map((row, rIdx) => {
              const isLunch = row.some((c) => c.type === "lunch");
              return (
                <tr key={rIdx} className={isLunch ? "bdu-lunch-row" : undefined}>
                  {row.map((cell: PublicGridCell, cIdx: number) => {
                    if (cell.type === "time") {
                      return (
                        <td key={cIdx} className="bdu-time-col">
                          {cell.label || cell.time}
                        </td>
                      );
                    }
                    if (cell.type === "lunch") {
                      const text = cell.time
                        ? `${cell.time} — ${cell.label || "Lunch break"}`
                        : cell.label || "Lunch break";
                      return (
                        <td key={cIdx} colSpan={cell.colspan ?? timetable.days.length + 1}>
                          {text}
                        </td>
                      );
                    }
                    if (cell.type === "reserved") {
                      const resLabel = cell.label || cell.lines?.[0] || "Reserved";
                      return (
                        <td
                          key={cIdx}
                          rowSpan={cell.rowspan ?? 1}
                          colSpan={cell.colspan ?? 1}
                          className="bdu-cell-reserved"
                          aria-label={`Reserved slot: ${resLabel}`}
                        >
                          <div className="reserved-cell-label">{resLabel}</div>
                          <div className="reserved-cell-tag">Reserved</div>
                        </td>
                      );
                    }
                    if (cell.type === "session") {
                      const parsedEntries = splitEntryGroups(cell.lines ?? []).map(
                        parsePublicEntry
                      );
                      const cellTone: SessionTone = parsedEntries[0]?.tone ?? "lec";
                      return (
                        <td
                          key={cIdx}
                          rowSpan={cell.rowspan ?? 1}
                          colSpan={cell.colspan ?? 1}
                          className={`bdu-cell-session ${toneCellClass(cellTone)}`}
                        >
                          {parsedEntries.map((entry, gIdx) => (
                            <div key={gIdx} className="cell-entry">
                              <div className="cell-course">{entry.course}</div>
                              {(entry.sessionType || entry.group || entry.room) && (
                                <div className="cell-tags">
                                  {entry.sessionType && (
                                    <span
                                      className={`cell-tag cell-tag-type${
                                        isPracticalToken(entry.sessionType) ? " cell-tag-prac" : ""
                                      }`}
                                    >
                                      {entry.sessionType}
                                    </span>
                                  )}
                                  {entry.group && <span className="cell-tag">{entry.group}</span>}
                                  {entry.room && <span className="cell-room">{entry.room}</span>}
                                </div>
                              )}
                              {entry.instructor && (
                                <div className="cell-meta">{entry.instructor}</div>
                              )}
                              {entry.extra.map((line, eIdx) => (
                                <div key={eIdx} className="cell-meta">
                                  {line}
                                </div>
                              ))}
                            </div>
                          ))}
                        </td>
                      );
                    }
                    return (
                      <td
                        key={cIdx}
                        rowSpan={cell.rowspan ?? 1}
                        colSpan={cell.colspan ?? 1}
                      />
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function PublicDayAgenda({ timetable }: { timetable: PublicSectionTimetable }) {
  const agendaByDay = useMemo(() => extractPublicDayAgenda(timetable), [timetable]);
  const [activeIdx, setActiveIdx] = useState<number>(() => defaultDayIndex(timetable.days));
  const safeIdx = activeIdx < timetable.days.length ? activeIdx : 0;
  const activeDay = timetable.days[safeIdx] ?? timetable.days[0];
  const items = agendaByDay[activeDay] ?? [];
  const classCount = items.filter((i) => !i.isLunch).length;

  return (
    <div data-testid="public-mobile-agenda">
      <div className="agenda-day-tabs" role="tablist" aria-label="Select day of week">
        {timetable.days.map((day, idx) => (
          <button
            key={day}
            type="button"
            role="tab"
            aria-selected={idx === safeIdx}
            className="agenda-day-btn"
            onClick={() => setActiveIdx(idx)}
          >
            {day.slice(0, 3)}
          </button>
        ))}
      </div>

      <div
        style={{
          fontSize: "0.875rem",
          color: "var(--text-muted)",
          marginBottom: 10,
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
        }}
      >
        <strong style={{ color: "var(--text)" }}>{activeDay}</strong>
        <span className="mono" style={{ fontSize: "0.8125rem" }}>
          {classCount} {classCount === 1 ? "session" : "sessions"}
        </span>
      </div>

      {classCount === 0 ? (
        <div className="empty-state" style={{ padding: "24px 16px" }}>
          <h3 className="empty-state-title">No classes scheduled</h3>
          <p className="empty-state-desc">
            There are no scheduled classes for this section on {activeDay}.
          </p>
        </div>
      ) : (
        <div className="agenda-list">
          {items.map((item, idx) => {
            if (item.isLunch) {
              return (
                <div key={`lunch-${idx}`} className="agenda-card agenda-card-lunch">
                  {item.timeRange ? (
                    <>
                      <span className="mono">{item.timeRange}</span> — {item.lines[0]}
                    </>
                  ) : (
                    item.lines[0]
                  )}
                </div>
              );
            }
            if (item.isReserved) {
              return (
                <article key={`res-${idx}`} className="agenda-card agenda-card-reserved">
                  <div className="agenda-card-header">
                    <span className="agenda-time">{item.timeRange} EC</span>
                    <span className="reserved-cell-tag" style={{ marginTop: 0 }}>
                      Reserved
                    </span>
                  </div>
                  <div className="agenda-course">{item.lines[0]}</div>
                </article>
              );
            }
            const entry = parsePublicEntry(item.lines);
            return (
              <article
                key={`cls-${idx}`}
                className={`agenda-card ${toneAgendaClass(entry.tone)}`}
              >
                <div className="agenda-card-header">
                  <span className="agenda-time">{item.timeRange} EC</span>
                  {(entry.sessionType || entry.group || entry.room) && (
                    <div className="cell-tags">
                      {entry.sessionType && (
                        <span
                          className={`cell-tag cell-tag-type${
                            isPracticalToken(entry.sessionType) ? " cell-tag-prac" : ""
                          }`}
                        >
                          {entry.sessionType}
                        </span>
                      )}
                      {entry.group && <span className="cell-tag">{entry.group}</span>}
                      {entry.room && <span className="cell-room">{entry.room}</span>}
                    </div>
                  )}
                </div>
                <div className="agenda-course">{entry.course}</div>
                {entry.instructor && <div className="cell-meta">{entry.instructor}</div>}
                {entry.extra.map((line, lIdx) => (
                  <div key={lIdx} className="cell-meta">
                    {line}
                  </div>
                ))}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function PublicTimetablePage() {
  useDocumentTitle("Published Class Timetable");

  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedFacultyCode, setSelectedFacultyCode] = useState<string>(
    () => searchParams.get("faculty") ?? ""
  );
  const [selectedDeptCode, setSelectedDeptCode] = useState<string>(
    () => searchParams.get("dept") ?? ""
  );
  const [selectedSectionCode, setSelectedSectionCode] = useState<string>(
    () => searchParams.get("section") ?? ""
  );
  const [forceWeekOnMobile, setForceWeekOnMobile] = useState(false);
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);

  const facultiesQuery = useQuery({
    queryKey: ["public", "timetable", "faculties"],
    queryFn: () => api.listPublicFaculties(),
    retry: false,
  });

  const faculties = facultiesQuery.data ?? [];
  const hasFaculties = faculties.length > 0;
  const effectiveFacultyCode = hasFaculties
    ? faculties.some((f) => f.code === selectedFacultyCode)
      ? selectedFacultyCode
      : faculties[0].code
    : undefined;

  useEffect(() => {
    if (faculties.length === 0) return;
    if (!selectedFacultyCode || !faculties.some((f) => f.code === selectedFacultyCode)) {
      setSelectedFacultyCode(faculties[0].code);
      if (selectedFacultyCode) {
        setSelectedDeptCode("");
        setSelectedSectionCode("");
      }
    }
  }, [faculties, selectedFacultyCode]);

  const deptsEnabled =
    facultiesQuery.isError ||
    (facultiesQuery.isSuccess && (!hasFaculties || Boolean(effectiveFacultyCode)));

  const deptsQuery = useQuery({
    queryKey: ["public", "timetable", "departments", effectiveFacultyCode ?? null],
    queryFn: () => api.listPublicDepartments(effectiveFacultyCode),
    enabled: deptsEnabled,
    retry: false,
  });

  const departments = deptsQuery.data ?? [];
  const activeDept = departments.find((d) => d.code === selectedDeptCode) ?? null;
  const sections = activeDept?.sections ?? [];
  const activeSection = sections.find((s) => s.code === selectedSectionCode) ?? null;
  const activeFaculty = faculties.find((f) => f.code === effectiveFacultyCode) ?? null;

  useEffect(() => {
    if (departments.length === 0) return;
    if (!selectedDeptCode || !departments.some((d) => d.code === selectedDeptCode)) {
      const first = departments[0];
      setSelectedDeptCode(first.code);
      setSelectedSectionCode(first.sections[0]?.code ?? "");
    }
  }, [departments, selectedDeptCode]);

  useEffect(() => {
    if (!activeDept) return;
    if (
      activeDept.sections.length > 0 &&
      !activeDept.sections.some((s) => s.code === selectedSectionCode)
    ) {
      setSelectedSectionCode(activeDept.sections[0].code);
    }
  }, [activeDept, selectedSectionCode]);

  // Sync resolved selection to URL query parameters for shareable links & bookmarks
  useEffect(() => {
    if (!activeDept || !activeSection) return;
    const currentFaculty = searchParams.get("faculty") ?? "";
    const currentDept = searchParams.get("dept") ?? "";
    const currentSection = searchParams.get("section") ?? "";
    const nextFaculty = effectiveFacultyCode ?? "";
    if (
      currentFaculty === nextFaculty &&
      currentDept === activeDept.code &&
      currentSection === activeSection.code
    ) {
      return;
    }
    const next = new URLSearchParams();
    if (nextFaculty) next.set("faculty", nextFaculty);
    next.set("dept", activeDept.code);
    next.set("section", activeSection.code);
    setSearchParams(next, { replace: true });
  }, [effectiveFacultyCode, activeDept, activeSection, searchParams, setSearchParams]);

  const sectionQuery = useQuery({
    queryKey: [
      "public",
      "timetable",
      "section",
      effectiveFacultyCode ?? null,
      selectedDeptCode,
      selectedSectionCode,
    ],
    queryFn: () =>
      api.getPublicSectionTimetable(selectedDeptCode, selectedSectionCode, effectiveFacultyCode),
    enabled: Boolean(selectedDeptCode && selectedSectionCode),
    retry: false,
  });

  const isLoadingList = facultiesQuery.isLoading || (deptsEnabled && deptsQuery.isLoading);
  const isUnpublished404 =
    deptsQuery.isError &&
    deptsQuery.error instanceof ApiError &&
    deptsQuery.error.status === 404;
  const isEmptyPublished =
    !isLoadingList &&
    !deptsQuery.isError &&
    facultiesQuery.isSuccess &&
    faculties.length === 0 &&
    departments.length === 0;

  const hasActiveSelection = Boolean(activeDept && activeSection);
  const collapseMobilePicker = hasActiveSelection && !mobileFiltersOpen;

  const printAction = (
    <button
      type="button"
      className="btn btn-sm"
      onClick={() => window.print()}
      disabled={!sectionQuery.data}
    >
      <Printer size={15} strokeWidth={1.6} aria-hidden="true" />
      <span>Print</span>
    </button>
  );

  return (
    <PublicLayout headerActions={printAction}>
      <div className="page-header no-print">
        <div>
          <h1 className="page-title">Published Class Timetable</h1>
          <p className="page-subtitle">
            Official weekly class schedules in Ethiopian local time
          </p>
        </div>
      </div>

      {isLoadingList && (
        <div className="card">
          <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading published departments…</p>
        </div>
      )}

      {(isUnpublished404 || isEmptyPublished) && (
        <EmptyState
          testId="public-empty-state"
          icon={<CalendarOff size={20} strokeWidth={1.6} />}
          title="No published timetable yet"
          description="The timetable office has not published a class schedule for the current term yet. Check back once the schedule is released."
        />
      )}

      {deptsQuery.isError && !isUnpublished404 && (
        <div className="alert alert-error" role="alert">
          <div className="alert-body">
            Unable to load published timetable data right now. Try again shortly.
          </div>
        </div>
      )}

      {!isLoadingList && (hasFaculties || departments.length > 0) && (
        <>
          <section
            className={`public-picker-bar no-print${
              collapseMobilePicker ? " public-picker-collapsed" : ""
            }`}
            aria-label="Schedule Filters"
          >
            {hasActiveSelection && (
              <div className="public-filter-summary">
                <div style={{ minWidth: 0 }}>
                  <div className="public-filter-summary-text">
                    {activeDept?.name} · {activeSection?.display_name}
                  </div>
                  {activeFaculty && (
                    <div className="public-filter-summary-sub">{activeFaculty.name}</div>
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  aria-expanded={mobileFiltersOpen}
                  onClick={() => setMobileFiltersOpen((open) => !open)}
                >
                  <span>{mobileFiltersOpen ? "Done" : "Change"}</span>
                  {mobileFiltersOpen ? (
                    <ChevronUp size={15} strokeWidth={1.6} aria-hidden="true" />
                  ) : (
                    <ChevronDown size={15} strokeWidth={1.6} aria-hidden="true" />
                  )}
                </button>
              </div>
            )}

            <div className="public-picker-fields">
              {hasFaculties && (
                <div className="field">
                  <label htmlFor="public-faculty">Faculty</label>
                  <select
                    id="public-faculty"
                    className="select"
                    value={effectiveFacultyCode ?? ""}
                    onChange={(e) => {
                      setSelectedFacultyCode(e.target.value);
                      setSelectedDeptCode("");
                      setSelectedSectionCode("");
                    }}
                  >
                    {faculties.map((f) => (
                      <option key={f.code} value={f.code}>
                        {f.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="field">
                <label htmlFor="public-department">Department</label>
                <select
                  id="public-department"
                  className="select"
                  value={selectedDeptCode}
                  disabled={departments.length === 0}
                  onChange={(e) => {
                    const code = e.target.value;
                    setSelectedDeptCode(code);
                    const dept = departments.find((d) => d.code === code);
                    setSelectedSectionCode(dept?.sections[0]?.code ?? "");
                  }}
                >
                  {departments.map((d) => (
                    <option key={d.code} value={d.code}>
                      {d.name} ({d.sections.length}{" "}
                      {d.sections.length === 1 ? "section" : "sections"})
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label htmlFor="public-section">Section</label>
                <select
                  id="public-section"
                  className="select"
                  value={selectedSectionCode}
                  disabled={sections.length === 0}
                  onChange={(e) => {
                    setSelectedSectionCode(e.target.value);
                    setMobileFiltersOpen(false);
                  }}
                >
                  {sections.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.display_name} — Year {s.year} ({s.program})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {sections.length > 1 && sections.length <= 10 && (
              <div className="section-chips" role="group" aria-label="Quick section switcher">
                {sections.map((s) => {
                  const active = s.code === selectedSectionCode;
                  return (
                    <button
                      key={s.code}
                      type="button"
                      className={`section-chip${active ? " section-chip-active" : ""}`}
                      aria-pressed={active}
                      onClick={() => {
                        setSelectedSectionCode(s.code);
                        setMobileFiltersOpen(false);
                      }}
                    >
                      {s.display_name}
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          {sectionQuery.isLoading && (
            <div className="card">
              <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading section timetable…</p>
            </div>
          )}

          {sectionQuery.isError && (
            <div className="alert alert-error" role="alert">
              <div className="alert-body">
                Could not load the timetable for the selected section.
              </div>
            </div>
          )}

          {sectionQuery.data && (
            <section
              className={`card ${forceWeekOnMobile ? "public-force-week" : ""}`}
              data-testid="public-timetable-card"
            >
              <div className="card-header">
                <div>
                  <h2 className="card-title">
                    {sectionQuery.data.faculty?.name && (
                      <span>{sectionQuery.data.faculty.name} · </span>
                    )}
                    {sectionQuery.data.department.name} — {sectionQuery.data.section.display_name}
                  </h2>
                  <p className="card-desc">
                    {sectionQuery.data.term_name} · {sectionQuery.data.section.program} · Year{" "}
                    {sectionQuery.data.section.year}
                    {sectionQuery.data.published_at && (
                      <>
                        {" "}
                        · Published {formatLocalDate(sectionQuery.data.published_at)}
                      </>
                    )}
                  </p>
                </div>

                <div className="row no-print">
                  <span className="badge badge-success">
                    <span className="status-dot" aria-hidden="true" />
                    Published
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm mobile-only-inline"
                    onClick={() => setForceWeekOnMobile((v) => !v)}
                    aria-label={forceWeekOnMobile ? "Switch to day view" : "Switch to week grid"}
                  >
                    {forceWeekOnMobile ? (
                      <List size={15} strokeWidth={1.6} aria-hidden="true" />
                    ) : (
                      <Columns3 size={15} strokeWidth={1.6} aria-hidden="true" />
                    )}
                    <span>{forceWeekOnMobile ? "Day view" : "Week grid"}</span>
                  </button>
                </div>
              </div>

              <div className="public-desktop-grid">
                <PublicScheduleGrid timetable={sectionQuery.data} />
              </div>

              <div className="public-mobile-agenda">
                <PublicDayAgenda timetable={sectionQuery.data} />
              </div>
            </section>
          )}
        </>
      )}
    </PublicLayout>
  );
}
