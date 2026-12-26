import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  ArrowLeftRight,
  Building2,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Globe,
  History,
  LayoutGrid,
  Lock,
  Move,
  Redo2,
  Search,
  Table2,
  Undo2,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import {
  api,
  ApiError,
  ClassPlacement,
  ExamExcelLayout,
  ExamPdfLayout,
  ExamPlacement,
  FeasibleMovesResponse,
  OfficerGridEntry,
  SlotFeasibilityInfo,
  SwapCandidateInfo,
  ValidRoomOptionInfo,
  ViolationItem,
} from "../api/client";
import {
  BDU_DAYS,
  BDU_TEACHING_BLOCKS,
  BduOfficerGrid,
  blockCodeForStartMinute,
  entryKey,
  extractGridTimeLabels,
  formatReasonLine,
} from "../components/BduGrid";
import { ExamMoveModal } from "../components/ExamMoveModal";
import { parseSectionMeta } from "../components/exam/types";
import { ExportExamModal } from "../components/ExportExamModal";
import { ExportPdfModal, type PdfExportScope } from "../components/ExportPdfModal";
import { GettingStartedGuide } from "../components/GettingStartedGuide";
import { MoveDestinationModal } from "../components/MoveDestinationModal";
import { EmptyState, useDocumentTitle } from "../components/ui";
import { triggerBlobDownload } from "../utils/download";
import { recordPdfExported, recordVersionReviewed } from "../utils/walkthrough";
import {
  buildRoomDisplayMap,
  formatRoomOptionLabel,
  getDuplicateRoomDisplayNames,
  resolveRoomDisplayLabel,
} from "../utils/roomDisplay";

type ViewMode = "section" | "teacher" | "room";
type AdjustTab = "move" | "swap";

interface RejectedDetail {
  message?: string;
  violation_kinds?: string[];
  rule_labels?: string[];
  violations?: ViolationItem[];
}

interface DropRoomContext {
  session_code: string;
  occurrence: number;
  day: number;
  start_block: string;
  partner_start_block: string | null;
  current_room: string;
  valid_rooms: ValidRoomOptionInfo[];
}

const FALLBACK_RULE_LABELS: Record<string, string> = {
  teacher_clash: "Instructor double-booked",
  room_clash: "Room double-booked",
  group_clash: "Student group clash",
  external_room_clash: "Room booked by another faculty",
  external_teacher_clash: "Instructor booked by another faculty",
  external_invigilator_clash: "Invigilator booked by another faculty",
  lunch: "Overlaps lunch break",
  lunch_overlap: "Overlaps lunch break",
  day: "Invalid teaching day",
  block: "Not enough consecutive periods",
  room: "Unknown room",
  room_capacity: "Room capacity too small",
  room_type: "Wrong room type",
  room_feature: "Missing room equipment",
  availability: "Instructor unavailable",
  workload: "Instructor workload exceeded",
  occurrence: "Missing or extra weekly session",
  repeated_day: "Repeated on the same day",
  unknown_session: "Unknown course session",
  band: "Outside allowed teaching band",
  pair: "Lab pair must stay together",
  parallel_lab: "Parallel labs must run at the same time",
  section_reserved: "Overlaps section reserved slot",
  lab_mix: "Only one lab allowed per half-day",
  invigilator_clash: "Invigilator double-booked",
  invigilator_availability: "Invigilator unavailable",
  section_daily_limit: "Section exceeds daily exam limit",
  common_course_sync: "Common-course exams not synchronized",
};

function getRuleLabel(kind: string, explicit?: string): string {
  if (explicit && explicit.trim()) return explicit;
  const norm = kind.trim().toLowerCase();
  return (
    FALLBACK_RULE_LABELS[norm] ??
    norm.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase())
  );
}

function formatPlacementFallbackLabel(
  p: ClassPlacement,
  roomDisplayMap?: ReadonlyMap<string, string>,
  fallbackDuplicates?: ReadonlySet<string>
): string {
  const room = resolveRoomDisplayLabel(
    p.room_code,
    p.room_display,
    roomDisplayMap,
    fallbackDuplicates
  );
  if (
    p.display_label &&
    (!p.room_display ||
      room === p.room_display ||
      p.display_label.toLowerCase().includes(p.room_code.toLowerCase()))
  ) {
    return p.display_label;
  }
  const dName = p.day_name ?? BDU_DAYS.find((d) => d.num === p.day)?.name ?? `Day ${p.day}`;
  const blk = BDU_TEACHING_BLOCKS.find((b) => b.startMin === p.start);
  const tLabel = p.time_label ?? (blk ? `${blk.ethiopianLabel} EC` : blockCodeForStartMinute(p.start));
  const title = p.course_name || "Class Session";
  const tags = [p.session_type, p.group].filter(Boolean).join(" ");
  const secs = p.sections && p.sections.length > 0 ? p.sections.join(", ") : "";
  const parts = [tags, secs, `${dName}, ${tLabel}`, room].filter(Boolean);
  return `${title} (${parts.join(" · ")})`;
}

function extractRejectInfo(err: unknown): {
  message: string;
  kinds: string[];
  labels: string[];
  violations: ViolationItem[];
} {
  if (err instanceof ApiError && err.detail && typeof err.detail === "object") {
    const d = err.detail as RejectedDetail;
    const kinds = Array.isArray(d.violation_kinds) ? d.violation_kinds : [];
    const labels =
      Array.isArray(d.rule_labels) && d.rule_labels.length === kinds.length
        ? d.rule_labels
        : kinds.map((k) => getRuleLabel(k));
    return {
      message: d.message || err.message,
      kinds,
      labels,
      violations: Array.isArray(d.violations) ? d.violations : [],
    };
  }
  return {
    message: err instanceof Error ? err.message : "Manual adjustment failed.",
    kinds: [],
    labels: [],
    violations: [],
  };
}

function humanizeToken(raw: string): string {
  return raw.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

import { formatLocalTime } from "../utils/datetime";
import { formatSolverQuality } from "../utils/solverQuality";

function formatOpLabel(op: string): string {
  if (op === "move_pair") return "Lab Pair";
  if (op === "swap") return "Swap";
  return "Move";
}

function formatSlotStack(slot: { code: string; label: string }): { title: string; sub: string } {
  const rawLabel = (slot.label || "").trim();
  const code = (slot.code || "").trim();
  if (!rawLabel || rawLabel === code) {
    return { title: code || "Slot", sub: "" };
  }
  const parenMatch = rawLabel.match(/^(.+?)\s*\(([^)]+)\)$/);
  if (parenMatch) {
    return {
      title: parenMatch[1].trim(),
      sub: parenMatch[2].trim(),
    };
  }
  return { title: rawLabel, sub: code };
}

function formatShortTime(iso: string | null): string {
  return formatLocalTime(iso);
}

export function VersionViewerPage() {
  const { versionId } = useParams();
  const numericId = Number(versionId);
  const queryClient = useQueryClient();

  const [viewMode, setViewMode] = useState<ViewMode>("section");
  const [selectedSectionKey, setSelectedSectionKey] = useState<string>("");
  const [selectedTeacherKey, setSelectedTeacherKey] = useState<string>("");
  const [selectedRoomKey, setSelectedRoomKey] = useState<string>("");

  // Manual adjust state
  const [adjustTab, setAdjustTab] = useState<AdjustTab>("move");
  const [showAllPlacements, setShowAllPlacements] = useState(false);
  const [selectedPlacementKey, setSelectedPlacementKey] = useState<string>("");
  const [moveDay, setMoveDay] = useState<number>(1);
  const [moveStartBlock, setMoveStartBlock] = useState<string>("P1");
  const [moveRoom, setMoveRoom] = useState<string>("");
  const [swapSecondKey, setSwapSecondKey] = useState<string>("");

  // Drag-and-drop + Toast + Accessible Picker modal state
  const [dropNotice, setDropNotice] = useState<string | null>(null);
  const [moveToast, setMoveToast] = useState<{
    message: string;
    canUndo: boolean;
    roomContext?: DropRoomContext | null;
  } | null>(null);

  const [pickerEntry, setPickerEntry] = useState<OfficerGridEntry | null>(null);
  const [pickerFeas, setPickerFeas] = useState<FeasibleMovesResponse | null>(null);
  const [pickerLoading, setPickerLoading] = useState(false);
  const [pickerError, setPickerError] = useState<string | null>(null);
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);

  const [adjustSuccess, setAdjustSuccess] = useState<string | null>(null);
  const [adjustError, setAdjustError] = useState<{
    message: string;
    kinds: string[];
    labels: string[];
    violations: ViolationItem[];
  } | null>(null);
  const [actionBanner, setActionBanner] = useState<{
    kind: "success" | "error";
    text: string;
    violations?: ViolationItem[];
  } | null>(null);
  const [examExportFormat, setExamExportFormat] = useState<"pdf" | "excel" | null>(null);
  const [examSearch, setExamSearch] = useState("");
  const [examDeptFilter, setExamDeptFilter] = useState("");
  const [examSectionFilter, setExamSectionFilter] = useState("");
  const [examViewMode, setExamViewMode] = useState<"grid" | "table">("grid");
  const [movingExam, setMovingExam] = useState<ExamPlacement | null>(null);

  const versionQuery = useQuery({
    queryKey: ["timetable", "version", numericId],
    queryFn: () => api.getVersion(numericId),
    enabled: Number.isFinite(numericId) && numericId > 0,
  });

  const version = versionQuery.data;
  const isExam = version?.schedule_type === "exam";
  const isPublished = version?.status === "published";

  useEffect(() => {
    if (!version) return;
    if (version.violations.length === 0) {
      recordVersionReviewed(version.term_id, isExam ? "exam" : "class", version.id);
    }
  }, [version, isExam]);

  useDocumentTitle(
    version
      ? `${isExam ? "Exam" : "Class"} Timetable v${version.version_number}`
      : "Timetable Viewer"
  );

  const resourcesQuery = useQuery({
    queryKey: ["timetable", "version", numericId, "resources"],
    queryFn: () => api.getVersionResources(numericId),
    enabled: Boolean(version && !isExam),
  });

  const sections = resourcesQuery.data?.sections ?? [];
  const teachers = resourcesQuery.data?.teachers ?? [];
  const rooms = resourcesQuery.data?.rooms ?? [];
  const roomDisplayMap = useMemo(() => buildRoomDisplayMap(rooms), [rooms]);

  useEffect(() => {
    if (sections.length > 0 && (!selectedSectionKey || !sections.some((s) => s.key === selectedSectionKey))) {
      setSelectedSectionKey(sections[0].key);
    }
  }, [sections, selectedSectionKey]);

  useEffect(() => {
    if (teachers.length > 0 && (!selectedTeacherKey || !teachers.some((t) => t.key === selectedTeacherKey))) {
      setSelectedTeacherKey(teachers[0].key);
    }
  }, [teachers, selectedTeacherKey]);

  useEffect(() => {
    if (rooms.length > 0 && (!selectedRoomKey || !rooms.some((r) => r.key === selectedRoomKey))) {
      setSelectedRoomKey(rooms[0].key);
    }
  }, [rooms, selectedRoomKey]);

  const activeResourceKey =
    viewMode === "section"
      ? selectedSectionKey
      : viewMode === "teacher"
        ? selectedTeacherKey
        : selectedRoomKey;

  const gridQuery = useQuery({
    queryKey: ["timetable", "version", numericId, "grid", viewMode, activeResourceKey],
    queryFn: () => api.getVersionGrid(numericId, viewMode, activeResourceKey),
    enabled: Boolean(version && !isExam && activeResourceKey),
  });

  const classPlacements = useMemo(
    () => (version && !isExam ? (version.placements as ClassPlacement[]) : []),
    [version, isExam]
  );
  const examPlacements = useMemo(
    () => (version && isExam ? (version.placements as ExamPlacement[]) : []),
    [version, isExam]
  );

  const { examDeptOptions, examSectionOptions } = useMemo(() => {
    const depts = new Set<string>();
    const sections = new Set<string>();
    for (const p of examPlacements) {
      const codes = p.section_codes ?? [];
      const meta = parseSectionMeta(codes.join(", "));
      meta.departments.forEach((d) => depts.add(d));
      if (!examDeptFilter || meta.departments.includes(examDeptFilter)) {
        codes.forEach((c) => sections.add(c));
      }
    }
    return {
      examDeptOptions: Array.from(depts).sort(),
      examSectionOptions: Array.from(sections).sort(),
    };
  }, [examPlacements, examDeptFilter]);

  const hasActiveExamFilter = Boolean(
    examSearch.trim() || examDeptFilter || examSectionFilter
  );

  const filteredExamPlacements = useMemo(() => {
    const q = examSearch.trim().toLowerCase();
    return examPlacements.filter((p) => {
      const codes = p.section_codes ?? [];
      if (examDeptFilter) {
        const meta = parseSectionMeta(codes.join(", "));
        if (!meta.departments.includes(examDeptFilter)) return false;
      }
      if (examSectionFilter && !codes.includes(examSectionFilter)) return false;
      if (!q) return true;
      const haystack = [
        p.exam_code,
        p.course_code,
        p.course_name,
        codes.join(" "),
        p.room_code,
        p.common_group,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [examPlacements, examSearch, examDeptFilter, examSectionFilter]);

  const clearExamFilters = () => {
    setExamSearch("");
    setExamDeptFilter("");
    setExamSectionFilter("");
  };

  useEffect(() => {
    if (classPlacements.length > 0 && !selectedPlacementKey) {
      const first = classPlacements[0];
      setSelectedPlacementKey(entryKey(first));
      setMoveDay(first.day);
      setMoveStartBlock(blockCodeForStartMinute(first.start));
      setMoveRoom(first.room_code);
    }
    if (classPlacements.length > 1 && !swapSecondKey) {
      setSwapSecondKey(entryKey(classPlacements[1]));
    }
  }, [classPlacements, selectedPlacementKey, swapSecondKey]);

  const selectedPlacement = useMemo(
    () => classPlacements.find((p) => entryKey(p) === selectedPlacementKey) ?? null,
    [classPlacements, selectedPlacementKey]
  );

  const secondPlacement = useMemo(
    () => classPlacements.find((p) => entryKey(p) === swapSecondKey) ?? null,
    [classPlacements, swapSecondKey]
  );

  // Feasibility query for the Manual Adjust room dropdown (draft class versions only)
  const selectedRef = selectedPlacement
    ? `${selectedPlacement.session_code}:${selectedPlacement.occurrence}`
    : "";
  const adjustFeasQuery = useQuery({
    queryKey: [
      "timetable",
      "version",
      numericId,
      "feasible",
      selectedRef,
      version?.last_modified ?? "",
    ],
    queryFn: () => api.getFeasibleMoves(numericId, selectedRef),
    enabled: Boolean(version && !isExam && !isPublished && selectedRef && adjustTab === "move"),
    staleTime: 10_000,
  });

  const selectedAdjustSlot = useMemo(() => {
    const slots = adjustFeasQuery.data?.slots ?? [];
    return slots.find((s) => s.day === moveDay && s.start_block === moveStartBlock) ?? null;
  }, [adjustFeasQuery.data, moveDay, moveStartBlock]);

  const validRoomsForAdjustSlot = selectedAdjustSlot?.valid_rooms ?? [];
  const validRoomDupes = useMemo(
    () =>
      getDuplicateRoomDisplayNames(
        validRoomsForAdjustSlot.map((vr) => ({
          code: vr.room_code,
          display_name: vr.room_display,
        }))
      ),
    [validRoomsForAdjustSlot]
  );

  // Keep moveRoom aligned with valid rooms when officer changes day/period in Manual Adjust
  useEffect(() => {
    if (validRoomsForAdjustSlot.length > 0) {
      if (!validRoomsForAdjustSlot.some((r) => r.room_code === moveRoom)) {
        setMoveRoom(validRoomsForAdjustSlot[0].room_code);
      }
    }
  }, [validRoomsForAdjustSlot, moveRoom]);

  const refreshAllVersionData = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ["timetable", "version", numericId] });
    queryClient.invalidateQueries({ queryKey: ["timetable", "versions"] });
  }, [queryClient, numericId]);

  const handleSelectGridEntry = useCallback((entry: OfficerGridEntry) => {
    setSelectedPlacementKey(entryKey(entry));
    setMoveDay(entry.day);
    setMoveStartBlock(entry.start_block || blockCodeForStartMinute(entry.start));
    setMoveRoom(entry.room);
    setAdjustError(null);
    setAdjustSuccess(null);
  }, []);

  const handleSelectPlacement = useCallback((p: ClassPlacement) => {
    setSelectedPlacementKey(entryKey(p));
    setMoveDay(p.day);
    setMoveStartBlock(blockCodeForStartMinute(p.start));
    setMoveRoom(p.room_code);
    setAdjustError(null);
    setAdjustSuccess(null);
  }, []);

  const adjustOptions = useMemo(() => {
    const gridCells = gridQuery.data?.cells ?? [];
    const placementRoomDupes = getDuplicateRoomDisplayNames(
      classPlacements.map((p) => ({
        code: p.room_code,
        display_name: p.room_display,
      }))
    );
    const byKey = new Map<string, string>();
    for (const c of gridCells) {
      const grp = c.group ? ` ${c.group}` : "";
      const secStr = c.sections && c.sections.length > 0 ? `${c.sections.join(", ")} · ` : "";
      const dayLabel = c.day_name || BDU_DAYS.find((d) => d.num === c.day)?.name || `Day ${c.day}`;
      const startPart = c.start_label ? c.start_label.split("-")[0] : "";
      const endPart = c.end_label ? c.end_label.split("-").slice(-1)[0] : "";
      const timeRange =
        startPart && endPart ? `${startPart}-${endPart} EC` : c.start_label || "";
      const roomLabel = resolveRoomDisplayLabel(
        c.room,
        c.room_display,
        roomDisplayMap,
        placementRoomDupes
      );
      byKey.set(
        entryKey(c),
        `${c.course_name} (${c.session_type}${grp} · ${secStr}${dayLabel}, ${timeRange} · ${roomLabel})`
      );
    }

    const baseList =
      !showAllPlacements && gridCells.length > 0
        ? classPlacements.filter(
            (p) =>
              byKey.has(entryKey(p)) ||
              entryKey(p) === selectedPlacementKey ||
              entryKey(p) === swapSecondKey
          )
        : classPlacements;

    return baseList.map((p) => {
      const k = entryKey(p);
      return {
        key: k,
        label:
          byKey.get(k) ??
          formatPlacementFallbackLabel(p, roomDisplayMap, placementRoomDupes),
      };
    });
  }, [
    gridQuery.data,
    showAllPlacements,
    classPlacements,
    roomDisplayMap,
    selectedPlacementKey,
    swapSecondKey,
  ]);

  const moveDayOptions = useMemo(() => {
    const grid = gridQuery.data;
    if (grid && grid.days.length > 0) {
      const nums =
        grid.day_numbers && grid.day_numbers.length === grid.days.length
          ? grid.day_numbers
          : grid.days.map((_, idx) => idx + 1);
      return grid.days.map((name, idx) => ({ num: nums[idx], name }));
    }
    return BDU_DAYS;
  }, [gridQuery.data]);

  const movePeriodOptions = useMemo(() => {
    const fromGrid = extractGridTimeLabels(gridQuery.data);
    if (fromGrid.length > 0) return fromGrid;
    return BDU_TEACHING_BLOCKS.map((b) => ({ code: b.code, label: b.ethiopianLabel }));
  }, [gridQuery.data]);

  const applyMoveMutation = useMutation({
    mutationFn: (vars: {
      session_code: string;
      occurrence: number;
      day: number;
      start_block: string;
      room_code: string;
      partner_start_block?: string | null;
      expected_last_modified?: string | null;
      roomContext?: DropRoomContext | null;
      fromForm?: boolean;
    }) =>
      api.moveSession(numericId, {
        session_code: vars.session_code,
        occurrence: vars.occurrence,
        day: vars.day,
        start_block: vars.start_block,
        room_code: vars.room_code,
        move_pair: true,
        partner_start_block: vars.partner_start_block ?? null,
        expected_last_modified: vars.expected_last_modified ?? version?.last_modified ?? null,
      }),
    onSuccess: (res, vars) => {
      setAdjustError(null);
      setDropNotice(null);
      const dName = moveDayOptions.find((d) => d.num === vars.day)?.name ?? `Day ${vars.day}`;
      const blk = movePeriodOptions.find((b) => b.code === vars.start_block);
      const timeStr = blk ? `${blk.label} EC` : vars.start_block;
      const msg =
        res.display_message ||
        `Moved session to ${dName}, ${timeStr} in ${
          roomDisplayMap.get(vars.room_code) ?? vars.room_code
        } (0 violations).`;
      setAdjustSuccess(null);
      setMoveToast({
        message: msg,
        canUndo: res.can_undo ?? true,
        roomContext: vars.roomContext
          ? { ...vars.roomContext, current_room: vars.room_code }
          : null,
      });
      setPickerEntry(null);
      refreshAllVersionData();
    },
    onError: (err, vars) => {
      if (err instanceof ApiError && err.status === 409) {
        refreshAllVersionData();
      }
      if (vars.fromForm) {
        setAdjustSuccess(null);
        setAdjustError(extractRejectInfo(err));
      } else {
        const info = extractRejectInfo(err);
        const detailSuffix =
          info.labels.length > 0 ? ` (${info.labels.join(", ")})` : "";
        setDropNotice(`${info.message}${detailSuffix}`);
        setPickerError(`${info.message}${detailSuffix}`);
      }
    },
  });

  const applySwapMutation = useMutation({
    mutationFn: (vars: {
      first_session_code: string;
      first_occurrence: number;
      second_session_code: string;
      second_occurrence: number;
      expected_last_modified?: string | null;
      fromForm?: boolean;
    }) =>
      api.swapSessions(numericId, {
        first_session_code: vars.first_session_code,
        first_occurrence: vars.first_occurrence,
        second_session_code: vars.second_session_code,
        second_occurrence: vars.second_occurrence,
        expected_last_modified: vars.expected_last_modified ?? version?.last_modified ?? null,
      }),
    onSuccess: (res, vars) => {
      setAdjustError(null);
      setDropNotice(null);
      const msg = res.display_message || "Swapped sessions (0 violations).";
      setAdjustSuccess(null);
      setMoveToast({ message: msg, canUndo: res.can_undo ?? true, roomContext: null });
      setPickerEntry(null);
      refreshAllVersionData();
    },
    onError: (err, vars) => {
      if (err instanceof ApiError && err.status === 409) {
        refreshAllVersionData();
      }
      if (vars.fromForm) {
        setAdjustSuccess(null);
        setAdjustError(extractRejectInfo(err));
      } else {
        const info = extractRejectInfo(err);
        setDropNotice(info.message);
        setPickerError(info.message);
      }
    },
  });

  const undoMutation = useMutation({
    mutationFn: () => api.undoVersionEdit(numericId, version?.last_modified ?? null),
    onSuccess: (res) => {
      setDropNotice(null);
      setAdjustError(null);
      setMoveToast({
        message: res.display_message || "Undid last manual change.",
        canUndo: res.can_undo ?? false,
        roomContext: null,
      });
      refreshAllVersionData();
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) {
        refreshAllVersionData();
      }
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not undo change.",
      });
    },
  });

  const redoMutation = useMutation({
    mutationFn: () => api.redoVersionEdit(numericId, version?.last_modified ?? null),
    onSuccess: (res) => {
      setDropNotice(null);
      setAdjustError(null);
      setMoveToast({
        message: res.display_message || "Redid manual change.",
        canUndo: res.can_undo ?? true,
        roomContext: null,
      });
      refreshAllVersionData();
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) {
        refreshAllVersionData();
      }
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not redo change.",
      });
    },
  });

  // Keyboard shortcuts Ctrl+Z / Ctrl+Y for Undo / Redo when not editing form inputs
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (isExam || isPublished) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "SELECT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable)
      ) {
        return;
      }
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z") {
        if (version?.can_undo && !undoMutation.isPending) {
          e.preventDefault();
          undoMutation.mutate();
        }
      } else if (
        ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") ||
        ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "z")
      ) {
        if (version?.can_redo && !redoMutation.isPending) {
          e.preventDefault();
          redoMutation.mutate();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isExam, isPublished, version?.can_undo, version?.can_redo, undoMutation, redoMutation]);

  const publishMutation = useMutation({
    mutationFn: () => api.publishVersion(numericId),
    onSuccess: () => {
      setActionBanner({
        kind: "success",
        text: "Version published. It is now visible to students on the public timetable page.",
      });
      setMoveToast(null);
      refreshAllVersionData();
    },
    onError: (err) => {
      const info = extractRejectInfo(err);
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? info.message : "Could not publish version.",
        violations: info.violations.length > 0 ? info.violations : undefined,
      });
      if (err instanceof ApiError && err.status === 409) {
        refreshAllVersionData();
      }
    },
  });

  const unpublishMutation = useMutation({
    mutationFn: () => api.unpublishVersion(numericId),
    onSuccess: () => {
      setActionBanner({ kind: "success", text: "Version unpublished and returned to draft." });
      refreshAllVersionData();
    },
    onError: (err) => {
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not unpublish version.",
      });
    },
  });

  const handleFetchFeasible = useCallback(
    (entry: OfficerGridEntry) =>
      api.getFeasibleMoves(numericId, `${entry.session_code}:${entry.occurrence}`),
    [numericId]
  );

  const handleDropMove = useCallback(
    (
      entry: OfficerGridEntry,
      slot: SlotFeasibilityInfo,
      roomCode: string,
      feas: FeasibleMovesResponse
    ) => {
      applyMoveMutation.mutate({
        session_code: entry.session_code,
        occurrence: entry.occurrence,
        day: slot.day,
        start_block: slot.primary_start_block,
        partner_start_block: slot.partner_start_block,
        room_code: roomCode,
        expected_last_modified: feas.last_modified,
        roomContext:
          slot.valid_rooms.length > 1
            ? {
                session_code: entry.session_code,
                occurrence: entry.occurrence,
                day: slot.day,
                start_block: slot.primary_start_block,
                partner_start_block: slot.partner_start_block,
                current_room: roomCode,
                valid_rooms: slot.valid_rooms,
              }
            : null,
      });
    },
    [applyMoveMutation]
  );

  const handleDropSwap = useCallback(
    (entry: OfficerGridEntry, candidate: SwapCandidateInfo, feas: FeasibleMovesResponse) => {
      applySwapMutation.mutate({
        first_session_code: entry.session_code,
        first_occurrence: entry.occurrence,
        second_session_code: candidate.session_code,
        second_occurrence: candidate.occurrence,
        expected_last_modified: feas.last_modified,
      });
    },
    [applySwapMutation]
  );

  const handleOpenMovePicker = useCallback(
    (entry: OfficerGridEntry) => {
      setPickerEntry(entry);
      setPickerFeas(null);
      setPickerError(null);
      setPickerLoading(true);
      api
        .getFeasibleMoves(numericId, `${entry.session_code}:${entry.occurrence}`)
        .then((res) => {
          setPickerFeas(res);
          setPickerLoading(false);
        })
        .catch((err) => {
          setPickerError(
            err instanceof Error ? err.message : "Could not load valid destinations."
          );
          setPickerLoading(false);
        });
    },
    [numericId]
  );

  const handleExport = async (
    format: "pdf" | "excel",
    scope: PdfExportScope = "full",
    examPdfLayout: ExamPdfLayout = "bdu",
    examExcelLayout: ExamExcelLayout = "bdu"
  ) => {
    if (!version) return;
    setActionBanner(null);
    setExportBusy(true);
    try {
      if (isExam) {
        const blob =
          format === "pdf"
            ? await api.exportExamPdf(version.id, examPdfLayout)
            : await api.exportExamExcel(version.id, examExcelLayout);
        const suffix =
          format === "pdf"
            ? examPdfLayout === "full"
              ? ""
              : `_${examPdfLayout}`
            : examExcelLayout === "master"
              ? ""
              : `_${examExcelLayout}`;
        triggerBlobDownload(
          blob,
          `${version.exam_kind === "final" ? "final" : "mid"}_exam_timetable_v${version.version_number}${suffix}.${format === "pdf" ? "pdf" : "xlsx"}`
        );
        setExamExportFormat(null);
      } else {
        const blob =
          format === "pdf"
            ? await api.exportClassPdf(version.id, scope)
            : await api.exportClassExcel(version.id);
        const pdfName =
          scope === "full"
            ? `class_timetable_v${version.version_number}.pdf`
            : `class_timetable_v${version.version_number}_${scope}.pdf`;
        triggerBlobDownload(
          blob,
          format === "pdf" ? pdfName : `class_timetable_v${version.version_number}.xlsx`
        );
      }
      if (format === "pdf") {
        recordPdfExported(version.term_id, isExam ? "exam" : "class", version.id);
      }
      if (format === "pdf" && !isExam) {
        setExportModalOpen(false);
      }
      setActionBanner({
        kind: "success",
        text: `${format === "pdf" ? "PDF" : "Excel"} export downloaded.`,
      });
    } catch (err) {
      setActionBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : `Failed to export ${format.toUpperCase()}.`,
      });
    } finally {
      setExportBusy(false);
    }
  };

  if (versionQuery.isLoading) {
    return (
      <div className="card">
        <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading timetable version…</p>
      </div>
    );
  }

  if (versionQuery.isError || !version) {
    return (
      <div className="card">
        <div className="alert alert-error" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">Could not load version #{versionId}.</div>
        </div>
        <Link to="/staff/timetable/generate" className="btn btn-sm">
          <ArrowLeft size={15} strokeWidth={1.5} aria-hidden="true" />
          <span>Back to Generate &amp; Versions</span>
        </Link>
      </div>
    );
  }

  const violations = version.violations;
  const hasViolations = violations.length > 0;
  const blockReason = hasViolations
    ? `Blocked: ${violations.length} violation(s) must be resolved first.`
    : undefined;

  const examDays =
    version?.exam_days && version.exam_days.length > 0
      ? version.exam_days
      : Array.from(new Set(examPlacements.map((p) => p.day)));
  const examSlots =
    version?.exam_slots && version.exam_slots.length > 0
      ? version.exam_slots
      : Array.from(new Set(examPlacements.map((p) => p.slot_code))).map((code, idx) => ({
          code,
          label:
            examPlacements.find((p) => p.slot_code === code)?.slot_label || code,
          order: idx,
        }));
  const allTermRoomOptions =
    rooms.length > 0
      ? rooms.map((r) => ({
          code: r.code,
          label: formatRoomOptionLabel(
            r.code,
            roomDisplayMap.get(r.code) ?? r.display_name
          ),
        }))
      : Array.from(new Set(classPlacements.map((p) => p.room_code)))
          .sort()
          .map((code) => ({ code, label: code }));

  const validRoomCodeSet = new Set(validRoomsForAdjustSlot.map((r) => r.room_code));
  const otherTermRooms = allTermRoomOptions.filter((r) => !validRoomCodeSet.has(r.code));
  const editHistory = version.edit_history ?? [];

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 14, alignItems: "flex-start" }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ marginBottom: 4 }}>
            <Link
              to={isExam ? "/staff/timetable/exams" : "/staff/timetable/generate"}
              className="btn btn-ghost btn-sm"
              style={{ paddingLeft: 4, height: 30 }}
            >
              <ArrowLeft size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>Back to {isExam ? "Exam Schedule" : "Generate & Versions"}</span>
            </Link>
          </div>
          <h1 className="page-title" style={{ marginBottom: 4 }}>
            {isExam
              ? `${version.exam_kind === "final" ? "Final" : "Mid-"} Exam Schedule — Version v${version.version_number}`
              : `Class Timetable — Version v${version.version_number}`}
          </h1>
          <div className="row" style={{ fontSize: "0.875rem", color: "var(--text-secondary)", gap: 10 }}>
            <span
              className={`badge ${
                version.status === "published" ? "badge-success" : "badge-neutral"
              }`}
            >
              {version.status === "published" && <span className="status-dot" />}
              {version.status}
            </span>
            {isExam && version.exam_duration_minutes && (
              <span className="badge badge-neutral mono">{version.exam_duration_minutes} min</span>
            )}
            {isExam && version.min_rest_days_hard && (version.min_rest_days ?? 0) > 0 && (
              <span className="badge badge-neutral">
                ≥ {version.min_rest_days} free day{version.min_rest_days === 1 ? "" : "s"}
              </span>
            )}
            {(() => {
              const q = formatSolverQuality(version.solver_status);
              return (
                <span title={q.tooltip || undefined} style={{ cursor: q.tooltip ? "help" : undefined }}>
                  Quality: {q.label}
                </span>
              );
            })()}
            <span className="mono">Seed {version.seed ?? "—"}</span>
            <span className="mono">Penalty {version.objective_value ?? "—"}</span>
            {version.manually_edited && (
              <span className="badge badge-warning" data-testid="manually-edited-badge">
                Manually edited
              </span>
            )}
          </div>
        </div>

        {/* Grouped Studio Action Bar */}
        <div className="stack" style={{ alignItems: "flex-end", gap: 6 }}>
          <div className="row" style={{ gap: 8 }}>
            {!isExam && (
              <div className="toolbar-group">
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid="undo-btn"
                  disabled={isPublished || !version.can_undo || undoMutation.isPending}
                  title={
                    isPublished
                      ? "Unpublish this version to undo changes"
                      : version.can_undo
                        ? "Undo last manual change (Ctrl+Z)"
                        : "Nothing to undo"
                  }
                  onClick={() => undoMutation.mutate()}
                >
                  <Undo2 size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Undo</span>
                  <kbd className="kbd" aria-hidden="true">
                    Ctrl Z
                  </kbd>
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid="redo-btn"
                  disabled={isPublished || !version.can_redo || redoMutation.isPending}
                  title={
                    isPublished
                      ? "Unpublish this version to redo changes"
                      : version.can_redo
                        ? "Redo last undone change (Ctrl+Y)"
                        : "Nothing to redo"
                  }
                  onClick={() => redoMutation.mutate()}
                >
                  <Redo2 size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Redo</span>
                </button>
                <span className="toolbar-divider" aria-hidden="true" />
              </div>
            )}

            <div className="toolbar-group">
              {version.status === "published" ? (
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={unpublishMutation.isPending}
                  onClick={() => unpublishMutation.mutate()}
                >
                  {unpublishMutation.isPending ? "Unpublishing…" : "Unpublish"}
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  data-guide-target="publish-btn"
                  disabled={hasViolations || publishMutation.isPending}
                  title={blockReason}
                  onClick={() => publishMutation.mutate()}
                >
                  <Globe size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>{publishMutation.isPending ? "Publishing…" : "Publish"}</span>
                </button>
              )}

              <button
                type="button"
                className="btn btn-sm"
                data-guide-target="export-pdf-btn"
                disabled={hasViolations}
                title={blockReason}
                onClick={() => {
                  if (isExam) {
                    setExamExportFormat("pdf");
                  } else {
                    setExportModalOpen(true);
                  }
                }}
              >
                <Download size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Export PDF</span>
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={hasViolations}
                title={blockReason}
                onClick={() => {
                  if (isExam) {
                    setExamExportFormat("excel");
                  } else {
                    void handleExport("excel");
                  }
                }}
              >
                <FileSpreadsheet size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Export Excel</span>
              </button>
            </div>
          </div>
          {hasViolations ? (
            <div
              style={{ fontSize: "0.8125rem", color: "var(--danger)", fontWeight: 500 }}
              data-testid="disabled-actions-reason"
            >
              Publish and Export are disabled while {violations.length} violation(s) exist.
            </div>
          ) : (
            <div className="action-hint">
              {isPublished
                ? "Published — live on the public student page and locked against edits."
                : isExam && (version.exceptions?.total_count ?? 0) > 0
                  ? `Review ${version.exceptions!.total_count} officer exception(s) below before publishing.`
                  : "Publishing makes this version live for students and locks it against edits."}
            </div>
          )}
        </div>
      </div>

      <GettingStartedGuide
        flow={isExam ? "exam" : "class"}
        termId={version.term_id}
        currentVersionId={version.id}
        currentVersionViolationsCount={violations.length}
        publishError={actionBanner?.kind === "error" ? actionBanner.text : null}
      />

      {actionBanner && (
        <div
          className={`alert ${actionBanner.kind === "success" ? "alert-success" : "alert-error"}`}
          role={actionBanner.kind === "error" ? "alert" : "status"}
          data-testid={actionBanner.kind === "error" ? "action-error-banner" : "action-success-banner"}
        >
          {actionBanner.kind === "success" ? (
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          )}
          <div className="alert-body">
            {actionBanner.violations && actionBanner.violations.length > 0 ? (
              <>
                <strong>{actionBanner.text}</strong>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                  {actionBanner.violations.map((v, idx) => (
                    <li key={`${v.kind}-${idx}`} style={{ marginBottom: 4 }}>
                      <span className="badge badge-danger" style={{ marginRight: 6 }}>
                        {getRuleLabel(v.kind, v.rule_label)}
                      </span>
                      <code className="rule-id-muted">({v.kind})</code>{" "}
                      <span>{v.display_message || v.message}</span>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              actionBanner.text
            )}
          </div>
        </div>
      )}

      {/* Post-drop Toast with Room Switcher & Undo */}
      {moveToast && (
        <div className="move-toast" role="status" aria-live="polite" data-testid="move-toast">
          <div className="row" style={{ gap: 8 }}>
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" style={{ flexShrink: 0 }} />
            <span>{moveToast.message}</span>
          </div>
          <div className="move-toast-actions">
            {moveToast.roomContext && moveToast.roomContext.valid_rooms.length > 1 && !isPublished && (
              <label className="row" style={{ gap: 6, fontSize: "0.875rem", fontWeight: 500 }}>
                <span>Room:</span>
                <select
                  aria-label="Switch room for moved session"
                  className="select"
                  style={{ height: 34, padding: "0 10px", fontSize: "0.875rem", width: "auto" }}
                  value={moveToast.roomContext.current_room}
                  disabled={applyMoveMutation.isPending}
                  onChange={(e) => {
                    const ctx = moveToast.roomContext;
                    if (!ctx) return;
                    applyMoveMutation.mutate({
                      session_code: ctx.session_code,
                      occurrence: ctx.occurrence,
                      day: ctx.day,
                      start_block: ctx.start_block,
                      partner_start_block: ctx.partner_start_block,
                      room_code: e.target.value,
                      expected_last_modified: version.last_modified ?? null,
                      roomContext: ctx,
                    });
                  }}
                >
                  {(() => {
                    const toastRoomDupes = getDuplicateRoomDisplayNames(
                      moveToast.roomContext!.valid_rooms.map((vr) => ({
                        code: vr.room_code,
                        display_name: vr.room_display,
                      }))
                    );
                    return moveToast.roomContext!.valid_rooms.map((vr) => (
                      <option key={vr.room_code} value={vr.room_code}>
                        {resolveRoomDisplayLabel(
                          vr.room_code,
                          vr.room_display,
                          roomDisplayMap,
                          toastRoomDupes
                        )}
                        {vr.is_home_room ? " (Home)" : ""}
                      </option>
                    ));
                  })()}
                </select>
              </label>
            )}
            {moveToast.canUndo && !isPublished && (
              <button
                type="button"
                className="btn btn-sm"
                data-testid="toast-undo-btn"
                disabled={undoMutation.isPending}
                onClick={() => undoMutation.mutate()}
              >
                <Undo2 size={13} strokeWidth={1.5} aria-hidden="true" />
                <span>Undo</span>
              </button>
            )}
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setMoveToast(null)}
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* Cancelled / Blocked Drop Notice */}
      {dropNotice && (
        <div
          className="alert alert-warning"
          role="status"
          aria-live="polite"
          data-testid="drop-cancelled-notice"
        >
          <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">{dropNotice}</div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setDropNotice(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Validation Status: Compact single-line strip when 0 violations, prominent card when >0 */}
      {!hasViolations ? (
        <section
          className="validation-strip"
          style={{ marginBottom: 12, padding: "10px 14px" }}
          aria-labelledby="violations-heading"
          data-testid="violation-panel"
          data-guide-target="violations-panel"
        >
          <div className="validation-strip-left">
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
            <span id="violations-heading" style={{ fontWeight: 600 }}>
              Rule Validation Report:
            </span>
            <span>
              0 violations — satisfies all hard timetable rules and is ready to publish or export.
            </span>
          </div>
          <span className="badge badge-success" style={{ whiteSpace: "nowrap", flexShrink: 0 }}>
            0 violations
          </span>
        </section>
      ) : (
        <section
          className="card"
          aria-labelledby="violations-heading"
          data-testid="violation-panel"
          data-guide-target="violations-panel"
        >
          <div className="card-header">
            <h2 id="violations-heading" className="card-title">
              Rule Validation Report
            </h2>
            <span className="badge badge-danger">
              {violations.length} {violations.length === 1 ? "violation" : "violations"}
            </span>
          </div>

          <div className="stack">
            <div className="alert alert-error" style={{ marginBottom: 0 }}>
              <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
              <div className="alert-body">
                {violations.length} rule violation(s) detected. Resolve all violations before
                publishing or exporting.
              </div>
            </div>
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {violations.map((v, idx) => (
                <li key={idx} style={{ marginBottom: 8 }}>
                  <span className="badge badge-danger" style={{ marginRight: 6 }}>
                    {getRuleLabel(v.kind, v.rule_label)}
                  </span>
                  <code className="rule-id-muted">({v.kind})</code>{" "}
                  <span>{v.display_message || v.message}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}

      {/* Class Schedule Viewer + Operations Workbench */}
      {!isExam ? (
        <>
          <section
            className="card"
            aria-labelledby="grid-viewer-heading"
            data-guide-target="class-viewer-grid"
          >
            <div className="card-header" style={{ marginBottom: 12 }}>
              <h2 id="grid-viewer-heading" className="card-title">
                Timetable Grid (BDU 10-Period Layout)
              </h2>
              <div className="tabs" role="tablist" aria-label="Grid View Mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "section"}
                  className="tab-btn"
                  onClick={() => setViewMode("section")}
                >
                  <Users size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>By Section</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "teacher"}
                  className="tab-btn"
                  onClick={() => setViewMode("teacher")}
                >
                  <UserCheck size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>By Teacher</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === "room"}
                  className="tab-btn"
                  onClick={() => setViewMode("room")}
                >
                  <Building2 size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>By Room</span>
                </button>
              </div>
            </div>

            {isPublished && (
              <div
                className="alert alert-info"
                role="status"
                data-testid="published-lock-banner"
                style={{ marginBottom: 12, padding: "10px 14px" }}
              >
                <Lock size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">
                  <strong>Published timetable is locked.</strong> Click <strong>Unpublish</strong>{" "}
                  above before dragging, moving, or swapping sessions.
                </div>
              </div>
            )}

            {resourcesQuery.isLoading ? (
              <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading schedule resources…</p>
            ) : (
              <div className="stack" style={{ gap: 10 }}>
                {viewMode === "section" &&
                  (sections.length === 0 ? (
                    <EmptyState
                      icon={<Users size={18} strokeWidth={1.5} />}
                      title="No sections in this term"
                      description="Import a workbook with sections to view section schedules."
                    />
                  ) : (
                    <div className="row" style={{ gap: 10, alignItems: "center" }}>
                      <label
                        htmlFor="section-picker"
                        style={{
                          fontSize: "0.875rem",
                          fontWeight: 600,
                          color: "var(--text-secondary)",
                          whiteSpace: "nowrap",
                        }}
                      >
                        Section ({sections.length})
                      </label>
                      <select
                        id="section-picker"
                        className="select"
                        style={{ maxWidth: 400, flex: "1 1 240px", height: 38 }}
                        value={selectedSectionKey}
                        onChange={(e) => setSelectedSectionKey(e.target.value)}
                      >
                        {sections.map((s) => (
                          <option key={s.key} value={s.key}>
                            {s.display_name} — {s.department || s.program} (Year {s.year})
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}

                {viewMode === "teacher" &&
                  (teachers.length === 0 ? (
                    <EmptyState
                      icon={<UserCheck size={18} strokeWidth={1.5} />}
                      title="No instructors in this term"
                      description="Import a workbook with instructors to view teacher schedules."
                    />
                  ) : (
                    <div className="row" style={{ gap: 10, alignItems: "center" }}>
                      <label
                        htmlFor="teacher-picker"
                        style={{
                          fontSize: "0.875rem",
                          fontWeight: 600,
                          color: "var(--text-secondary)",
                          whiteSpace: "nowrap",
                        }}
                      >
                        Instructor ({teachers.length})
                      </label>
                      <select
                        id="teacher-picker"
                        className="select"
                        style={{ maxWidth: 400, flex: "1 1 240px", height: 38 }}
                        value={selectedTeacherKey}
                        onChange={(e) => setSelectedTeacherKey(e.target.value)}
                      >
                        {teachers.map((t) => (
                          <option key={t.key} value={t.key}>
                            {t.title ? `${t.title} ${t.name}` : t.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}

                {viewMode === "room" &&
                  (rooms.length === 0 ? (
                    <EmptyState
                      icon={<Building2 size={18} strokeWidth={1.5} />}
                      title="No rooms in this term"
                      description="Import a workbook with rooms to view room occupancy schedules."
                    />
                  ) : (
                    <div className="row" style={{ gap: 10, alignItems: "center" }}>
                      <label
                        htmlFor="room-picker"
                        style={{
                          fontSize: "0.875rem",
                          fontWeight: 600,
                          color: "var(--text-secondary)",
                          whiteSpace: "nowrap",
                        }}
                      >
                        Room ({rooms.length})
                      </label>
                      <select
                        id="room-picker"
                        className="select"
                        style={{ maxWidth: 420, flex: "1 1 240px", height: 38 }}
                        value={selectedRoomKey}
                        onChange={(e) => setSelectedRoomKey(e.target.value)}
                      >
                        {rooms.map((r) => (
                          <option key={r.key} value={r.key}>
                            {formatRoomOptionLabel(
                              r.code,
                              roomDisplayMap.get(r.code) ?? r.display_name
                            )}{" "}
                            ({(r.room_types && r.room_types.length > 0 ? r.room_types : [r.room_type])
                              .map((rt) => humanizeToken(rt))
                              .join(" / ")}, cap {r.capacity})
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}

                {activeResourceKey && gridQuery.isLoading && (
                  <p style={{ color: "var(--text-muted)", margin: 0 }}>Loading grid…</p>
                )}

                {activeResourceKey && gridQuery.isError && (
                  <div className="alert alert-error" role="alert">
                    <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                    <div className="alert-body">Could not load the selected timetable grid.</div>
                  </div>
                )}

                {gridQuery.data &&
                  (classPlacements.length === 0 ? (
                    <EmptyState
                      icon={<Building2 size={18} strokeWidth={1.5} />}
                      title="No sessions placed in this version"
                      description="This version does not contain any placed sessions."
                    />
                  ) : (
                    <BduOfficerGrid
                      grid={gridQuery.data}
                      selectedKey={selectedPlacementKey}
                      onSelectEntry={handleSelectGridEntry}
                      locked={isPublished}
                      roomDisplayMap={roomDisplayMap}
                      onFetchFeasibleMoves={handleFetchFeasible}
                      onDropMove={handleDropMove}
                      onDropSwap={handleDropSwap}
                      onDropCancelled={(msg) => setDropNotice(msg)}
                      onOpenMovePicker={handleOpenMovePicker}
                    />
                  ))}
              </div>
            )}
          </section>

          {/* Two-Column Operations Workbench: Manual Review & Adjust + Edit History */}
          <div className="workbench-split">
            {/* Manual Adjust Panel */}
            <section
              className="card"
              style={{ marginBottom: 0 }}
              aria-labelledby="manual-adjust-heading"
              data-guide-target="manual-adjust-panel"
            >
              <div className="card-header" style={isPublished ? { marginBottom: 12 } : undefined}>
                <div>
                  <h2 id="manual-adjust-heading" className="card-title">
                    Manual Review &amp; Adjust
                  </h2>
                  <p className="card-desc">
                    {isPublished
                      ? "Editing controls are hidden while this timetable is published"
                      : "Every move or swap is re-validated against all hard constraints before saving"}
                  </p>
                </div>
                {isPublished ? (
                  <span className="badge badge-neutral">
                    <Lock size={12} strokeWidth={1.75} aria-hidden="true" />
                    Locked
                  </span>
                ) : (
                  <div className="tabs" role="tablist" aria-label="Adjustment Mode">
                    <button
                      type="button"
                      role="tab"
                      aria-selected={adjustTab === "move"}
                      className="tab-btn"
                      onClick={() => {
                        setAdjustTab("move");
                        setAdjustError(null);
                        setAdjustSuccess(null);
                      }}
                    >
                      <Move size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>Move Session</span>
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={adjustTab === "swap"}
                      className="tab-btn"
                      onClick={() => {
                        setAdjustTab("swap");
                        setAdjustError(null);
                        setAdjustSuccess(null);
                      }}
                    >
                      <ArrowLeftRight size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>Swap Sessions</span>
                    </button>
                  </div>
                )}
              </div>

              {isPublished ? (
                <div className="inset-band" style={{ fontSize: "0.9375rem", color: "var(--text-secondary)", lineHeight: 1.5 }}>
                  Manual adjustments are disabled because this version is live on the public student
                  timetable. Click <strong>Unpublish</strong> in the header above to return it to
                  draft and unlock editing.
                </div>
              ) : (
                <>
                  {adjustSuccess && (
                    <div className="alert alert-success" role="status">
                      <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
                      <div className="alert-body">{adjustSuccess}</div>
                    </div>
                  )}

                  {adjustError && (
                    <div className="alert alert-error" role="alert" data-testid="adjust-error-banner">
                      <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                      <div className="alert-body">
                        <strong>{adjustError.message}</strong>
                        {adjustError.kinds.length > 0 && (
                          <div
                            style={{
                              marginTop: 6,
                              display: "flex",
                              flexWrap: "wrap",
                              alignItems: "center",
                              gap: 6,
                            }}
                          >
                            <span>Rule(s) violated:</span>
                            {adjustError.kinds.map((k, idx) => (
                              <React.Fragment key={k}>
                                <span className="badge badge-danger">
                                  {adjustError.labels[idx] || getRuleLabel(k)}
                                </span>
                                <code className="rule-id-muted">({k})</code>
                                {idx < adjustError.kinds.length - 1 ? " " : ""}
                              </React.Fragment>
                            ))}
                          </div>
                        )}
                        {adjustError.violations.length > 0 && (
                          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                            {adjustError.violations.map((v, i) => (
                              <li key={i}>
                                <strong>{getRuleLabel(v.kind, v.rule_label)}</strong>
                                <code className="rule-id-muted">({v.kind})</code>:{" "}
                                {v.display_message || v.message}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>
                  )}

                  {classPlacements.length === 0 ? (
                    <p style={{ color: "var(--text-muted)", margin: 0 }}>
                      No placements available to adjust in this version.
                    </p>
                  ) : (
                    <div className="stack">
                      {classPlacements.length > 25 && (
                        <label
                          className="row"
                          style={{ gap: 6, fontSize: "0.875rem", color: "var(--text-secondary)" }}
                        >
                          <input
                            type="checkbox"
                            checked={showAllPlacements}
                            onChange={(e) => setShowAllPlacements(e.target.checked)}
                          />
                          <span>
                            Show all {classPlacements.length} sessions in this term (otherwise showing
                            sessions from the current grid view)
                          </span>
                        </label>
                      )}

                      {adjustTab === "move" ? (
                        <>
                          {adjustFeasQuery.data?.unit_description && (
                            <div className="alert alert-info" style={{ marginBottom: 0 }}>
                              <AlertCircle size={15} strokeWidth={1.5} aria-hidden="true" />
                              <div className="alert-body">{adjustFeasQuery.data.unit_description}</div>
                            </div>
                          )}

                          {selectedAdjustSlot &&
                            !selectedAdjustSlot.valid &&
                            !selectedAdjustSlot.is_current &&
                            selectedAdjustSlot.blocking_reasons.length > 0 && (
                              <div
                                className="alert alert-warning"
                                style={{ marginBottom: 0 }}
                                data-testid="adjust-slot-warning"
                              >
                                <AlertCircle size={15} strokeWidth={1.5} aria-hidden="true" />
                                <div className="alert-body">
                                  <strong>Selected slot has no valid room:</strong>{" "}
                                  {selectedAdjustSlot.blocking_reasons
                                    .map((r) =>
                                      formatReasonLine(
                                        r.rule_label || r.kind,
                                        r.display_message || r.message
                                      )
                                    )
                                    .join(" · ")}
                                </div>
                              </div>
                            )}

                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              if (!selectedPlacement) return;
                              applyMoveMutation.mutate({
                                session_code: selectedPlacement.session_code,
                                occurrence: selectedPlacement.occurrence,
                                day: moveDay,
                                start_block: selectedAdjustSlot?.primary_start_block || moveStartBlock,
                                partner_start_block: selectedAdjustSlot?.partner_start_block ?? null,
                                room_code: moveRoom,
                                expected_last_modified:
                                  adjustFeasQuery.data?.last_modified ?? version.last_modified ?? null,
                                fromForm: true,
                              });
                            }}
                            className="form-grid"
                          >
                            <div className="field" style={{ gridColumn: "1 / -1" }}>
                              <label htmlFor="move-session">Session Placement</label>
                              <select
                                id="move-session"
                                className="select"
                                value={selectedPlacementKey}
                                onChange={(e) => {
                                  const found = classPlacements.find(
                                    (p) => entryKey(p) === e.target.value
                                  );
                                  if (found) handleSelectPlacement(found);
                                }}
                              >
                                {adjustOptions.map((opt) => (
                                  <option key={opt.key} value={opt.key}>
                                    {opt.label}
                                  </option>
                                ))}
                              </select>
                            </div>

                            <div className="field">
                              <label htmlFor="move-day">Target Day</label>
                              <select
                                id="move-day"
                                className="select"
                                value={moveDay}
                                onChange={(e) => setMoveDay(Number(e.target.value))}
                              >
                                {moveDayOptions.map((d) => (
                                  <option key={d.num} value={d.num}>
                                    {d.name}
                                  </option>
                                ))}
                              </select>
                            </div>

                            <div className="field">
                              <label htmlFor="move-period">Target Start Period</label>
                              <select
                                id="move-period"
                                className="select"
                                value={moveStartBlock}
                                onChange={(e) => setMoveStartBlock(e.target.value)}
                              >
                                {movePeriodOptions.map((b) => (
                                  <option key={b.code} value={b.code}>
                                    {b.code} ({b.label})
                                  </option>
                                ))}
                              </select>
                            </div>

                            <div className="field">
                              <label htmlFor="move-room">
                                Target Room{" "}
                                {validRoomsForAdjustSlot.length > 0 && (
                                  <span style={{ color: "var(--success)", fontWeight: 500 }}>
                                    ({validRoomsForAdjustSlot.length} valid)
                                  </span>
                                )}
                              </label>
                              <select
                                id="move-room"
                                className="select"
                                value={moveRoom}
                                onChange={(e) => setMoveRoom(e.target.value)}
                                required
                              >
                                {validRoomsForAdjustSlot.length > 0 && (
                                  <optgroup label="Valid rooms for this slot">
                                    {validRoomsForAdjustSlot.map((vr) => (
                                      <option key={vr.room_code} value={vr.room_code}>
                                        {resolveRoomDisplayLabel(
                                          vr.room_code,
                                          vr.room_display,
                                          roomDisplayMap,
                                          validRoomDupes
                                        )}
                                        {vr.is_home_room ? " (Home)" : ""}
                                        {vr.quality_delta.summary[0]
                                          ? ` — ${vr.quality_delta.summary[0]}`
                                          : ""}
                                      </option>
                                    ))}
                                  </optgroup>
                                )}
                                {otherTermRooms.length > 0 && (
                                  <optgroup
                                    label={
                                      validRoomsForAdjustSlot.length > 0
                                        ? "Other term rooms (blocked at this slot)"
                                        : "Term rooms"
                                    }
                                  >
                                    {otherTermRooms.map((r) => (
                                      <option key={r.code} value={r.code}>
                                        {r.label}
                                      </option>
                                    ))}
                                  </optgroup>
                                )}
                              </select>
                            </div>

                            <div style={{ gridColumn: "1 / -1" }}>
                              <button
                                type="submit"
                                className="btn btn-primary"
                                disabled={
                                  !selectedPlacement ||
                                  !moveRoom ||
                                  applyMoveMutation.isPending
                                }
                              >
                                {applyMoveMutation.isPending ? "Validating Move…" : "Apply Move"}
                              </button>
                            </div>
                          </form>
                        </>
                      ) : (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            if (!selectedPlacement || !secondPlacement) return;
                            applySwapMutation.mutate({
                              first_session_code: selectedPlacement.session_code,
                              first_occurrence: selectedPlacement.occurrence,
                              second_session_code: secondPlacement.session_code,
                              second_occurrence: secondPlacement.occurrence,
                              expected_last_modified: version.last_modified ?? null,
                              fromForm: true,
                            });
                          }}
                          className="stack"
                        >
                          <div className="field">
                            <label htmlFor="swap-first">First Placement</label>
                            <select
                              id="swap-first"
                              className="select"
                              value={selectedPlacementKey}
                              onChange={(e) => setSelectedPlacementKey(e.target.value)}
                            >
                              {adjustOptions.map((opt) => (
                                <option key={opt.key} value={opt.key}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                          </div>

                          <div className="field">
                            <label htmlFor="swap-second">Second Placement</label>
                            <select
                              id="swap-second"
                              className="select"
                              value={swapSecondKey}
                              onChange={(e) => setSwapSecondKey(e.target.value)}
                            >
                              {adjustOptions.map((opt) => (
                                <option key={opt.key} value={opt.key}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                          </div>

                          <div>
                            <button
                              type="submit"
                              className="btn btn-primary"
                              disabled={
                                !selectedPlacement ||
                                !secondPlacement ||
                                selectedPlacementKey === swapSecondKey ||
                                applySwapMutation.isPending
                              }
                            >
                              {applySwapMutation.isPending ? "Validating Swap…" : "Swap Placements"}
                            </button>
                          </div>
                        </form>
                      )}
                    </div>
                  )}
                </>
              )}
            </section>

            {/* Manual Edit History Panel */}
            <section
              className="card"
              style={{ marginBottom: 0 }}
              aria-labelledby="history-heading"
              data-testid="edit-history-panel"
            >
              <div className="card-header">
                <div>
                  <h2 id="history-heading" className="card-title">
                    <History
                      size={15}
                      strokeWidth={1.5}
                      aria-hidden="true"
                      style={{ verticalAlign: "middle", marginRight: 6 }}
                    />
                    Manual Edit History
                  </h2>
                  <p className="card-desc">
                    Server-persisted moves and swaps (audited)
                  </p>
                </div>
                <span className="badge badge-neutral">
                  {editHistory.filter((e) => e.active).length} active edit(s)
                </span>
              </div>

              {version.history_trimmed && (
                <div
                  className="alert alert-info"
                  role="status"
                  data-testid="history-trimmed-note"
                  style={{ marginBottom: 12 }}
                >
                  <AlertCircle size={15} strokeWidth={1.5} aria-hidden="true" />
                  <div className="alert-body">
                    Showing the most recent {version.history_limit ?? 100} manual edits (
                    {version.trimmed_count ?? 0} older edit
                    {(version.trimmed_count ?? 0) === 1 ? "" : "s"} trimmed from undo history; full
                    trail remains in the audit log).
                  </div>
                </div>
              )}

              {editHistory.length === 0 ? (
                <p style={{ color: "var(--text-muted)", margin: 0, fontSize: "0.875rem" }}>
                  No manual edits yet. Drag a session in the grid or use Move to… to start editing.
                </p>
              ) : (
                <ul className="history-list">
                  {editHistory.map((item) => (
                    <li
                      key={item.seq}
                      className={`history-item ${item.active ? "" : "history-item-undone"}`}
                    >
                      <div className="row" style={{ gap: 8 }}>
                        <span className="mono" style={{ fontWeight: 500 }}>
                          #{item.seq}
                        </span>
                        <span className={`badge ${item.active ? "badge-primary" : "badge-neutral"}`}>
                          {formatOpLabel(item.op)}
                        </span>
                        <span>{item.summary}</span>
                      </div>
                      <div
                        className="row"
                        style={{ gap: 8, fontSize: "0.8125rem", color: "var(--text-muted)" }}
                      >
                        {!item.active && <span className="badge badge-neutral">Undone</span>}
                        <span className="mono">{formatShortTime(item.timestamp)}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      ) : (
        /* Exam Schedule Grid / Table + Officer Exceptions & Room Stability Summaries */
        <>
          {version.exceptions && version.exceptions.total_count > 0 && (
            <section
              className="card"
              aria-labelledby="exam-exceptions-heading"
              data-testid="exam-exceptions-panel"
            >
              <div className="card-header" style={{ marginBottom: 10 }}>
                <div>
                  <h2 id="exam-exceptions-heading" className="card-title">
                    Officer Exceptions ({version.exceptions.total_count}) — Review Before Publishing
                  </h2>
                  <p className="card-desc">
                    Explicit officer-approved early-date, rest-day, and unusual-time exceptions included in this schedule
                  </p>
                </div>
                <span className="badge badge-warning">
                  {version.exceptions.total_count} exception{version.exceptions.total_count === 1 ? "" : "s"}
                </span>
              </div>

              {(version.exceptions.early_date_exceptions?.length ?? 0) > 0 && (
                <div
                  style={{
                    marginBottom:
                      version.exceptions.rest_day_exceptions.length > 0 ||
                      version.exceptions.unusual_time_exceptions.length > 0
                        ? 14
                        : 0,
                  }}
                >
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.9375rem", fontWeight: 600 }}>
                    Early Exam Exceptions ({version.exceptions.early_date_exceptions!.length})
                  </h3>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Course</th>
                          <th>Section(s)</th>
                          <th>Early Date &amp; Time</th>
                          <th>Detail</th>
                        </tr>
                      </thead>
                      <tbody>
                        {version.exceptions.early_date_exceptions!.map((item, idx) => (
                          <tr key={`ee-${idx}`}>
                            <td>
                              <strong className="mono">{item.course_code}</strong> — {item.course_name}
                            </td>
                            <td className="mono">{item.section_codes.join(", ")}</td>
                            <td className="mono">
                              {item.day} · {item.time}{" "}
                              <span className="badge badge-warning">Early exam</span>
                            </td>
                            <td>{item.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {version.exceptions.rest_day_exceptions.length > 0 && (
                <div style={{ marginBottom: version.exceptions.unusual_time_exceptions.length > 0 ? 14 : 0 }}>
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.9375rem", fontWeight: 600 }}>
                    Rest-Day Exceptions ({version.exceptions.rest_day_exceptions.length})
                  </h3>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Section</th>
                          <th>First Exam</th>
                          <th>Next Exam</th>
                          <th>Free Days</th>
                          <th>Officer Reason</th>
                        </tr>
                      </thead>
                      <tbody>
                        {version.exceptions.rest_day_exceptions.map((item, idx) => (
                          <tr key={`re-${idx}`}>
                            <td className="mono">{item.section_code}</td>
                            <td>
                              {item.first_course} <span className="mono">({item.first_day})</span>
                            </td>
                            <td>
                              {item.second_course} <span className="mono">({item.second_day})</span>
                            </td>
                            <td>
                              <span className="badge badge-warning">
                                {item.free_days} (required {item.required_free_days})
                              </span>
                            </td>
                            <td>{item.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {version.exceptions.unusual_time_exceptions.length > 0 && (
                <div>
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.9375rem", fontWeight: 600 }}>
                    Unusual Time / 4:00 Exceptions ({version.exceptions.unusual_time_exceptions.length})
                  </h3>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Course</th>
                          <th>Section(s)</th>
                          <th>Date &amp; Time</th>
                          <th>Detail</th>
                        </tr>
                      </thead>
                      <tbody>
                        {version.exceptions.unusual_time_exceptions.map((item, idx) => (
                          <tr key={`ut-${idx}`}>
                            <td>
                              <strong className="mono">{item.course_code}</strong> — {item.course_name}
                            </td>
                            <td className="mono">{item.section_codes.join(", ")}</td>
                            <td className="mono">
                              {item.day} · {item.time}
                            </td>
                            <td>{item.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </section>
          )}

          {version.room_summary && version.room_summary.sections_total > 0 && (
            <section
              className="card"
              aria-labelledby="exam-rooms-stability-heading"
              data-testid="exam-room-stability-panel"
            >
              <div className="card-header" style={{ marginBottom: version.room_summary.sections_moved > 0 ? 10 : 0 }}>
                <div>
                  <h2 id="exam-rooms-stability-heading" className="card-title">
                    Room Stability Per Section
                  </h2>
                  <p className="card-desc">
                    {version.room_summary.sections_moved === 0
                      ? `All ${version.room_summary.sections_single_room} section(s) keep one single room across all their exams.`
                      : `${version.room_summary.sections_single_room} of ${version.room_summary.sections_total} section(s) keep one room; ${version.room_summary.sections_moved} section(s) move rooms for specific exams below.`}
                  </p>
                </div>
                <span
                  className={`badge ${
                    version.room_summary.sections_moved === 0 ? "badge-success" : "badge-warning"
                  }`}
                >
                  {version.room_summary.sections_moved === 0
                    ? `All ${version.room_summary.sections_single_room} keep 1 room`
                    : `${version.room_summary.sections_moved} section(s) moved`}
                </span>
              </div>

              {version.room_summary.sections_moved > 0 && (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Section</th>
                        <th>Usual Room</th>
                        <th>Moved Exam</th>
                        <th>Date &amp; Time</th>
                        <th>Assigned Room</th>
                        <th>Why It Moved</th>
                      </tr>
                    </thead>
                    <tbody>
                      {version.room_summary.section_rooms
                        .filter((s) => s.moved_exams.length > 0)
                        .flatMap((s) =>
                          s.moved_exams.map((m, idx) => (
                            <tr key={`${s.section_code}-${m.exam_code}-${idx}`}>
                              <td className="mono">{s.section_code}</td>
                              <td className="mono">{m.primary_room}</td>
                              <td>
                                <strong className="mono">{m.course_code}</strong> — {m.course_name}
                              </td>
                              <td className="mono">
                                {m.day} · {m.time}
                              </td>
                              <td className="mono">{m.room_code}</td>
                              <td>{m.reason}</td>
                            </tr>
                          ))
                        )}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          <section
            className="card"
            aria-labelledby="exam-grid-heading"
            data-guide-target="exam-viewer-grid"
          >
          <div className="card-header" style={{ flexWrap: "wrap", gap: 12, marginBottom: 12 }}>
            <h2 id="exam-grid-heading" className="card-title">
              Exam Schedule Grid ({examPlacements.length} exams placed)
            </h2>
            {examPlacements.length > 0 && (
              <div className="tabs" role="tablist" aria-label="Exam schedule view mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={examViewMode === "grid"}
                  className="tab-btn"
                  onClick={() => setExamViewMode("grid")}
                >
                  <LayoutGrid size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Grid View</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={examViewMode === "table"}
                  className="tab-btn"
                  onClick={() => setExamViewMode("table")}
                >
                  <Table2 size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Table View</span>
                </button>
              </div>
            )}
          </div>

          {examPlacements.length > 0 && (
            <div className="exam-viewer-controls">
              <div className="exam-viewer-search">
                <label htmlFor="exam-grid-search" className="sr-only">
                  Filter exams
                </label>
                <Search
                  size={14}
                  strokeWidth={1.5}
                  aria-hidden="true"
                  style={{
                    position: "absolute",
                    left: 10,
                    top: "50%",
                    transform: "translateY(-50%)",
                    color: "var(--text-muted)",
                    pointerEvents: "none",
                  }}
                />
                <input
                  id="exam-grid-search"
                  type="search"
                  className="input"
                  data-testid="exam-grid-search"
                  placeholder="Filter by course, section, room, or common group…"
                  value={examSearch}
                  onChange={(e) => setExamSearch(e.target.value)}
                  style={{ paddingLeft: 32, paddingRight: examSearch ? 34 : 12 }}
                />
                {examSearch && (
                  <button
                    type="button"
                    className="btn-icon"
                    aria-label="Clear exam filter"
                    onClick={() => setExamSearch("")}
                    style={{
                      position: "absolute",
                      right: 4,
                      top: "50%",
                      transform: "translateY(-50%)",
                      width: 28,
                      height: 28,
                    }}
                  >
                    <X size={14} strokeWidth={1.5} aria-hidden="true" />
                  </button>
                )}
              </div>

              {examDeptOptions.length > 0 && (
                <div className="field exam-viewer-select">
                  <label htmlFor="exam-grid-dept" className="sr-only">
                    Filter by department
                  </label>
                  <select
                    id="exam-grid-dept"
                    className="select"
                    aria-label="Filter by department"
                    value={examDeptFilter}
                    onChange={(e) => {
                      setExamDeptFilter(e.target.value);
                      setExamSectionFilter("");
                    }}
                  >
                    <option value="">All departments</option>
                    {examDeptOptions.map((dept) => (
                      <option key={dept} value={dept}>
                        {dept}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {examSectionOptions.length > 0 && (
                <div className="field exam-viewer-select">
                  <label htmlFor="exam-grid-section" className="sr-only">
                    Filter by section
                  </label>
                  <select
                    id="exam-grid-section"
                    className="select"
                    aria-label="Filter by section"
                    value={examSectionFilter}
                    onChange={(e) => setExamSectionFilter(e.target.value)}
                  >
                    <option value="">All sections</option>
                    {examSectionOptions.map((sec) => (
                      <option key={sec} value={sec}>
                        {sec}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {hasActiveExamFilter && (
                <div className="row" style={{ gap: 6, flexShrink: 0 }}>
                  <span
                    className="badge badge-neutral"
                    data-testid="exam-filter-count"
                    style={{ whiteSpace: "nowrap" }}
                  >
                    {filteredExamPlacements.length} of {examPlacements.length}
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    onClick={clearExamFilters}
                  >
                    Reset
                  </button>
                </div>
              )}
            </div>
          )}

          {isPublished && examPlacements.length > 0 && (
            <div className="alert alert-info" role="status" data-testid="exam-published-lock-banner">
              <Lock size={16} strokeWidth={1.5} aria-hidden="true" />
              <div className="alert-body">
                <strong>Published exam schedule is locked.</strong> Click <strong>Unpublish</strong>{" "}
                above before moving or swapping exams.
              </div>
            </div>
          )}

          {examPlacements.length === 0 ? (
            <EmptyState
              title="No exam placements"
              description="This exam version does not contain any placed exams."
            />
          ) : filteredExamPlacements.length === 0 ? (
            <div
              className="inset-band"
              style={{
                padding: "24px 16px",
                textAlign: "center",
                color: "var(--text-secondary)",
              }}
            >
              <p style={{ margin: "0 0 12px" }}>
                {examSearch.trim()
                  ? <>No exams match &ldquo;{examSearch}&rdquo;.</>
                  : "No exams match the selected filters."}
              </p>
              <button
                type="button"
                className="btn btn-sm"
                onClick={clearExamFilters}
              >
                Clear filter
              </button>
            </div>
          ) : examViewMode === "grid" ? (
            <div className="bdu-grid-wrap exam-grid-wrap">
              <table className="bdu-grid exam-grid" aria-label="Exam Schedule Grid">
                <thead>
                  <tr>
                    <th className="bdu-time-col exam-slot-col">Slot</th>
                    {examDays.map((day) => {
                      const isEarlyDay =
                        Array.isArray(version.normal_exam_days) &&
                        version.normal_exam_days.length > 0 &&
                        !version.normal_exam_days.includes(day);
                      return (
                        <th key={day} className="exam-day-col">
                          <div>{day}</div>
                          {isEarlyDay && (
                            <span className="badge badge-warning" style={{ marginTop: 2 }}>
                              Early exam
                            </span>
                          )}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody>
                  {examSlots.map((slot) => {
                    const slotStack = formatSlotStack(slot);
                    return (
                      <tr key={slot.code}>
                        <td className="bdu-time-col exam-slot-col" title={slot.label || slot.code}>
                          <div className="exam-slot-title">{slotStack.title}</div>
                          {slotStack.sub && (
                            <div className="exam-slot-sub">{slotStack.sub}</div>
                          )}
                        </td>
                        {examDays.map((day) => {
                          const cellExams = filteredExamPlacements.filter(
                            (p) => p.day === day && p.slot_code === slot.code
                          );
                          return (
                            <td
                              key={`${day}:${slot.code}`}
                              className={`exam-day-col ${
                                cellExams.length > 0
                                  ? "bdu-cell-session bdu-cell-lec"
                                  : "bdu-cell-empty"
                              }`}
                            >
                              {cellExams.map((ex) => (
                                <div key={ex.exam_code} className="cell-entry">
                                  <span className="cell-course">
                                    {ex.course_code && ex.course_name
                                      ? `${ex.course_code} — ${ex.course_name}`
                                      : ex.course_name || ex.exam_code}
                                  </span>
                                  {ex.section_codes && ex.section_codes.length > 0 && (
                                    <span className="cell-meta">
                                      {ex.section_codes.join(", ")}
                                    </span>
                                  )}
                                  {ex.common_group && (
                                    <div className="cell-tags">
                                      <span
                                        className="cell-tag cell-tag-ellipsis"
                                        title={ex.common_group}
                                      >
                                        {ex.common_group}
                                      </span>
                                    </div>
                                  )}
                                  <span className="cell-room">{ex.room_code}</span>
                                  {ex.invigilators && ex.invigilators.length > 0 && (
                                    <span className="cell-teacher">
                                      {ex.invigilators.join(", ")}
                                    </span>
                                  )}
                                  {!isPublished && (
                                    <div style={{ marginTop: 4 }}>
                                      <button
                                        type="button"
                                        className="btn btn-sm exam-grid-move-btn"
                                        aria-label={`Move / Swap ${ex.course_code || ex.exam_code}`}
                                        onClick={() => setMovingExam(ex)}
                                      >
                                        <ArrowLeftRight size={11} strokeWidth={1.5} aria-hidden="true" />
                                        <span>Move / Swap</span>
                                      </button>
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
          ) : (
            <div className="table-wrap">
              <table className="data-table exam-schedule-table" aria-label="Exam Schedule Table" data-testid="exam-schedule-table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th className="exam-time-col">Shift</th>
                    <th>Section</th>
                    <th>Course</th>
                    <th>Common Group</th>
                    <th>Room</th>
                    <th>Invigilator</th>
                    {!isPublished && <th style={{ width: 136 }}>Action</th>}
                  </tr>
                </thead>
                <tbody>
                  {filteredExamPlacements
                    .slice()
                    .sort((a, b) => {
                      const dCmp = examDays.indexOf(a.day) - examDays.indexOf(b.day);
                      if (dCmp !== 0) return dCmp;
                      const sIdxA = examSlots.findIndex((s) => s.code === a.slot_code);
                      const sIdxB = examSlots.findIndex((s) => s.code === b.slot_code);
                      if (sIdxA !== sIdxB) return sIdxA - sIdxB;
                      return (a.course_code || a.exam_code).localeCompare(
                        b.course_code || b.exam_code
                      );
                    })
                    .map((ex) => {
                      const slotObj = examSlots.find((s) => s.code === ex.slot_code);
                      const shiftLabel = slotObj?.label || ex.slot_label || ex.slot_code;
                      return (
                        <tr key={ex.exam_code}>
                          <td className="mono" style={{ whiteSpace: "nowrap" }}>
                            <div>{ex.day}</div>
                            {ex.is_early_exception && (
                              <span className="badge badge-warning" style={{ marginTop: 2 }}>
                                Early exam
                              </span>
                            )}
                          </td>
                          <td className="exam-time-col">{shiftLabel}</td>
                          <td className="mono">
                            {ex.section_codes && ex.section_codes.length > 0
                              ? ex.section_codes.join(", ")
                              : "—"}
                          </td>
                          <td>
                            <span style={{ fontWeight: 500 }}>
                              {ex.course_code && ex.course_name
                                ? `${ex.course_code} — ${ex.course_name}`
                                : ex.course_name || ex.exam_code}
                            </span>
                          </td>
                          <td>
                            {ex.common_group ? (
                              <span
                                className="badge badge-primary common-group-badge"
                                title={ex.common_group}
                              >
                                {ex.common_group}
                              </span>
                            ) : (
                              <span style={{ color: "var(--text-muted)" }}>—</span>
                            )}
                          </td>
                          <td className="mono" style={{ whiteSpace: "nowrap" }}>
                            {ex.room_code}
                          </td>
                          <td>
                            {ex.invigilators && ex.invigilators.length > 0
                              ? ex.invigilators.join(", ")
                              : "—"}
                          </td>
                          {!isPublished && (
                            <td>
                              <button
                                type="button"
                                className="btn btn-sm"
                                aria-label={`Move / Swap ${ex.course_code || ex.exam_code}`}
                                onClick={() => setMovingExam(ex)}
                              >
                                <ArrowLeftRight size={13} strokeWidth={1.5} aria-hidden="true" />
                                <span>Move / Swap</span>
                              </button>
                            </td>
                          )}
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          )}
        </section>
        </>
      )}

      {/* Accessible Keyboard "Move to..." Picker Modal */}
      {pickerEntry && (
        <MoveDestinationModal
          entry={pickerEntry}
          feasibility={pickerFeas}
          loading={pickerLoading}
          error={pickerError}
          busy={applyMoveMutation.isPending || applySwapMutation.isPending}
          roomDisplayMap={roomDisplayMap}
          onClose={() => setPickerEntry(null)}
          onConfirmMove={(slot, roomCode) => {
            if (!pickerFeas) return;
            handleDropMove(pickerEntry, slot, roomCode, pickerFeas);
          }}
          onConfirmSwap={(candidate) => {
            if (!pickerFeas) return;
            handleDropSwap(pickerEntry, candidate, pickerFeas);
          }}
        />
      )}
      {/* Class PDF Export Scope Picker Modal */}
      {exportModalOpen && !isExam && (
        <ExportPdfModal
          versionNumber={version.version_number}
          isPublished={version.status === "published"}
          busy={exportBusy}
          onClose={() => setExportModalOpen(false)}
          onConfirm={(scope) => void handleExport("pdf", scope)}
        />
      )}
      {/* Exam Export Layout Picker Modal */}
      {examExportFormat && isExam && (
        <ExportExamModal
          format={examExportFormat}
          versionNumber={version.version_number}
          isPublished={version.status === "published"}
          busy={exportBusy}
          onClose={() => setExamExportFormat(null)}
          onConfirmPdf={(layout) => void handleExport("pdf", "full", layout, "bdu")}
          onConfirmExcel={(layout) => void handleExport("excel", "full", "bdu", layout)}
        />
      )}
      {/* Exam Manual Move / Swap Modal */}
      {movingExam && isExam && !isPublished && (
        <ExamMoveModal
          versionId={version.id}
          termId={version.term_id}
          exam={movingExam}
          allPlacements={examPlacements}
          examDays={examDays}
          examSlots={examSlots}
          onClose={() => setMovingExam(null)}
          onSuccess={(message) => {
            setMovingExam(null);
            setActionBanner({
              kind: "success",
              text: message || "Exam placement updated (0 violations).",
            });
            refreshAllVersionData();
          }}
        />
      )}
    </div>
  );
}
