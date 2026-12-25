import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Check, X } from "lucide-react";

interface TourStepDef {
  id: string;
  selectors: string[];
  title: string;
  body: string;
  mobileBody?: string;
}

const TOUR_STEPS: ReadonlyArray<TourStepDef> = [
  {
    id: "checklist",
    selectors: [
      '[data-testid="getting-started-class"]',
      '[data-testid="getting-started-exam"]',
    ],
    title: "Your step-by-step checklist",
    body: "Follow these 6 steps from creating a term to exporting the PDF. Each step ticks off automatically from real saved data.",
  },
  {
    id: "start-work",
    selectors: [
      '[data-guide-target="create-term"]',
      '[data-guide-target="import-workbook"]',
    ],
    title: "Create a term & upload Excel",
    body: "Start by creating an academic term, then upload your BDU Excel workbook to check for errors before saving.",
  },
  {
    id: "navigation",
    selectors: [
      '[data-tour-target="nav-timetable"]',
      '[data-testid="mobile-menu-btn"]',
    ],
    title: "Move between tools",
    body: "Switch between Terms & Imports, Generate & Versions, Exam Schedule, and Solver Settings here anytime.",
    mobileBody:
      "Tap Menu anytime to switch between Terms & Imports, Generate & Versions, Exam Schedule, and Solver Settings.",
  },
  {
    id: "template",
    selectors: ['[data-tour-target="download-template"]'],
    title: "Blank Excel template",
    body: "Need the exact sheets and column headers? Download a ready-made blank template workbook here.",
  },
  {
    id: "help",
    selectors: ['[data-testid="topbar-help-btn"]'],
    title: "Reopen Help anytime",
    body: "Use Help to hide or show the Getting started checklist, or to replay this quick tour whenever you like.",
  },
];

interface ResolvedStep {
  def: TourStepDef;
  el: HTMLElement;
  isMobileMenu: boolean;
}

interface Rect {
  top: number;
  left: number;
  width: number;
  height: number;
}

function isVisibleElement(el: HTMLElement): boolean {
  const style = window.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
    return false;
  }
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}

function resolveAvailableSteps(): ResolvedStep[] {
  const out: ResolvedStep[] = [];
  for (const def of TOUR_STEPS) {
    for (const sel of def.selectors) {
      const el = document.querySelector<HTMLElement>(sel);
      if (el && isVisibleElement(el)) {
        out.push({
          def,
          el,
          isMobileMenu: sel === '[data-testid="mobile-menu-btn"]',
        });
        break;
      }
    }
  }
  // In headless/jsdom tests where getBoundingClientRect returns 0x0, still resolve existing elements
  if (out.length === 0) {
    for (const def of TOUR_STEPS) {
      for (const sel of def.selectors) {
        const el = document.querySelector<HTMLElement>(sel);
        if (el) {
          out.push({
            def,
            el,
            isMobileMenu: sel === '[data-testid="mobile-menu-btn"]',
          });
          break;
        }
      }
    }
  }
  return out;
}

function clamp(val: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.max(min, Math.min(val, max));
}

export interface SpotlightTourProps {
  open: boolean;
  onClose: () => void;
}

export function SpotlightTour({ open, onClose }: SpotlightTourProps) {
  const [steps, setSteps] = useState<ResolvedStep[]>([]);
  const [stepIdx, setStepIdx] = useState(0);
  const [targetRect, setTargetRect] = useState<Rect | null>(null);
  const [bubbleStyle, setBubbleStyle] = useState<React.CSSProperties>({});
  const bubbleRef = useRef<HTMLDivElement | null>(null);
  const nextBtnRef = useRef<HTMLButtonElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  const handleClose = useCallback(() => {
    onClose();
    window.setTimeout(() => {
      prevFocusRef.current?.focus?.();
    }, 0);
  }, [onClose]);

  // Resolve visible steps immediately when the tour opens (no artificial wait for API data)
  useEffect(() => {
    if (!open) return;
    prevFocusRef.current = document.activeElement as HTMLElement | null;
    setStepIdx(0);

    const immediate = resolveAvailableSteps();
    if (immediate.length > 0) {
      setSteps(immediate);
      return;
    }

    let cancelled = false;
    let attempts = 0;
    let retryTimer: number | null = null;

    const scan = () => {
      if (cancelled) return;
      const found = resolveAvailableSteps();
      if (found.length > 0 || attempts >= 10) {
        setSteps(found);
        return;
      }
      attempts += 1;
      retryTimer = window.setTimeout(scan, 50);
    };

    retryTimer = window.setTimeout(scan, 20);
    return () => {
      cancelled = true;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
    };
  }, [open]);

  // Close on Escape
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        handleClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, handleClose]);

  // Focus Next/Done button when tour opens or step changes
  useEffect(() => {
    if (!open || steps.length === 0) return;
    const t = window.setTimeout(() => {
      nextBtnRef.current?.focus();
    }, 30);
    return () => window.clearTimeout(t);
  }, [open, steps.length, stepIdx]);

  // Re-resolve live DOM element for the active step if the page layout updates while touring
  const currentStep = (() => {
    const base = steps[stepIdx] ?? null;
    if (!base) return null;
    if (document.body.contains(base.el) && isVisibleElement(base.el)) {
      return base;
    }
    for (const sel of base.def.selectors) {
      const fresh = document.querySelector<HTMLElement>(sel);
      if (fresh && isVisibleElement(fresh)) {
        return {
          def: base.def,
          el: fresh,
          isMobileMenu: sel === '[data-testid="mobile-menu-btn"]',
        };
      }
    }
    return base;
  })();

  const measureAndPosition = useCallback(() => {
    if (!open || !currentStep) return;
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const pad = 6;
    const margin = 12;

    const raw = currentStep.el.getBoundingClientRect();
    const hasBox = raw.width > 0 && raw.height > 0;

    if (hasBox) {
      // Clamp spotlight visually to viewport bounds if target is taller than half the screen
      const top = clamp(raw.top - pad, 4, vh - 40);
      const left = clamp(raw.left - pad, 4, vw - 40);
      const right = clamp(raw.right + pad, left + 32, vw - 4);
      const bottom = clamp(raw.bottom + pad, top + 32, vh - 4);
      const rect: Rect = {
        top,
        left,
        width: right - left,
        height: bottom - top,
      };
      setTargetRect(rect);

      const bubbleW = Math.min(360, vw - margin * 2);
      const bubbleH = bubbleRef.current?.offsetHeight || 224;

      const spaceBelow = vh - (rect.top + rect.height) - margin;
      const spaceAbove = rect.top - margin;

      let bTop: number;
      if (spaceBelow >= bubbleH + 12) {
        bTop = rect.top + rect.height + 12;
      } else if (spaceAbove >= bubbleH + 12) {
        bTop = rect.top - bubbleH - 12;
      } else {
        // Fallback: anchor cleanly inside viewport bounds so it never clips off-screen
        bTop = clamp(vh - bubbleH - margin, margin, Math.max(margin, vh - bubbleH - margin));
      }

      const bLeft =
        vw <= 640
          ? margin
          : clamp(rect.left + rect.width / 2 - bubbleW / 2, margin, vw - bubbleW - margin);

      setBubbleStyle({
        top: Math.round(bTop),
        left: Math.round(bLeft),
        width: Math.round(bubbleW),
      });
    } else {
      setTargetRect(null);
      const bubbleW = Math.min(360, vw - margin * 2);
      setBubbleStyle({
        top: Math.round(Math.max(margin, vh / 2 - 112)),
        left: Math.round((vw - bubbleW) / 2),
        width: Math.round(bubbleW),
      });
    }
  }, [open, currentStep]);

  // Scroll target into view and position spotlight + bubble
  useLayoutEffect(() => {
    if (!open || !currentStep) return;
    const el = currentStep.el;
    if (typeof el.scrollIntoView === "function") {
      const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
    }

    measureAndPosition();
    const t1 = window.setTimeout(measureAndPosition, 160);
    const t2 = window.setTimeout(measureAndPosition, 380);

    const onViewportChange = () => {
      window.requestAnimationFrame(measureAndPosition);
    };
    window.addEventListener("resize", onViewportChange);
    window.addEventListener("scroll", onViewportChange, true);

    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      window.removeEventListener("resize", onViewportChange);
      window.removeEventListener("scroll", onViewportChange, true);
    };
  }, [open, currentStep, measureAndPosition]);

  if (!open || !currentStep) {
    return null;
  }

  const total = steps.length;
  const isFirst = stepIdx === 0;
  const isLast = stepIdx === total - 1;
  const bodyText =
    currentStep.isMobileMenu && currentStep.def.mobileBody
      ? currentStep.def.mobileBody
      : currentStep.def.body;

  return (
    <div className="tour-root no-print" data-testid="spotlight-tour">
      {/* Click-outside scrim (dims page when no spotlight box, or catches background clicks) */}
      <div
        className={`tour-backdrop${targetRect ? " tour-backdrop-transparent" : ""}`}
        aria-hidden="true"
        onClick={handleClose}
      />

      {/* Cutout spotlight ring that dims everything outside the highlighted element */}
      {targetRect && (
        <div
          className="tour-spotlight"
          data-testid="tour-spotlight-ring"
          aria-hidden="true"
          style={{
            top: targetRect.top,
            left: targetRect.left,
            width: targetRect.width,
            height: targetRect.height,
          }}
        />
      )}

      {/* Accessible popover bubble */}
      <div
        ref={bubbleRef}
        className="tour-bubble"
        role="dialog"
        aria-modal="true"
        aria-labelledby="tour-step-title"
        aria-describedby="tour-step-desc"
        data-testid="tour-bubble"
        style={{
          ...bubbleStyle,
          padding: "18px 20px",
        }}
      >
        <div className="tour-bubble-top">
          <span
            className="tour-step-pill"
            data-testid="tour-step-counter"
            style={{ fontVariantNumeric: "tabular-nums" }}
          >
            Step {stepIdx + 1} of {total}
          </span>
          <button
            type="button"
            className="btn btn-sm btn-ghost tour-skip-btn"
            onClick={handleClose}
            aria-label="Skip quick tour"
            data-testid="tour-skip-btn"
          >
            <span>Skip</span>
            <X size={14} strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>

        <h2
          id="tour-step-title"
          className="tour-title"
          style={{
            fontFamily: "var(--font-display)",
            fontSize: "1.125rem",
            fontWeight: 600,
            letterSpacing: "-0.015em",
            lineHeight: 1.3,
            margin: "0 0 8px",
            color: "var(--text)",
          }}
        >
          {currentStep.def.title}
        </h2>
        <p
          id="tour-step-desc"
          className="tour-body"
          style={{
            fontSize: "1rem",
            lineHeight: 1.55,
            margin: "0 0 18px",
            color: "var(--text-secondary)",
          }}
        >
          {bodyText}
        </p>

        <div className="tour-footer">
          <div className="tour-dots" aria-hidden="true">
            {steps.map((s, idx) => (
              <span
                key={s.def.id}
                className={`tour-dot${idx === stepIdx ? " tour-dot-active" : ""}`}
              />
            ))}
          </div>

          <div className="tour-actions">
            <button
              type="button"
              className="btn btn-sm"
              disabled={isFirst}
              onClick={() => setStepIdx((n) => Math.max(0, n - 1))}
              data-testid="tour-back-btn"
            >
              <ArrowLeft size={14} strokeWidth={1.75} aria-hidden="true" />
              <span>Back</span>
            </button>

            <button
              ref={nextBtnRef}
              type="button"
              className="btn btn-sm btn-primary"
              onClick={() => {
                if (isLast) {
                  handleClose();
                } else {
                  setStepIdx((n) => Math.min(total - 1, n + 1));
                }
              }}
              data-testid="tour-next-btn"
            >
              <span>{isLast ? "Done" : "Next"}</span>
              {isLast ? (
                <Check size={14} strokeWidth={2} aria-hidden="true" />
              ) : (
                <ArrowRight size={14} strokeWidth={1.75} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
