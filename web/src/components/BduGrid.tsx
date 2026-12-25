import React, { useMemo, useRef, useState } from "react";
import {
  DndContext,
  DragEndEvent,
  DragOverEvent,
  DragOverlay,
  DragStartEvent,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  pointerWithin,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { ArrowLeftRight, Ban, CheckCircle2, GripVertical, Info, Move } from "lucide-react";
import {
  FeasibleMovesResponse,
  OfficerGridCell,
  OfficerGridEntry,
  OfficerGridResponse,
  PublicGridCell,
  PublicSectionTimetable,
  SlotFeasibilityInfo,
  SwapCandidateInfo,
} from "../api/client";
import {
  getDuplicateRoomDisplayNames,
  resolveRoomDisplayLabel,
} from "../utils/roomDisplay";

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
  { num: 6, name: "Saturday" },
];

export interface GridTimeLabel {
  code: string;
  label: string;
}

/** Extract period codes and time labels strictly from the API grid response. */
export function extractGridTimeLabels(grid?: OfficerGridResponse | null): GridTimeLabel[] {
  if (!grid) return [];
  const result: GridTimeLabel[] = [];
  const seen = new Set<string>();
  for (const row of grid.rows) {
    const timeCell = row.find((c) => c.type === "time");
    if (!timeCell) continue;
    const code = (timeCell.code || "").trim();
    const label = (timeCell.label || timeCell.time || code).trim();
    if (!code || seen.has(code)) continue;
    seen.add(code);
    result.push({ code, label });
  }
  return result;
}

export function blockCodeForStartMinute(startMin: number): string {
  const found = BDU_TEACHING_BLOCKS.find((b) => b.startMin === startMin);
  return found ? found.code : "P1";
}

export function entryKey(p: { session_code: string; occurrence: number }): string {
  return `${p.session_code}#${p.occurrence}`;
}

function isPracticalSessionType(raw: string): boolean {
  return /\bprac\b|\bpractical\b/i.test(raw);
}

type SessionTone = "lab" | "tut" | "lec";

const LAB_TYPE_TOKEN_RE = /^(lab|laboratory|prac|practical)$/i;
const TUT_TYPE_TOKEN_RE = /^(tut|tutorial)$/i;
const LEC_TYPE_TOKEN_RE = /^(lec|lecture|lec\s*(\+|&|and)\s*tut|lec_tut)$/i;

/**
 * Classify a session by its type code/badge only (e.g. "Lab", "Prac", "Tut", "Lec").
 * A string is treated as a session_type; an array is treated as display lines, where
 * only a line that is exactly a type code counts. Course titles such as
 * "Practical Physics" or "Lab Safety" therefore never change the tone of a lecture.
 */
function sessionTone(typeOrLines: string | string[]): SessionTone {
  const tokens = (Array.isArray(typeOrLines) ? typeOrLines : [typeOrLines]).map((t) =>
    (t ?? "").trim(),
  );
  for (const token of tokens) {
    if (LAB_TYPE_TOKEN_RE.test(token)) return "lab";
    if (TUT_TYPE_TOKEN_RE.test(token)) return "tut";
    if (LEC_TYPE_TOKEN_RE.test(token)) return "lec";
  }
  return "lec";
}

function sessionToneClass(typeOrLines: string | string[]): string {
  const tone = sessionTone(typeOrLines);
  if (tone === "lab") return "bdu-cell-lab";
  if (tone === "tut") return "bdu-cell-tut";
  return "bdu-cell-lec";
}

function agendaToneClass(lines: string[]): string {
  const tone = sessionTone(lines);
  if (tone === "lab") return "agenda-card-lab";
  if (tone === "tut") return "agenda-card-tut";
  return "agenda-card-lec";
}

function parsePublicSessionLines(lines: string[]): {
  course: string;
  typeBadges: string[];
  metaLines: string[];
  roomLine: string | null;
} {
  const course = lines[0] ?? "";
  const typeBadges: string[] = [];
  const details: string[] = [];

  for (const raw of lines.slice(1)) {
    const trimmed = raw.trim();
    if (!trimmed) continue;
    if (
      LAB_TYPE_TOKEN_RE.test(trimmed) ||
      TUT_TYPE_TOKEN_RE.test(trimmed) ||
      LEC_TYPE_TOKEN_RE.test(trimmed)
    ) {
      typeBadges.push(trimmed);
    } else {
      details.push(trimmed);
    }
  }

  let roomLine: string | null = null;
  let metaLines: string[] = [];
  if (details.length >= 2) {
    metaLines = details.slice(0, -1);
    roomLine = details[details.length - 1];
  } else if (details.length === 1) {
    if (details[0].includes(" · ")) {
      metaLines = [details[0]];
    } else {
      roomLine = details[0];
    }
  }

  return { course, typeBadges, metaLines, roomLine };
}

function formatTeacherWithRole(name: string, roles?: Record<string, string>): string {
  if (!roles) return name;
  const rawRole = roles[name];
  if (!rawRole) return name;
  const norm = rawRole.trim().toLowerCase();
  if (norm === "ta") return `${name} (TA)`;
  if (norm === "instructor" || norm === "main" || norm === "lecturer") return name;
  const pretty = rawRole
    .trim()
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
  return pretty ? `${name} (${pretty})` : name;
}

function hasReservedCells(rows: Array<Array<{ type: string }>>): boolean {
  return rows.some((row) => row.some((c) => c.type === "reserved"));
}

export function formatReasonLine(ruleLabel: string | undefined, detail: string): string {
  const cleanDetail = (detail || "").trim();
  const cleanLabel = (ruleLabel || "").trim();
  if (!cleanLabel) return cleanDetail;
  if (!cleanDetail) return cleanLabel;
  const normLabel = cleanLabel.toLowerCase();
  const normDetail = cleanDetail.toLowerCase();
  if (normDetail.startsWith(normLabel) || normDetail.includes(normLabel)) {
    return cleanDetail;
  }
  return `${cleanLabel} — ${cleanDetail}`;
}

export function formatMoreRooms(validCount: number): string {
  const extra = validCount - 1;
  if (extra <= 0) return "";
  return extra === 1 ? " · 1 more room" : ` · ${extra} more rooms`;
}

export function GridLegend({
  showDragHint = false,
  showReserved = false,
}: {
  showDragHint?: boolean;
  showReserved?: boolean;
}) {
  return (
    <div className="grid-legend no-print" aria-label="Session type legend">
      <span className="legend-item">
        <span className="legend-swatch" style={{ background: "var(--lec-border)" }} aria-hidden="true" />
        Lecture
      </span>
      <span className="legend-item">
        <span className="legend-swatch" style={{ background: "var(--tut-border)" }} aria-hidden="true" />
        Tutorial
      </span>
      <span className="legend-item">
        <span className="legend-swatch" style={{ background: "var(--lab-border)" }} aria-hidden="true" />
        Lab / Prac
      </span>
      {showReserved && (
        <span className="legend-item">
          <span
            className="legend-swatch"
            aria-hidden="true"
            style={{
              background: "var(--reserved-bg)",
              border: "1px solid var(--reserved-border)",
            }}
          />
          Reserved
        </span>
      )}
      {showDragHint && (
        <span className="legend-item" style={{ marginLeft: "auto" }}>
          Drag a session to see valid (green), swap (amber), and hatched blocked slots, or use{" "}
          <strong>Move to…</strong>
        </span>
      )}
    </div>
  );
}

/* ==========================================================================
   Officer BDU Grid (uses GET /timetable/versions/{id}/grid) + Drag-and-Drop
   ========================================================================== */

interface DraggableEntryProps {
  entry: OfficerGridEntry;
  gridKind: "section" | "teacher" | "room";
  interactive: boolean;
  locked: boolean;
  stopParentClick: boolean;
  roomDisplayMap?: ReadonlyMap<string, string>;
  onSelect?: (entry: OfficerGridEntry) => void;
  onOpenMovePicker?: (entry: OfficerGridEntry) => void;
}

function DraggableSessionCard({
  entry,
  gridKind,
  interactive,
  locked,
  stopParentClick,
  roomDisplayMap,
  onSelect,
  onOpenMovePicker,
}: DraggableEntryProps) {
  const roomLabel = resolveRoomDisplayLabel(
    entry.room,
    entry.room_display,
    roomDisplayMap
  );
  const dragId = `entry:${entry.session_code}:${entry.occurrence}`;
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: dragId,
    data: { entry },
    disabled: !interactive || locked,
  });

  return (
    <div
      ref={setNodeRef}
      className={`cell-entry ${interactive && !locked ? "cell-entry-draggable" : ""}`}
      data-dragging={isDragging ? "true" : undefined}
      data-testid={`grid-entry-${entry.session_code}-${entry.occurrence}`}
      onClick={(e) => {
        if (onSelect && stopParentClick) {
          e.stopPropagation();
          onSelect(entry);
        }
      }}
    >
      <div className="cell-entry-header">
        <div
          className="cell-course"
          {...(interactive && !locked ? { ...listeners, ...attributes } : {})}
          style={interactive && !locked ? { cursor: "grab", flex: 1 } : { flex: 1 }}
        >
          {entry.course_name}
        </div>
        {interactive && !locked && (
          <span
            className="drag-grip"
            title="Drag to move or swap"
            aria-hidden="true"
            {...listeners}
          >
            <GripVertical size={14} strokeWidth={1.5} />
          </span>
        )}
      </div>

      <div className="cell-tags">
        {entry.session_type && (
          <span
            className={`cell-tag cell-tag-type${isPracticalSessionType(entry.session_type) ? " cell-tag-prac" : ""}`}
          >
            {entry.session_type}
          </span>
        )}
        {entry.group && <span className="cell-tag">{entry.group}</span>}
        {entry.is_lab_pair && (
          <span className="cell-unit-pill" title="Moves G1 and G2 labs together">
            G1/G2 Pair
          </span>
        )}
        {entry.parallel_lab_key && (
          <span
            className="cell-unit-pill"
            title={`Synchronized parallel lab group: ${entry.parallel_lab_key}`}
            data-testid={`parallel-lab-pill-${entry.session_code}-${entry.occurrence}`}
          >
            Parallel
          </span>
        )}
        {entry.is_combined && (
          <span className="cell-unit-pill" title="Combined session across multiple sections">
            Combined
          </span>
        )}
        {gridKind !== "room" && <span className="cell-room">{roomLabel}</span>}
      </div>

      {gridKind !== "teacher" && entry.teachers.length > 0 && (
        <div className="cell-meta">
          {entry.teachers.map((t) => formatTeacherWithRole(t, entry.teacher_roles)).join(", ")}
          {entry.instructor_attends_lab === false &&
            entry.teacher_roles &&
            Object.values(entry.teacher_roles).some((r) => r.trim().toLowerCase() === "ta") && (
              <span className="cell-role-note"> · TA-led</span>
            )}
        </div>
      )}
      {gridKind !== "section" && entry.sections.length > 0 && (
        <div className="cell-meta">{entry.sections.join(", ")}</div>
      )}

      {interactive && !locked && onOpenMovePicker && (
        <button
          type="button"
          className="cell-move-btn no-print"
          aria-label={`Move to another slot: ${entry.course_name}`}
          data-testid={`move-to-btn-${entry.session_code}-${entry.occurrence}`}
          onPointerDown={(e) => e.stopPropagation()}
          onMouseDown={(e) => e.stopPropagation()}
          onClick={(e) => {
            e.stopPropagation();
            onOpenMovePicker(entry);
          }}
        >
          <Move size={12} strokeWidth={1.5} aria-hidden="true" />
          <span>Move to…</span>
        </button>
      )}
    </div>
  );
}

interface DroppableCellProps {
  slotId: string;
  dayNum: number;
  startBlock: string;
  rowSpan: number;
  colSpan: number;
  baseClassName: string;
  slotInfo: SlotFeasibilityInfo | null;
  draggingActive: boolean;
  roomDisplayMap?: ReadonlyMap<string, string>;
  onHoverSlot: (slotKey: string | null) => void;
  onClick?: () => void;
  children?: React.ReactNode;
}

function DroppableGridTd({
  slotId,
  dayNum,
  startBlock,
  rowSpan,
  colSpan,
  baseClassName,
  slotInfo,
  draggingActive,
  roomDisplayMap,
  onHoverSlot,
  onClick,
  children,
}: DroppableCellProps) {
  const { setNodeRef, isOver } = useDroppable({
    id: slotId,
    data: { dayNum, startBlock, slotInfo },
    disabled: !draggingActive,
  });

  let dropState: "none" | "current" | "valid" | "swap" | "blocked" = "none";
  if (draggingActive && slotInfo) {
    if (slotInfo.is_current) {
      dropState = "current";
    } else if (slotInfo.valid && slotInfo.valid_rooms.length > 0) {
      dropState = "valid";
    } else if (slotInfo.swap_candidates.length > 0) {
      dropState = "swap";
    } else {
      dropState = "blocked";
    }
  }

  const dropClass =
    dropState === "valid"
      ? "bdu-drop-valid"
      : dropState === "swap"
        ? "bdu-drop-swap"
        : dropState === "blocked"
          ? "bdu-drop-blocked"
          : dropState === "current"
            ? "bdu-drop-current"
            : "";

  const firstReason = slotInfo?.blocking_reasons[0];
  const bestRoom = slotInfo?.valid_rooms[0];
  const bestRoomLabel = bestRoom
    ? resolveRoomDisplayLabel(
        bestRoom.room_code,
        bestRoom.room_display,
        roomDisplayMap,
        getDuplicateRoomDisplayNames(
          slotInfo!.valid_rooms.map((vr) => ({
            code: vr.room_code,
            display_name: vr.room_display,
          }))
        )
      )
    : "";
  const firstSwap = slotInfo?.swap_candidates[0];

  const hoverTitle =
    dropState === "blocked" && firstReason
      ? formatReasonLine(
          firstReason.rule_label || firstReason.kind,
          firstReason.display_message || firstReason.message
        )
      : dropState === "valid" && bestRoom
        ? `${slotInfo!.valid_rooms.length} valid ${
            slotInfo!.valid_rooms.length === 1 ? "room" : "rooms"
          } — best: ${bestRoomLabel}${bestRoom.is_home_room ? " (Home)" : ""} · ${bestRoom.quality_delta.summary.join(", ")}`
        : dropState === "swap" && firstSwap
          ? `Swap with ${firstSwap.course_name || firstSwap.session_code} (${firstSwap.quality_delta.summary.join(", ")})`
          : undefined;

  const slotKey = `${dayNum}:${startBlock}`;

  return (
    <td
      ref={setNodeRef}
      rowSpan={rowSpan}
      colSpan={colSpan}
      className={`${baseClassName} ${dropClass} ${isOver && dropClass ? "bdu-drop-over" : ""}`.trim()}
      data-slot={`${dayNum}:${startBlock}`}
      data-drop-state={dropState !== "none" ? dropState : undefined}
      title={hoverTitle}
      aria-label={dropState !== "none" && hoverTitle ? hoverTitle : undefined}
      tabIndex={dropState === "blocked" || dropState === "valid" || dropState === "swap" ? 0 : undefined}
      onMouseEnter={() => {
        if (draggingActive) onHoverSlot(slotKey);
      }}
      onFocus={() => {
        if (draggingActive) onHoverSlot(slotKey);
      }}
      onClick={onClick}
    >
      {children}

      {dropState === "valid" && bestRoom && slotInfo && (
        <div className="drop-hint drop-hint-valid" data-testid={`drop-valid-${dayNum}-${startBlock}`}>
          <span>
            <CheckCircle2 size={12} aria-hidden="true" style={{ verticalAlign: "middle", marginRight: 3 }} />
            {bestRoom.is_home_room ? "Home · " : ""}
            {bestRoomLabel}
            {formatMoreRooms(slotInfo.valid_rooms.length)}
          </span>
          <span className="drop-quality-chip">
            {bestRoom.quality_delta.summary[0] || "No quality change"}
          </span>
        </div>
      )}

      {dropState === "swap" && firstSwap && (
        <div className="drop-hint drop-hint-swap" data-testid={`drop-swap-${dayNum}-${startBlock}`}>
          <span>
            <ArrowLeftRight size={11} aria-hidden="true" style={{ verticalAlign: "middle", marginRight: 3 }} />
            Swap with {firstSwap.course_name || firstSwap.session_code}
          </span>
          <span className="drop-quality-chip">
            {firstSwap.quality_delta.summary[0] || "No quality change"}
          </span>
        </div>
      )}

      {dropState === "blocked" && firstReason && (
        <span
          className="drop-blocked-mark"
          data-testid={`drop-blocked-${dayNum}-${startBlock}`}
          data-block-reason={hoverTitle}
          title={hoverTitle}
        >
          <Ban size={11} aria-hidden="true" />
          <span className="sr-only">{hoverTitle}</span>
        </span>
      )}
    </td>
  );
}

/** Resolve exact (dayNum, startBlock) for every cell in grid.rows, even if sparse rowspans omit covered slots. */
function computeCellCoords(grid: OfficerGridResponse): Map<string, { dayNum: number; startBlock: string }> {
  const coords = new Map<string, { dayNum: number; startBlock: string }>();
  const dayNums = grid.day_numbers && grid.day_numbers.length === grid.days.length
    ? grid.day_numbers
    : grid.days.map((_, idx) => idx + 1);
  const occupied = new Set<string>();

  grid.rows.forEach((row, rIdx) => {
    if (row.some((c) => c.type === "lunch")) return;
    const timeCell = row.find((c) => c.type === "time");
    const rowBlockCode = timeCell?.code || BDU_TEACHING_BLOCKS[rIdx]?.code || `P${rIdx + 1}`;
    let dayCol = 0;

    row.forEach((cell, cIdx) => {
      if (cell.type === "time" || cell.type === "lunch") return;
      while (dayCol < dayNums.length && occupied.has(`${rIdx}:${dayCol}`)) {
        dayCol += 1;
      }
      const rowspan = cell.rowspan ?? 1;
      const colspan = cell.colspan ?? 1;
      for (let rr = rIdx; rr < rIdx + rowspan; rr++) {
        for (let cc = dayCol; cc < dayCol + colspan; cc++) {
          occupied.add(`${rr}:${cc}`);
        }
      }
      const dayNum = cell.day ?? dayNums[dayCol] ?? dayCol + 1;
      const startBlock = cell.start_block ?? rowBlockCode;
      coords.set(`${rIdx}:${cIdx}`, { dayNum, startBlock });
      dayCol += colspan;
    });
  });

  return coords;
}

export interface BduOfficerGridProps {
  grid: OfficerGridResponse;
  selectedKey?: string | null;
  onSelectEntry?: (entry: OfficerGridEntry) => void;
  locked?: boolean;
  /** Optional map of room code -> disambiguated display name. */
  roomDisplayMap?: ReadonlyMap<string, string>;
  /** Pass to enable interactive drag-and-drop highlighting using server feasibility. */
  onFetchFeasibleMoves?: (entry: OfficerGridEntry) => Promise<FeasibleMovesResponse>;
  onDropMove?: (
    entry: OfficerGridEntry,
    slot: SlotFeasibilityInfo,
    roomCode: string,
    feasibility: FeasibleMovesResponse
  ) => void;
  onDropSwap?: (
    entry: OfficerGridEntry,
    candidate: SwapCandidateInfo,
    feasibility: FeasibleMovesResponse
  ) => void;
  onDropCancelled?: (reason: string) => void;
  onOpenMovePicker?: (entry: OfficerGridEntry) => void;
}

export const BduOfficerGrid = React.memo(function BduOfficerGrid({
  grid,
  selectedKey,
  onSelectEntry,
  locked = false,
  roomDisplayMap,
  onFetchFeasibleMoves,
  onDropMove,
  onDropSwap,
  onDropCancelled,
  onOpenMovePicker,
}: BduOfficerGridProps) {
  const interactive = Boolean(onFetchFeasibleMoves && onDropMove);
  const [activeEntry, setActiveEntry] = useState<OfficerGridEntry | null>(null);
  const [feasibility, setFeasibility] = useState<FeasibleMovesResponse | null>(null);
  const [loadingFeasibility, setLoadingFeasibility] = useState(false);
  const [feasibilityError, setFeasibilityError] = useState<string | null>(null);
  const [hoveredSlotKey, setHoveredSlotKey] = useState<string | null>(null);

  const feasRef = useRef<FeasibleMovesResponse | null>(null);
  const feasPromiseRef = useRef<Promise<FeasibleMovesResponse | null> | null>(null);
  const cellEntriesBySlotRef = useRef<Map<string, OfficerGridEntry[]>>(new Map());

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 180, tolerance: 6 } }),
    useSensor(KeyboardSensor)
  );

  const cellCoords = useMemo(() => computeCellCoords(grid), [grid]);

  const slotMap = useMemo(() => {
    const map = new Map<string, SlotFeasibilityInfo>();
    if (!feasibility) return map;
    for (const s of feasibility.slots) {
      map.set(`${s.day}:${s.start_block}`, s);
    }
    return map;
  }, [feasibility]);

  // Index visible cell entries by slot for prioritizing exact swap target when dropping on an occupied cell
  const cellEntriesBySlot = useMemo(() => {
    const map = new Map<string, OfficerGridEntry[]>();
    grid.rows.forEach((row, rIdx) => {
      row.forEach((cell, cIdx) => {
        if (cell.type === "session" && cell.entries) {
          const coord = cellCoords.get(`${rIdx}:${cIdx}`);
          if (coord) {
            map.set(`${coord.dayNum}:${coord.startBlock}`, cell.entries);
          }
        }
      });
    });
    cellEntriesBySlotRef.current = map;
    return map;
  }, [grid, cellCoords]);
  void cellEntriesBySlot;

  const resetDragState = () => {
    setActiveEntry(null);
    setFeasibility(null);
    setLoadingFeasibility(false);
    setFeasibilityError(null);
    setHoveredSlotKey(null);
    feasRef.current = null;
    feasPromiseRef.current = null;
  };

  const handleDragStart = (event: DragStartEvent) => {
    const entry = event.active.data.current?.entry as OfficerGridEntry | undefined;
    if (!entry || !onFetchFeasibleMoves || locked) return;

    setActiveEntry(entry);
    setFeasibility(null);
    setFeasibilityError(null);
    setHoveredSlotKey(null);
    setLoadingFeasibility(true);
    feasRef.current = null;

    const req = onFetchFeasibleMoves(entry)
      .then((res) => {
        feasRef.current = res;
        setFeasibility(res);
        setLoadingFeasibility(false);
        return res;
      })
      .catch((err) => {
        setLoadingFeasibility(false);
        setFeasibilityError(
          err instanceof Error ? err.message : "Could not check valid destinations."
        );
        return null;
      });
    feasPromiseRef.current = req;
  };

  const handleDragOver = (event: DragOverEvent) => {
    if (!event.over) {
      setHoveredSlotKey(null);
      return;
    }
    const data = event.over.data.current as { dayNum?: number; startBlock?: string } | undefined;
    if (data?.dayNum && data?.startBlock) {
      setHoveredSlotKey(`${data.dayNum}:${data.startBlock}`);
    }
  };

  const handleDragEnd = async (event: DragEndEvent) => {
    const dragged = activeEntry;
    const over = event.over;
    const inflight = feasPromiseRef.current;
    let resolvedFeas = feasRef.current;

    if (!resolvedFeas && inflight) {
      resolvedFeas = await inflight;
    }

    resetDragState();

    if (!dragged) return;
    if (!over) {
      onDropCancelled?.("Move cancelled — dropped outside the timetable grid.");
      return;
    }
    if (!resolvedFeas) {
      onDropCancelled?.("Move cancelled — could not verify valid destinations with the server.");
      return;
    }
    if (resolvedFeas.locked) {
      onDropCancelled?.(
        resolvedFeas.lock_reason || "This timetable is published. Unpublish it first to edit."
      );
      return;
    }

    const overData = over.data.current as { dayNum?: number; startBlock?: string } | undefined;
    if (!overData?.dayNum || !overData?.startBlock) {
      onDropCancelled?.("Move cancelled — dropped outside a valid teaching slot.");
      return;
    }
    const targetKey = `${overData.dayNum}:${overData.startBlock}`;
    const slot = resolvedFeas.slots.find(
      (s) => s.day === overData.dayNum && s.start_block === overData.startBlock
    );
    if (!slot) {
      onDropCancelled?.("Move cancelled — selected slot is not available.");
      return;
    }
    if (slot.is_current) {
      return; // Dropped back onto original slot
    }

    if (slot.valid && slot.valid_rooms.length > 0) {
      onDropMove?.(dragged, slot, slot.valid_rooms[0].room_code, resolvedFeas);
      return;
    }

    if (slot.swap_candidates.length > 0 && onDropSwap) {
      const occupying = cellEntriesBySlotRef.current.get(targetKey) ?? [];
      const exactMatch = slot.swap_candidates.find((sc) =>
        occupying.some(
          (occ) =>
            occ.session_code.toLowerCase() === sc.session_code.toLowerCase() &&
            occ.occurrence === sc.occurrence
        )
      );
      onDropSwap(dragged, exactMatch ?? slot.swap_candidates[0], resolvedFeas);
      return;
    }

    const reason = slot.blocking_reasons[0];
    const reasonText = reason
      ? formatReasonLine(
          reason.rule_label || reason.kind,
          reason.display_message || reason.message
        )
      : "Rule violation";
    onDropCancelled?.(
      `Drop blocked on ${slot.day_name} (${slot.time_label}) — ${reasonText}`
    );
  };

  const hoveredSlot = hoveredSlotKey ? slotMap.get(hoveredSlotKey) ?? null : null;
  const validCount = useMemo(() => {
    if (!feasibility) return 0;
    const uniq = new Set<string>();
    for (const s of feasibility.slots) {
      if (s.valid && !s.is_current && s.valid_rooms.length > 0) {
        uniq.add(`${s.day}:${s.primary_start_block}:${s.partner_start_block ?? ""}`);
      }
    }
    return uniq.size;
  }, [feasibility]);

  const swapCount = useMemo(() => {
    if (!feasibility) return 0;
    const uniq = new Set<string>();
    for (const s of feasibility.slots) {
      for (const sc of s.swap_candidates) {
        uniq.add(`${sc.session_code}:${sc.occurrence}`);
      }
    }
    return uniq.size;
  }, [feasibility]);

  const showReserved = useMemo(() => hasReservedCells(grid.rows), [grid.rows]);
  const isSixDay = grid.days.length >= 6;

  const tableContent = (
    <div className="bdu-grid-wrap">
      <table
        className={`bdu-grid${isSixDay ? " bdu-grid-6day" : ""}`}
        aria-label={`${grid.label} Timetable`}
      >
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
                  if (cell.type === "reserved") {
                    const resLabel = cell.label || cell.lines?.[0] || "Reserved";
                    return (
                      <td
                        key={cIdx}
                        rowSpan={cell.rowspan ?? 1}
                        colSpan={cell.colspan ?? 1}
                        className="bdu-cell-reserved"
                        aria-label={`Reserved slot: ${resLabel}`}
                        data-testid={`reserved-cell-${cell.day ?? "d"}-${cell.start_block ?? rIdx}`}
                      >
                        <div className="reserved-cell-label">{resLabel}</div>
                        <div className="reserved-cell-tag">Reserved</div>
                      </td>
                    );
                  }

                  const coord = cellCoords.get(`${rIdx}:${cIdx}`);
                  const dayNum = coord?.dayNum ?? 1;
                  const startBlock = coord?.startBlock ?? `P${rIdx + 1}`;
                  const slotKey = `${dayNum}:${startBlock}`;
                  const slotInfo = activeEntry && feasibility ? slotMap.get(slotKey) ?? null : null;

                  if (cell.type === "session") {
                    const entries = cell.entries ?? [];
                    const firstEntry = entries[0];
                    const tone = firstEntry
                      ? sessionToneClass(firstEntry.session_type)
                      : sessionToneClass(cell.lines ?? []);
                    const isSelected = entries.some((e) => entryKey(e) === selectedKey);

                    return (
                      <DroppableGridTd
                        key={cIdx}
                        slotId={`slot:${dayNum}:${startBlock}`}
                        dayNum={dayNum}
                        startBlock={startBlock}
                        rowSpan={cell.rowspan ?? 1}
                        colSpan={cell.colspan ?? 1}
                        baseClassName={`bdu-cell-session ${tone} ${
                          onSelectEntry ? "bdu-cell-clickable" : ""
                        } ${isSelected ? "bdu-cell-selected" : ""}`}
                        slotInfo={slotInfo}
                        draggingActive={Boolean(activeEntry)}
                        roomDisplayMap={roomDisplayMap}
                        onHoverSlot={setHoveredSlotKey}
                        onClick={() => {
                          if (onSelectEntry && firstEntry) onSelectEntry(firstEntry);
                        }}
                      >
                        {entries.map((entry) => (
                          <DraggableSessionCard
                            key={entryKey(entry)}
                            entry={entry}
                            gridKind={grid.kind}
                            interactive={interactive}
                            locked={locked}
                            stopParentClick={entries.length > 1}
                            roomDisplayMap={roomDisplayMap}
                            onSelect={onSelectEntry}
                            onOpenMovePicker={onOpenMovePicker}
                          />
                        ))}
                      </DroppableGridTd>
                    );
                  }

                  return (
                    <DroppableGridTd
                      key={cIdx}
                      slotId={`slot:${dayNum}:${startBlock}`}
                      dayNum={dayNum}
                      startBlock={startBlock}
                      rowSpan={cell.rowspan ?? 1}
                      colSpan={cell.colspan ?? 1}
                      baseClassName=""
                      slotInfo={slotInfo}
                      draggingActive={Boolean(activeEntry)}
                      roomDisplayMap={roomDisplayMap}
                      onHoverSlot={setHoveredSlotKey}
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

  if (!interactive) {
    return (
      <div>
        <GridLegend showReserved={showReserved} />
        {tableContent}
      </div>
    );
  }

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={pointerWithin}
      autoScroll={{ layoutShiftCompensation: false }}
      onDragStart={handleDragStart}
      onDragOver={handleDragOver}
      onDragEnd={handleDragEnd}
      onDragCancel={() => {
        resetDragState();
        onDropCancelled?.("Move cancelled.");
      }}
    >
      <div>
        <GridLegend showDragHint={!locked} showReserved={showReserved} />

        {/* Live Drag Inspector HUD (moves to top when hovering bottom rows P8-P10 so it never covers target) */}
        {activeEntry && (
          <div
            className={`drag-inspector no-print ${
              hoveredSlot && ["P8", "P9", "P10"].includes(hoveredSlot.start_block)
                ? "drag-inspector-at-top"
                : ""
            }`.trim()}
            role="status"
            data-testid="drag-inspector"
          >
            <div className="drag-inspector-top">
              <div className="row" style={{ gap: 8 }}>
                <strong>Moving: {activeEntry.course_name}</strong>
                {activeEntry.session_type && (
                  <span className="badge badge-primary">{activeEntry.session_type}</span>
                )}
                {feasibility?.unit_description && (
                  <span className="badge badge-warning" data-testid="drag-unit-banner">
                    <Info size={12} aria-hidden="true" />
                    {feasibility.unit_description}
                  </span>
                )}
              </div>

              <div className="row" style={{ gap: 8 }}>
                {loadingFeasibility ? (
                  <span className="badge badge-neutral" data-testid="drag-loading">
                    Checking valid destinations…
                  </span>
                ) : feasibilityError ? (
                  <span className="badge badge-danger">{feasibilityError}</span>
                ) : feasibility ? (
                  <>
                    <span className="badge badge-success">
                      <CheckCircle2 size={11} aria-hidden="true" />
                      {validCount} valid move(s)
                    </span>
                    {swapCount > 0 && (
                      <span className="badge badge-warning">
                        <ArrowLeftRight size={11} aria-hidden="true" />
                        {swapCount} swap(s)
                      </span>
                    )}
                    <span className="badge badge-neutral">
                      <Ban size={11} aria-hidden="true" />
                      Hatched = blocked (hover for reason)
                    </span>
                  </>
                ) : null}
              </div>
            </div>

            {feasibility && !feasibility.has_any_valid_move && !feasibility.has_any_valid_swap && (
              <div className="drag-inspector-detail is-blocked" data-testid="no-green-summary">
                <strong>No valid destination available for this session.</strong> Blocked by:{" "}
                {feasibility.blocking_summary
                  .map((b) => `${b.rule_label} (${b.count})`)
                  .join(", ")}
                .
              </div>
            )}

            {hoveredSlot && !hoveredSlot.is_current && (
              <div
                className={`drag-inspector-detail ${
                  hoveredSlot.valid
                    ? "is-valid"
                    : hoveredSlot.swap_candidates.length > 0
                      ? "is-swap"
                      : "is-blocked"
                }`}
                data-testid="drag-hover-detail"
              >
                {hoveredSlot.valid && hoveredSlot.valid_rooms.length > 0 ? (
                  <>
                    <strong>
                      Valid — {hoveredSlot.day_name}, {hoveredSlot.time_label}:
                    </strong>{" "}
                    Best room{" "}
                    {resolveRoomDisplayLabel(
                      hoveredSlot.valid_rooms[0].room_code,
                      hoveredSlot.valid_rooms[0].room_display,
                      roomDisplayMap,
                      getDuplicateRoomDisplayNames(
                        hoveredSlot.valid_rooms.map((vr) => ({
                          code: vr.room_code,
                          display_name: vr.room_display,
                        }))
                      )
                    )}
                    {hoveredSlot.valid_rooms[0].is_home_room ? " (Home room)" : ""} ·{" "}
                    {hoveredSlot.valid_rooms.length} valid{" "}
                    {hoveredSlot.valid_rooms.length === 1 ? "room" : "rooms"} · Quality:{" "}
                    {hoveredSlot.valid_rooms[0].quality_delta.summary.join(", ")}.
                  </>
                ) : hoveredSlot.swap_candidates.length > 0 ? (
                  <>
                    <strong>
                      Swap available — {hoveredSlot.day_name}, {hoveredSlot.time_label}:
                    </strong>{" "}
                    Swap with{" "}
                    {hoveredSlot.swap_candidates[0].course_name ||
                      hoveredSlot.swap_candidates[0].session_code}{" "}
                    · Quality: {hoveredSlot.swap_candidates[0].quality_delta.summary.join(", ")}.
                  </>
                ) : (
                  <>
                    <strong>
                      Blocked — {hoveredSlot.day_name}, {hoveredSlot.time_label}:
                    </strong>{" "}
                    {hoveredSlot.blocking_reasons
                      .map((r) =>
                        formatReasonLine(
                          r.rule_label || r.kind,
                          r.display_message || r.message
                        )
                      )
                      .join(" · ")}
                  </>
                )}
              </div>
            )}
          </div>
        )}

        {tableContent}

        <DragOverlay dropAnimation={null}>
          {activeEntry ? (
            <div className="drag-overlay-card">
              <div className="cell-course">{activeEntry.course_name}</div>
              <div className="cell-tags" style={{ marginTop: 4 }}>
                {activeEntry.session_type && (
                  <span
                    className={`cell-tag cell-tag-type${
                      isPracticalSessionType(activeEntry.session_type) ? " cell-tag-prac" : ""
                    }`}
                  >
                    {activeEntry.session_type}
                  </span>
                )}
                {activeEntry.group && <span className="cell-tag">{activeEntry.group}</span>}
                {activeEntry.is_lab_pair && (
                  <span className="cell-unit-pill">Moves G1 &amp; G2 together</span>
                )}
              </div>
            </div>
          ) : null}
        </DragOverlay>
      </div>
    </DndContext>
  );
});

/* ==========================================================================
   Public Desktop BDU Grid & Mobile Day-by-Day Agenda
   ========================================================================== */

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
          fontSize: "0.875rem",
          color: "var(--text-secondary)",
          marginBottom: 10,
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
        }}
      >
        <strong style={{ color: "var(--text)" }}>{activeDay}</strong>
        <span>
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
                    <div className="agenda-time">{item.timeRange} EC</div>
                    <span className="reserved-cell-tag" style={{ marginTop: 0 }}>
                      Reserved
                    </span>
                  </div>
                  <div className="agenda-course">{item.lines[0]}</div>
                </article>
              );
            }
            const parsed = parsePublicSessionLines(item.lines);
            return (
              <article key={`cls-${idx}`} className={`agenda-card ${agendaToneClass(item.lines)}`}>
                <div className="agenda-card-header">
                  <div className="agenda-time">{item.timeRange} EC</div>
                  {(parsed.typeBadges.length > 0 || parsed.roomLine) && (
                    <div className="cell-tags">
                      {parsed.typeBadges.map((badge, bIdx) => (
                        <span
                          key={bIdx}
                          className={`cell-tag cell-tag-type${
                            isPracticalSessionType(badge) ? " cell-tag-prac" : ""
                          }`}
                        >
                          {badge}
                        </span>
                      ))}
                      {parsed.roomLine && <span className="cell-room">{parsed.roomLine}</span>}
                    </div>
                  )}
                </div>
                <div className="agenda-course">{parsed.course}</div>
                {parsed.metaLines.map((line, lIdx) => (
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
  const showReserved = useMemo(() => hasReservedCells(timetable.rows), [timetable.rows]);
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
                          {groups.map((lines, gIdx) => {
                            const parsed = parsePublicSessionLines(lines);
                            return (
                              <div key={gIdx} className="cell-entry">
                                <div className="cell-course">{parsed.course}</div>
                                {(parsed.typeBadges.length > 0 || parsed.roomLine) && (
                                  <div className="cell-tags">
                                    {parsed.typeBadges.map((badge, bIdx) => (
                                      <span
                                        key={bIdx}
                                        className={`cell-tag cell-tag-type${
                                          isPracticalSessionType(badge) ? " cell-tag-prac" : ""
                                        }`}
                                      >
                                        {badge}
                                      </span>
                                    ))}
                                    {parsed.roomLine && (
                                      <span className="cell-room">{parsed.roomLine}</span>
                                    )}
                                  </div>
                                )}
                                {parsed.metaLines.map((line, lIdx) => (
                                  <div key={lIdx} className="cell-meta">
                                    {line}
                                  </div>
                                ))}
                              </div>
                            );
                          })}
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
