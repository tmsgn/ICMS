import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import {
  type GuideFlow,
  highlightGuideTarget,
  isGuideHidden,
  setGuideHidden,
} from "../utils/walkthrough";

interface GuideContextValue {
  inProvider: boolean;
  activeFlow: GuideFlow;
  setActiveFlow: (flow: GuideFlow) => void;
  isHidden: (flow: GuideFlow) => boolean;
  hideGuide: (flow: GuideFlow) => void;
  openGuide: (flow: GuideFlow) => void;
  toggleGuide: (flow: GuideFlow) => void;
  pendingHighlight: string | null;
  requestHighlight: (targetId: string, announcement?: string) => void;
  clearPendingHighlight: () => void;
  announcement: string;
  progressTick: number;
  tourOpen: boolean;
  openTour: () => void;
  closeTour: () => void;
}

const noop = () => {};

const FALLBACK_VALUE: GuideContextValue = {
  inProvider: false,
  activeFlow: "class",
  setActiveFlow: noop,
  isHidden: (flow) => isGuideHidden(flow),
  hideGuide: (flow) => setGuideHidden(flow, true),
  openGuide: (flow) => setGuideHidden(flow, false),
  toggleGuide: (flow) => setGuideHidden(flow, !isGuideHidden(flow)),
  pendingHighlight: null,
  requestHighlight: (targetId) => {
    highlightGuideTarget(targetId);
  },
  clearPendingHighlight: noop,
  announcement: "",
  progressTick: 0,
  tourOpen: false,
  openTour: noop,
  closeTour: noop,
};

const GuideContext = createContext<GuideContextValue>(FALLBACK_VALUE);

export function GuideProvider({ children }: { children: React.ReactNode }) {
  const [activeFlow, setActiveFlow] = useState<GuideFlow>("class");
  const [hiddenMap, setHiddenMap] = useState<Record<GuideFlow, boolean>>(() => ({
    class: isGuideHidden("class"),
    exam: isGuideHidden("exam"),
  }));
  const [pendingHighlight, setPendingHighlight] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [progressTick, setProgressTick] = useState(0);
  const [tourOpen, setTourOpen] = useState(false);

  useEffect(() => {
    const onProgress = () => setProgressTick((n) => n + 1);
    window.addEventListener("icms:guide-progress", onProgress);
    return () => window.removeEventListener("icms:guide-progress", onProgress);
  }, []);

  const isHidden = useCallback((flow: GuideFlow) => hiddenMap[flow], [hiddenMap]);

  const hideGuide = useCallback((flow: GuideFlow) => {
    setGuideHidden(flow, true);
    setHiddenMap((prev) => ({ ...prev, [flow]: true }));
    setAnnouncement("Getting started guide hidden. You can reopen it from the Help button.");
  }, []);

  const openGuide = useCallback((flow: GuideFlow) => {
    setGuideHidden(flow, false);
    setHiddenMap((prev) => ({ ...prev, [flow]: false }));
    setAnnouncement("Getting started guide opened.");
  }, []);

  const toggleGuide = useCallback((flow: GuideFlow) => {
    setHiddenMap((prev) => {
      const nextHidden = !prev[flow];
      setGuideHidden(flow, nextHidden);
      setAnnouncement(
        nextHidden
          ? "Getting started guide hidden. Reopen it anytime from Help."
          : "Getting started guide opened."
      );
      return { ...prev, [flow]: nextHidden };
    });
  }, []);

  const requestHighlight = useCallback((targetId: string, msg?: string) => {
    setPendingHighlight(targetId);
    if (msg) setAnnouncement(msg);
  }, []);

  const clearPendingHighlight = useCallback(() => {
    setPendingHighlight(null);
  }, []);

  const openTour = useCallback(() => {
    setTourOpen(true);
    setAnnouncement("Quick tour started. Press Escape or Skip anytime to close.");
  }, []);

  const closeTour = useCallback(() => {
    setTourOpen(false);
    setAnnouncement("Quick tour closed.");
  }, []);

  const value = useMemo<GuideContextValue>(
    () => ({
      inProvider: true,
      activeFlow,
      setActiveFlow,
      isHidden,
      hideGuide,
      openGuide,
      toggleGuide,
      pendingHighlight,
      requestHighlight,
      clearPendingHighlight,
      announcement,
      progressTick,
      tourOpen,
      openTour,
      closeTour,
    }),
    [
      activeFlow,
      isHidden,
      hideGuide,
      openGuide,
      toggleGuide,
      pendingHighlight,
      requestHighlight,
      clearPendingHighlight,
      announcement,
      progressTick,
      tourOpen,
      openTour,
      closeTour,
    ]
  );

  return (
    <GuideContext.Provider value={value}>
      {children}
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>
    </GuideContext.Provider>
  );
}

export function useGuide(): GuideContextValue {
  return useContext(GuideContext);
}
