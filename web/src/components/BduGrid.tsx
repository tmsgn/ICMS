import React, { useMemo, useState } from "react";
import {
  OfficerGridCell,
  OfficerGridEntry,
  OfficerGridResponse,
  PublicGridCell,
  PublicSectionTimetable,
} from "../api/client";

export interface BduBlockDef {
  code: string;
  startMin: number;
  endMin: number;
  ethiopianLabel: string;
  kind: "teaching" | "lunch";
}

export const BDU_BLOCKS: BduBlockDef[] = [
  { code: "P1", startMin: 480, endMin: 540, ethiopianLabel: "2:00-2:50", kind: "teaching" },
  { code: "P2", startMin: 540, endMin: 600, ethiopianLabel: "2:55-3:45", kind: "teaching" },
  { code: "P3", startMin: 600, endMin: 660, ethiopianLabel: "3:50-4:30", kind: "teaching" },
  { code: "P4", startMin: 660, endMin: 720, ethiopianLabel: "4:35-5:25", kind: "teaching" },
  { code: "P5", startMin: 720, endMin: 780, ethiopianLabel: "5:30-6:20", kind: "teaching" },
  { code: "LUNCH", startMin: 780, endMin: 840, ethiopianLabel: "6:30-7:30", kind: "lunch" },
  { code: "P6", startMin: 840, endMin: 900, ethiopianLabel: "7:35-8:25", kind: "teaching" },
  { code: "P7", startMin: 900, endMin: 960, ethiopianLabel: "8:30-9:20", kind: "teaching" },
  { code: "P8", startMin: 960, endMin: 1020, ethiopianLabel: "9:25-10:15", kind: "teaching" },
  { code: "P9", startMin: 1020, endMin: 1080, ethiopianLabel: "10:20-11:10", kind: "teaching" },
  { code: "P10", startMin: 1080, endMin: 1140, ethiopianLabel: "11:15-12:05", kind: "teaching" },
];

export const BDU_TEACHING_BLOCKS = BDU_BLOCKS.filter((b) => b.kind === "teaching");

export const BDU_DAYS: Array<{ num: number; name: string }> = [
  { num: 1, name: "Monday" },
  { num: 2, name: "Tuesday" },
  { num: 3, name: "Wednesday" },
  { num: 4, name: "Thursday" },
  { num: 5, name: "Friday" },
];

export function blockCodeForStartMinute(startMin: number): string {
  const found = BDU_TEACHING_BLOCKS.find((b) => b.startMin === startMin);
  return found ? found.code : "P1";
}

export function entryKey(p: { session_code: string; occurrence: number }): string {
  return `${p.session_code}#${p.occurrence}`;
}

function sessionToneClass(typeOrLines: string | string[]): string {
  const text = Array.isArray(typeOrLines) ? typeOrLines.join(" ").toLowerCase() : typeOrLines.toLowerCase();
  if (/\blab\b/.test(text)) return "bdu-cell-lab";
  if (/\btut\b|\btutorial\b/.test(text) && !/\blec\b/.test(text)) return "bdu-cell-tut";
  return "bdu-cell-lec";
}

function agendaToneClass(lines: string[]): string {
  const text = lines.join(" ").toLowerCase();
  if (/\blab\b/.test(text)) return "agenda-card-lab";
  if (/\btut\b|\btutorial\b/.test(text) && !/\blec\b/.test(text)) return "agenda-card-tut";
  return "";
}

export function GridLegend() {
  return (
    <div className="grid-legend no-print" aria-label="Session type legend">
      <span className="legend-item">
        <span className="legend-swatch" style={{ background: "var(--lec-border)" }} />
        Lecture
      </span>
      <span className="legend-item">
        <span className="legend-swatch" style={{ background: "var(--tut-border)" }} />
        Tutorial
      </span>
      <span className="legend-item">
        <span className="legend-swatch" style={{ background: "var(--lab-border)" }} />
        Lab
      </span>
    </div>
  );
}

/* ==========================================================================
   Officer BDU Grid (uses GET /timetable/versions/{id}/grid)
   ========================================================================== */

interface BduOfficerGridProps {
  grid: OfficerGridResponse;
  selectedKey?: string | null;
  onSelectEntry?: (entry: OfficerGridEntry) => void;
}

export const BduOfficerGrid = React.memo(function BduOfficerGrid({
  grid,
  selectedKey,
  onSelectEntry,
}: BduOfficerGridProps) {
  return (
    <div>
      <GridLegend />
      <div className="bdu-grid-wrap">
        <table className="bdu-grid" aria-label={`${grid.label} Timetable`}>
          <thead>
            <tr>
              <th className="bdu-time-col">Time (EC)</th>
              {grid.days.map((day) => (
                <th key={day}>{day}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {grid.rows.map((row, rIdx) => {
              const isLunch = row.some((c) => c.type === "lunch");
              return (
                <tr key={rIdx} className={isLunch ? "bdu-lunch-row" : undefined}>
                  {row.map((cell: OfficerGridCell, cIdx: number) => {
                    if (cell.type === "time") {
                      return (
                        <td key={cIdx} className="bdu-time-col">
                          <div>{cell.label || cell.time}</div>
                          {cell.code && <div className="bdu-period-code">{cell.code}</div>}
                        </td>
                      );
                    }
                    if (cell.type === "lunch") {
                      const text = cell.time
                        ? `${cell.time} — ${cell.label || "Lunch break"}`
                        : cell.label || "Lunch break";
                      return (
                        <td key={cIdx} colSpan={cell.colspan ?? grid.days.length + 1}>
                          {text}
                        </td>
                      );
                    }
                    if (cell.type === "session") {
                      const entries = cell.entries ?? [];
                      const firstEntry = entries[0];
                      const tone = firstEntry
                        ? sessionToneClass(firstEntry.session_type)
                        : sessionToneClass(cell.lines ?? []);
                      const isSelected = entries.some((e) => entryKey(e) === selectedKey);

                      return (
                        <td
                          key={cIdx}
                          rowSpan={cell.rowspan ?? 1}
                          colSpan={cell.colspan ?? 1}
                          className={`bdu-cell-session ${tone} ${
                            onSelectEntry ? "bdu-cell-clickable" : ""
                          } ${isSelected ? "bdu-cell-selected" : ""}`}
                          onClick={() => {
                            if (onSelectEntry && firstEntry) onSelectEntry(firstEntry);
                          }}
                        >
                          {entries.map((entry) => (
                            <div
                              key={entryKey(entry)}
                              className="cell-entry"
                              onClick={(e) => {
                                if (onSelectEntry && entries.length > 1) {
                                  e.stopPropagation();
                                  onSelectEntry(entry);
                                }
                              }}
                            >
                              <div className="cell-course">{entry.course_name}</div>
                              <div className="cell-tags">
                                {entry.session_type && (
                                  <span className="cell-tag">{entry.session_type}</span>
                                )}
                                {entry.group && <span className="cell-tag">{entry.group}</span>}
                                {grid.kind !== "room" && (
                                  <span className="cell-room">{entry.room_display}</span>
                                )}
                              </div>
                              {grid.kind !== "teacher" && entry.teachers.length > 0 && (
                                <div className="cell-meta">{entry.teachers.join(", ")}</div>
                              )}
                              {grid.kind !== "section" && entry.sections.length > 0 && (
                                <div className="cell-meta">{entry.sections.join(", ")}</div>
                              )}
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
});

/* ==========================================================================
   Public Desktop BDU Grid & Mobile Day-by-Day Agenda
   ========================================================================== */

interface DayAgendaItem {
  timeRange: string;
  isLunch?: boolean;
  lines: string[];
  rowIndex: number;
}

function extractPublicDayAgenda(timetable: PublicSectionTimetable): Record<string, DayAgendaItem[]> {
  const days = timetable.days;
  const result: Record<string, DayAgendaItem[]> = {};
  for (const d of days) result[d] = [];

  // Map row index -> time label for computing multi-period end times
  const rowTimeLabels: string[] = timetable.rows.map((row) => {
    const timeCell = row.find((c) => c.type === "time");
    if (timeCell) return timeCell.label || timeCell.time || "";
    const lunchCell = row.find((c) => c.type === "lunch");
    return lunchCell?.time || "";
  });

  // Track occupied (rowIdx, dayCol) cells so we accurately align sparse rowspan rows
  const occupied = new Set<string>();

  timetable.rows.forEach((row, rIdx) => {
    const lunchCell = row.find((c) => c.type === "lunch");
    if (lunchCell) {
      for (const d of days) {
        result[d].push({
          timeRange: lunchCell.time || "6:30-7:30",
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

      if (cell.type === "session") {
        const startLabel = rowTimeLabels[rIdx] || "";
        const endLabel = rowTimeLabels[Math.min(rowTimeLabels.length - 1, rIdx + rowspan - 1)] || startLabel;
        const startPart = startLabel.split("-")[0] || startLabel;
        const endPart = endLabel.split("-")[1] || endLabel;
        const timeRange =
          rowspan > 1 && startPart && endPart ? `${startPart}-${endPart}` : startLabel;

        // Split stacked entries (separated by "") cleanly
        const rawLines = cell.lines ?? [];
        const groups: string[][] = [[]];
        for (const line of rawLines) {
          if (line === "") {
            groups.push([]);
          } else {
            groups[groups.length - 1].push(line);
          }
        }
        for (let cc = dayCol; cc < Math.min(days.length, dayCol + colspan); cc++) {
          const dayName = days[cc];
          for (const g of groups) {
            if (g.length > 0) {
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
  const jsDay = new Date().getDay(); // 0=Sun, 1=Mon..5=Fri
  if (jsDay >= 1 && jsDay <= days.length) return jsDay - 1;
  return 0;
}

export function BduPublicDayAgenda({ timetable }: { timetable: PublicSectionTimetable }) {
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
          fontSize: "0.8rem",
          color: "var(--text-muted)",
          marginBottom: 10,
          display: "flex",
          justifyContent: "space-between",
        }}
      >
        <strong>{activeDay}</strong>
        <span>
          {classCount} {classCount === 1 ? "session" : "sessions"}
        </span>
      </div>

      {classCount === 0 ? (
        <div className="empty-state" style={{ padding: "22px 16px" }}>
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
                  <span className="mono">{item.timeRange}</span> — {item.lines[0]}
                </div>
              );
            }
            return (
              <article key={`cls-${idx}`} className={`agenda-card ${agendaToneClass(item.lines)}`}>
                <div className="agenda-time">{item.timeRange} EC</div>
                <div className="cell-course">{item.lines[0]}</div>
                {item.lines.slice(1).map((line, lIdx) => (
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

export function BduPublicGrid({ timetable }: { timetable: PublicSectionTimetable }) {
  return (
    <div>
      <GridLegend />
      <div className="bdu-grid-wrap">
        <table className="bdu-grid" aria-label={`${timetable.section.display_name} Timetable`}>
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
                    if (cell.type === "session") {
                      const rawLines = cell.lines ?? [];
                      const tone = sessionToneClass(rawLines);
                      const groups: string[][] = [[]];
                      for (const line of rawLines) {
                        if (line === "") groups.push([]);
                        else groups[groups.length - 1].push(line);
                      }
                      return (
                        <td
                          key={cIdx}
                          rowSpan={cell.rowspan ?? 1}
                          colSpan={cell.colspan ?? 1}
                          className={`bdu-cell-session ${tone}`}
                        >
                          {groups.map((lines, gIdx) => (
                            <div key={gIdx} className="cell-entry">
                              {lines.map((line, lIdx) => (
                                <div
                                  key={lIdx}
                                  className={lIdx === 0 ? "cell-course" : "cell-meta"}
                                >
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
