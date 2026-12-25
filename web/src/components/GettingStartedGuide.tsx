import React, { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Compass,
  X,
} from "lucide-react";
import { api, type JobStatusResponse } from "../api/client";
import { useGuide } from "../context/GuideContext";
import { getSavedTermId } from "../utils/termStorage";
import {
  computeClassGuideState,
  computeExamGuideState,
  getExportedPdfVersionIds,
  getReviewedVersionIds,
  highlightGuideTarget,
  type GuideAction,
  type GuideFlow,
  type GuideStepStatus,
} from "../utils/walkthrough";

export interface GettingStartedGuideProps {
  flow: GuideFlow;
  termId?: number | null;
  currentVersionId?: number | null;
  currentVersionViolationsCount?: number | null;
  importPreviewErrorCount?: number;
  importUnresolvedLecturerCount?: number;
  importPreviewReady?: boolean;
  examPreviewErrorCount?: number;
  activeJob?: JobStatusResponse | null;
  publishError?: string | null;
  isUnscoped403?: boolean;
  onSwitchExamTab?: (
    tab: "schedule" | "exams" | "calendar" | "import",
    subTab?: "workbook" | "offerings" | "validate"
  ) => void;
}

function stepStatusLabel(status: GuideStepStatus): string {
  if (status === "done") return "completed";
  if (status === "stuck") return "needs attention";
  if (status === "current") return "next step";
  return "upcoming";
}

export function GettingStartedGuide({
  flow,
  termId,
  currentVersionId = null,
  currentVersionViolationsCount = null,
  importPreviewErrorCount = 0,
  importUnresolvedLecturerCount = 0,
  importPreviewReady = false,
  examPreviewErrorCount = 0,
  activeJob = null,
  publishError = null,
  isUnscoped403 = false,
  onSwitchExamTab,
}: GettingStartedGuideProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const guide = useGuide();

  // Local fallback toggle for standalone renders without GuideProvider (e.g. unit tests)
  const [localHidden, setLocalHidden] = useState<boolean>(() => guide.isHidden(flow));
  const hidden = guide.inProvider ? guide.isHidden(flow) : localHidden;
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null);

  useEffect(() => {
    guide.setActiveFlow(flow);
  }, [guide, flow]);

  // Reset manual expand override when switching pages/flows so each page opens at its right density
  useEffect(() => {
    setUserExpanded(null);
  }, [flow, location.pathname]);

  // Apply any queued highlight when arriving on the target page/tab
  useEffect(() => {
    const target = guide.pendingHighlight;
    if (!target) return;
    let cancelled = false;
    let attempts = 0;

    const tryHighlight = () => {
      if (cancelled) return;
      if (highlightGuideTarget(target)) {
        guide.clearPendingHighlight();
        return;
      }
      attempts += 1;
      if (attempts < 12) {
        window.setTimeout(tryHighlight, 120);
      } else {
        guide.clearPendingHighlight();
      }
    };

    const timer = window.setTimeout(tryHighlight, 60);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [guide, location.pathname, location.search]);

  const termsQuery = useQuery({
    queryKey: ["timetable", "terms"],
    queryFn: async () => {
      try {
        const res = await api.listTerms();
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
    retry: false,
  });

  const terms = Array.isArray(termsQuery.data) ? termsQuery.data : [];
  const activeTermId = useMemo(() => {
    if (termId && terms.some((t) => t.id === termId)) return termId;
    if (termId) return termId;
    const saved = getSavedTermId();
    if (saved && terms.some((t) => t.id === saved)) return saved;
    return terms[0]?.id ?? null;
  }, [termId, terms]);

  const importBatchesQuery = useQuery({
    queryKey: ["timetable", "terms", activeTermId, "import-batches"],
    queryFn: async () => {
      try {
        const res = await api.listTermImportBatches(activeTermId!);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
    enabled: Boolean(activeTermId),
    retry: false,
  });

  const versionsQuery = useQuery({
    queryKey: ["timetable", "versions", activeTermId, flow],
    queryFn: async () => {
      try {
        const res = await api.listVersions(activeTermId!, flow);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
    enabled: Boolean(activeTermId),
    retry: false,
  });

  const examSetupQuery = useQuery({
    queryKey: ["timetable", "exams", "setup", activeTermId],
    queryFn: async () => {
      try {
        const res = await api.getExamSetup(activeTermId!);
        return res && Array.isArray(res.exams) ? res : null;
      } catch {
        return null;
      }
    },
    enabled: flow === "exam" && Boolean(activeTermId),
    retry: false,
  });

  const reviewedVersionIds = useMemo(
    () => (activeTermId ? getReviewedVersionIds(activeTermId, flow) : []),
    [activeTermId, flow, guide.progressTick]
  );

  const exportedPdfVersionIds = useMemo(
    () => (activeTermId ? getExportedPdfVersionIds(activeTermId, flow) : []),
    [activeTermId, flow, guide.progressTick]
  );

  const importBatches = Array.isArray(importBatchesQuery.data) ? importBatchesQuery.data : [];
  const versions = Array.isArray(versionsQuery.data) ? versionsQuery.data : [];
  const examSetup =
    examSetupQuery.data && Array.isArray(examSetupQuery.data.exams)
      ? examSetupQuery.data
      : null;

  const state = useMemo(() => {
    if (flow === "exam") {
      return computeExamGuideState({
        terms,
        activeTermId,
        classImportBatches: importBatches,
        examSetup,
        versions,
        reviewedVersionIds,
        exportedPdfVersionIds,
        currentPath: location.pathname,
        currentVersionId,
        currentVersionViolationsCount,
        examPreviewErrorCount,
        activeJob,
        publishError,
        isUnscoped403,
      });
    }
    return computeClassGuideState({
      terms,
      activeTermId,
      importBatches,
      versions,
      reviewedVersionIds,
      exportedPdfVersionIds,
      currentPath: location.pathname,
      currentVersionId,
      currentVersionViolationsCount,
      importPreviewErrorCount,
      importUnresolvedLecturerCount,
      importPreviewReady,
      activeJob,
      publishError,
      isUnscoped403,
    });
  }, [
    flow,
    terms,
    activeTermId,
    importBatches,
    examSetup,
    versions,
    reviewedVersionIds,
    exportedPdfVersionIds,
    location.pathname,
    currentVersionId,
    currentVersionViolationsCount,
    importPreviewErrorCount,
    importUnresolvedLecturerCount,
    importPreviewReady,
    examPreviewErrorCount,
    activeJob,
    publishError,
    isUnscoped403,
  ]);

  // Auto-expand whenever a blocking/stuck recovery condition appears
  useEffect(() => {
    if (state.isStuck) {
      setUserExpanded(true);
    }
  }, [state.isStuck]);

  if (hidden) {
    return null;
  }

  const defaultExpanded = state.completedCount <= 1 || state.isStuck;
  const expanded = userExpanded ?? defaultExpanded;

  const handleAction = (action: GuideAction) => {
    const [destPath] = action.to.split("?");
    const samePage = location.pathname === destPath;

    if (samePage && action.tab && onSwitchExamTab) {
      onSwitchExamTab(action.tab, action.subTab);
      if (action.targetId) {
        guide.requestHighlight(action.targetId, `Highlighted ${state.headline}.`);
      }
      return;
    }

    if (samePage && action.targetId) {
      const ok = highlightGuideTarget(action.targetId);
      if (!ok) {
        guide.requestHighlight(action.targetId, `Highlighted ${state.headline}.`);
      }
      return;
    }

    if (action.targetId) {
      guide.requestHighlight(action.targetId, `Navigated to ${state.headline}.`);
    }
    navigate(action.to);
  };

  const handleHide = () => {
    if (!guide.inProvider) setLocalHidden(true);
    guide.hideGuide(flow);
  };

  const headingId = `guide-heading-${flow}`;
  const drawerId = `guide-drawer-${flow}`;
  const bodyClass = state.allDone
    ? "guide-next guide-next-done"
    : state.isStuck
      ? "guide-next guide-next-stuck"
      : "guide-next";

  return (
    <section
      className="guide-strip no-print"
      aria-labelledby={headingId}
      data-testid={`getting-started-${flow}`}
      data-expanded={expanded ? "true" : "false"}
      style={
        state.isStuck
          ? { borderColor: "var(--danger-border)" }
          : state.allDone
            ? { borderColor: "var(--success-border)" }
            : undefined
      }
    >
      <div className="guide-strip-bar">
        <div className="guide-strip-summary">
          <Compass size={16} strokeWidth={1.75} className="guide-icon" aria-hidden="true" />
          <h2 id={headingId} className="guide-title">
            {state.title}
          </h2>
          <span
            className={`badge ${
              state.allDone
                ? "badge-success"
                : state.isStuck
                  ? "badge-warning"
                  : "badge-neutral"
            }`}
            style={{ fontVariantNumeric: "tabular-nums" }}
            data-testid="guide-progress-badge"
          >
            {state.allDone
              ? `All ${state.totalCount} done`
              : `${state.completedCount} of ${state.totalCount} done`}
          </span>
          {!expanded && (
            <span className="guide-strip-next-inline" title={state.headline}>
              {state.headline}
            </span>
          )}
        </div>

        <div className="guide-strip-actions">
          {state.action && (
            <button
              type="button"
              className="btn btn-sm btn-primary guide-action-btn"
              onClick={() => handleAction(state.action!)}
              data-testid="guide-action-btn"
            >
              <span>{state.action.label}</span>
              <ArrowRight size={14} strokeWidth={1.75} aria-hidden="true" />
            </button>
          )}

          <button
            type="button"
            className="btn btn-sm btn-ghost"
            aria-expanded={expanded}
            aria-controls={drawerId}
            onClick={() => setUserExpanded((prev) => !(prev ?? defaultExpanded))}
            data-testid="guide-toggle-btn"
          >
            <span>{expanded ? "Details" : "Steps"}</span>
            {expanded ? (
              <ChevronUp size={14} strokeWidth={1.75} aria-hidden="true" />
            ) : (
              <ChevronDown size={14} strokeWidth={1.75} aria-hidden="true" />
            )}
          </button>

          <button
            type="button"
            className="btn btn-sm btn-ghost guide-hide-btn"
            onClick={handleHide}
            aria-label={`Hide ${state.title}`}
            data-testid="guide-hide-btn"
          >
            <X size={14} strokeWidth={1.75} aria-hidden="true" />
            <span>Hide</span>
          </button>
        </div>
      </div>

      {expanded && (
        <div id={drawerId} className="guide-strip-drawer">
          <ol className="guide-steps" aria-label={`${state.title} checklist`}>
            {state.steps.map((step, idx) => (
              <li
                key={step.id}
                className={`guide-step guide-step-${step.status}`}
                aria-current={
                  step.status === "current" || step.status === "stuck" ? "step" : undefined
                }
                data-testid={`guide-step-${step.id}`}
                data-status={step.status}
              >
                <span className="guide-step-marker" aria-hidden="true">
                  {step.status === "done" ? (
                    <CheckCircle2 size={14} strokeWidth={2} />
                  ) : step.status === "stuck" ? (
                    <AlertTriangle size={14} strokeWidth={2} />
                  ) : (
                    <span>{idx + 1}</span>
                  )}
                </span>
                <span className="guide-step-label">{step.label}</span>
                <span className="sr-only"> ({stepStatusLabel(step.status)})</span>
              </li>
            ))}
          </ol>

          <div
            className={bodyClass}
            role={state.isStuck ? "alert" : undefined}
            data-testid="guide-next-box"
          >
            <div className="guide-next-copy">
              <div className="guide-next-headline">
                {state.isStuck && (
                  <AlertTriangle
                    size={15}
                    strokeWidth={1.75}
                    aria-hidden="true"
                    style={{ flexShrink: 0 }}
                  />
                )}
                {state.allDone && (
                  <CheckCircle2
                    size={15}
                    strokeWidth={1.75}
                    aria-hidden="true"
                    style={{ flexShrink: 0 }}
                  />
                )}
                <span>{state.headline}</span>
              </div>
              <p className="guide-next-instruction">{state.instruction}</p>
              {state.recoveryNote && (
                <p className="guide-next-recovery">{state.recoveryNote}</p>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
