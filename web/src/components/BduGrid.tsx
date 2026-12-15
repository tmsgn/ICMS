import React from "react";
import { ClassPlacement, PublicGridCell, PublicSectionTimetable } from "../api/client";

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

export function placementKey(p: Pick<ClassPlacement, "session_code" | "occurrence">): string {
  return `${p.session_code}#${p.occurrence}`;
}

interface BduPlacementGridProps {
  placements: ClassPlacement[];
  selectedKey?: string | null;
  onSelectPlacement?: (p: ClassPlacement) => void;
  title?: string;
}

export function BduPlacementGrid({
  placements,
  selectedKey,
  onSelectPlacement,
  title,
}: BduPlacementGridProps) {
  // Determine which days to show (Mon-Fri plus Sat if any placement uses day 6)
  const hasSaturday = placements.some((p) => p.day === 6);
  const days = hasSaturday ? [...BDU_DAYS, { num: 6, name: "Saturday" }] : BDU_DAYS;

  // Map (day, blockStartMin) -> placements starting at that block, plus covered slots
  const startingAt = new Map<string, ClassPlacement[]>();
  const coveredBySpan = new Set<string>();

  for (const p of placements) {
    const startKey = `${p.day}:${p.start}`;
    const list = startingAt.get(startKey) ?? [];
    list.push(p);
    startingAt.set(startKey, list);
  }

  // Only merge rowspan when a single placement starts in a cell and doesn't collide with another starting inside its span
  const spanMap = new Map<string, number>();
  for (const [key, list] of startingAt.entries()) {
    if (list.length === 1) {
      const p = list[0];
      const periods = Math.max(1, Math.round((p.end - p.start) / 60));
      let canMerge = true;
      for (let i = 1; i < periods; i++) {
        const nextStart = p.start + i * 60;
        const block = BDU_BLOCKS.find((b) => b.startMin === nextStart);
        if (!block || block.kind === "lunch" || startingAt.has(`${p.day}:${nextStart}`)) {
          canMerge = false;
          break;
        }
      }
      if (canMerge && periods > 1) {
        spanMap.set(key, periods);
        for (let i = 1; i < periods; i++) {
          coveredBySpan.add(`${p.day}:${p.start + i * 60}`);
        }
      }
    }
  }

  return (
    <div className="bdu-grid-wrap">
      {title && (
        <div style={{ fontWeight: 700, marginBottom: 8, fontSize: "0.96rem" }}>{title}</div>
      )}
      <table className="bdu-grid" aria-label={title || "BDU Timetable Grid"}>
        <thead>
          <tr>
            <th className="bdu-time-col">Time (EC)</th>
            {days.map((d) => (
              <th key={d.num}>{d.name}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {BDU_BLOCKS.map((block) => {
            if (block.kind === "lunch") {
              return (
                <tr key={block.code} className="bdu-lunch-row">
                  <td className="bdu-time-col">{block.ethiopianLabel}</td>
                  <td colSpan={days.length}>Lunch Break</td>
                </tr>
              );
            }

            return (
              <tr key={block.code}>
                <td className="bdu-time-col">
                  <div>{block.ethiopianLabel}</div>
                  <div style={{ fontSize: "0.72rem", color: "var(--text-muted)", fontFamily: "var(--font-sans)" }}>
                    {block.code}
                  </div>
                </td>
                {days.map((d) => {
                  const cellKey = `${d.num}:${block.startMin}`;
                  if (coveredBySpan.has(cellKey)) {
                    return null;
                  }
                  const items = startingAt.get(cellKey) ?? [];
                  if (items.length === 0) {
                    return <td key={cellKey} />;
                  }
                  const rowSpan = spanMap.get(cellKey) ?? 1;
                  const isSelected = items.some((p) => placementKey(p) === selectedKey);
                  return (
                    <td
                      key={cellKey}
                      rowSpan={rowSpan}
                      className={`bdu-cell-session ${
                        onSelectPlacement ? "bdu-cell-clickable" : ""
                      } ${isSelected ? "bdu-cell-selected" : ""}`}
                      onClick={() => {
                        if (onSelectPlacement && items[0]) {
                          onSelectPlacement(items[0]);
                        }
                      }}
                    >
                      {items.map((p) => (
                        <div
                          key={placementKey(p)}
                          onClick={(e) => {
                            if (onSelectPlacement && items.length > 1) {
                              e.stopPropagation();
                              onSelectPlacement(p);
                            }
                          }}
                          style={
                            items.length > 1
                              ? {
                                  borderBottom: "1px dashed var(--border)",
                                  padding: "3px 0",
                                }
                              : undefined
                          }
                        >
                          <div className="bdu-cell-line-bold">{p.session_code}</div>
                          <div style={{ fontSize: "0.8rem" }}>{p.room_code}</div>
                          {p.occurrence > 0 && (
                            <div style={{ fontSize: "0.72rem", color: "var(--text-muted)" }}>
                              occ #{p.occurrence}
                            </div>
                          )}
                        </div>
                      ))}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function BduPublicGrid({ timetable }: { timetable: PublicSectionTimetable }) {
  return (
    <div className="bdu-grid-wrap">
      <table
        className="bdu-grid"
        aria-label={`${timetable.section.display_name} Timetable`}
      >
        <thead>
          <tr>
            <th className="bdu-time-col">Time</th>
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
                    return (
                      <td
                        key={cIdx}
                        rowSpan={cell.rowspan ?? 1}
                        colSpan={cell.colspan ?? 1}
                        className="bdu-cell-session"
                      >
                        {(cell.lines ?? []).map((line, lIdx) =>
                          line === "" ? (
                            <hr
                              key={lIdx}
                              style={{
                                border: 0,
                                borderTop: "1px dashed var(--border)",
                                margin: "4px 0",
                              }}
                            />
                          ) : (
                            <div
                              key={lIdx}
                              className={lIdx === 0 ? "bdu-cell-line-bold" : undefined}
                            >
                              {line}
                            </div>
                          )
                        )}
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
  );
}
