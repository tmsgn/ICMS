import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  RotateCcw,
  Save,
  Settings2,
} from "lucide-react";
import { api, ApiError, TermSettings } from "../api/client";
import { EmptyState, useDocumentTitle } from "../components/ui";
import { getSavedTermId, setSavedTermId } from "../utils/termStorage";

interface NumericSettingSpec {
  key:
    | "solver_time_limit_seconds"
    | "w_home_room"
    | "w_extra_room"
    | "w_room_switch"
    | "w_gap"
    | "w_afternoon"
    | "w_start"
    | "w_day_length"
    | "exam_duration_minutes"
    | "w_exam_room_stability"
    | "min_rest_days";
  label: string;
  helper: string;
  min: number;
  max: number;
  group: "runtime" | "rooms" | "student_day" | "exam";
}

const NUMERIC_SETTINGS: ReadonlyArray<NumericSettingSpec> = [
  {
    key: "solver_time_limit_seconds",
    label: "Solver time limit (seconds)",
    helper: "Maximum search time per generation run (5–600). Larger faculties typically need 60–180 s.",
    min: 5,
    max: 600,
    group: "runtime",
  },
  {
    key: "w_home_room",
    label: "Keep classes in home room",
    helper: "Penalty for each lecture or tutorial placed outside the section's assigned home room (0–1000).",
    min: 0,
    max: 1000,
    group: "rooms",
  },
  {
    key: "w_extra_room",
    label: "Avoid extra rooms per week",
    helper: "Penalty for each additional lecture room beyond 1 used by a section in a week (0–1000).",
    min: 0,
    max: 1000,
    group: "rooms",
  },
  {
    key: "w_room_switch",
    label: "Avoid mid-half-day room switches",
    helper: "Penalty when back-to-back lectures in the same half-day change rooms (0–1000).",
    min: 0,
    max: 1000,
    group: "rooms",
  },
  {
    key: "w_gap",
    label: "Avoid student idle gaps",
    helper: "Penalty per empty teaching period between a student group's classes on the same day (0–1000).",
    min: 0,
    max: 1000,
    group: "student_day",
  },
  {
    key: "w_afternoon",
    label: "Prefer morning lectures",
    helper: "Penalty for placing 2 or more non-lab sessions in the same afternoon half-day (0–1000).",
    min: 0,
    max: 1000,
    group: "student_day",
  },
  {
    key: "w_start",
    label: "Start student days early",
    helper: "Penalty per empty morning period before a group's first class of the day (0–1000).",
    min: 0,
    max: 1000,
    group: "student_day",
  },
  {
    key: "w_day_length",
    label: "Keep student days compact",
    helper: "Penalty pushing each student group's last period of the day earlier (0–1000).",
    min: 0,
    max: 1000,
    group: "student_day",
  },
  {
    key: "exam_duration_minutes",
    label: "Default exam duration (minutes)",
    helper: "Mid-exam default is 90 minutes (final exams are typically 180 minutes). Used to detect overlapping exam times when a slot has no explicit duration (30–360).",
    min: 30,
    max: 360,
    group: "exam",
  },
  {
    key: "w_exam_room_stability",
    label: "Keep exam sections in one room",
    helper: "Soft penalty for each additional exam room used by the same section across exam week (0–1000).",
    min: 0,
    max: 1000,
    group: "exam",
  },
  {
    key: "min_rest_days",
    label: "Minimum rest days between exams",
    helper: "Full calendar rest days targeted between a section's exams (0–7; 0 = avoid back-to-back days softly).",
    min: 0,
    max: 7,
    group: "exam",
  },
];

const SEED_MAX = 2_147_483_646;

const WORKING_DAY_OPTIONS: ReadonlyArray<{ num: number; short: string; label: string }> = [
  { num: 1, short: "Mon", label: "Monday" },
  { num: 2, short: "Tue", label: "Tuesday" },
  { num: 3, short: "Wed", label: "Wednesday" },
  { num: 4, short: "Thu", label: "Thursday" },
  { num: 5, short: "Fri", label: "Friday" },
  { num: 6, short: "Sat", label: "Saturday" },
];

type FormDraft = {
  working_days: number[];
  solver_time_limit_seconds: string;
  w_gap: string;
  w_day_length: string;
  w_home_room: string;
  w_extra_room: string;
  w_room_switch: string;
  w_afternoon: string;
  w_start: string;
  band_mode: boolean;
  allow_single_period_in_band_mode: boolean;
  allow_cross_band_sessions: boolean;
  one_lab_per_half_day: boolean;
  random_seed: string;
  exam_duration_minutes: string;
  w_exam_room_stability: string;
  min_rest_days: string;
  min_rest_days_hard: boolean;
  seating_ratio: string;
  use_ethiopian_clock: boolean;
};

function toDraft(s: TermSettings): FormDraft {
  const days =
    Array.isArray(s.working_days) && s.working_days.length > 0
      ? [...new Set(s.working_days.map(Number).filter((d) => d >= 1 && d <= 6))].sort((a, b) => a - b)
      : [1, 2, 3, 4, 5];
  return {
    working_days: days,
    solver_time_limit_seconds: String(s.solver_time_limit_seconds),
    w_gap: String(s.w_gap),
    w_day_length: String(s.w_day_length),
    w_home_room: String(s.w_home_room),
    w_extra_room: String(s.w_extra_room),
    w_room_switch: String(s.w_room_switch),
    w_afternoon: String(s.w_afternoon),
    w_start: String(s.w_start),
    band_mode: s.band_mode,
    allow_single_period_in_band_mode: s.allow_single_period_in_band_mode ?? true,
    allow_cross_band_sessions: s.allow_cross_band_sessions ?? false,
    one_lab_per_half_day: s.one_lab_per_half_day,
    random_seed: s.random_seed === null ? "" : String(s.random_seed),
    exam_duration_minutes: String(s.exam_duration_minutes ?? 90),
    w_exam_room_stability: String(s.w_exam_room_stability ?? 30),
    min_rest_days: String(s.min_rest_days ?? 0),
    min_rest_days_hard: s.min_rest_days_hard ?? false,
    seating_ratio: String(s.seating_ratio ?? 1.0),
    use_ethiopian_clock: s.use_ethiopian_clock ?? true,
  };
}

function validateDraft(draft: FormDraft): Record<string, string> {
  const errs: Record<string, string> = {};
  if (!draft.working_days || draft.working_days.length === 0) {
    errs.working_days = "Select at least one working day (Mon–Sat).";
  }
  for (const spec of NUMERIC_SETTINGS) {
    const raw = draft[spec.key].trim();
    if (raw === "" || !/^-?\d+$/.test(raw)) {
      errs[spec.key] = `Enter a whole number between ${spec.min} and ${spec.max}.`;
      continue;
    }
    const n = Number(raw);
    if (!Number.isInteger(n) || n < spec.min || n > spec.max) {
      errs[spec.key] = `Must be between ${spec.min} and ${spec.max}.`;
    }
  }
  const seedRaw = draft.random_seed.trim();
  if (seedRaw !== "") {
    if (!/^-?\d+$/.test(seedRaw)) {
      errs.random_seed = `Leave blank for automatic seed, or enter a whole number (0–${SEED_MAX}).`;
    } else {
      const s = Number(seedRaw);
      if (s < 0 || s > SEED_MAX) {
        errs.random_seed = `Must be between 0 and ${SEED_MAX}.`;
      }
    }
  }
  const ratioRaw = draft.seating_ratio.trim();
  const ratioNum = Number(ratioRaw);
  if (ratioRaw === "" || !Number.isFinite(ratioNum) || ratioNum < 0.25 || ratioNum > 2.0) {
    errs.seating_ratio = "Enter a number between 0.25 and 2.0.";
  }
  return errs;
}

function countDraftChanges(current: FormDraft, baseline: FormDraft): number {
  let count = 0;
  if (current.working_days.join(",") !== baseline.working_days.join(",")) {
    count += 1;
  }
  const scalarKeys: ReadonlyArray<Exclude<keyof FormDraft, "working_days">> = [
    "solver_time_limit_seconds",
    "w_gap",
    "w_day_length",
    "w_home_room",
    "w_extra_room",
    "w_room_switch",
    "w_afternoon",
    "w_start",
    "band_mode",
    "allow_single_period_in_band_mode",
    "allow_cross_band_sessions",
    "one_lab_per_half_day",
    "random_seed",
    "exam_duration_minutes",
    "w_exam_room_stability",
    "min_rest_days",
    "min_rest_days_hard",
    "seating_ratio",
    "use_ethiopian_clock",
  ];
  for (const key of scalarKeys) {
    if (current[key] !== baseline[key]) {
      count += 1;
    }
  }
  return count;
}

const TOGGLE_ROW_STYLE: React.CSSProperties = {
  display: "flex",
  alignItems: "flex-start",
  gap: 12,
  padding: "12px 0",
  borderTop: "1px solid var(--border)",
  cursor: "pointer",
};

const TOGGLE_TITLE_STYLE: React.CSSProperties = {
  display: "block",
  fontSize: "0.9375rem",
  fontWeight: 600,
  color: "var(--text)",
  lineHeight: 1.35,
  marginBottom: 2,
};

export function TimetableSettingsPage() {
  useDocumentTitle("Solver Settings");
  const queryClient = useQueryClient();

  const [selectedTermId, setSelectedTermId] = useState<number | null>(() => getSavedTermId());
  const [draft, setDraft] = useState<FormDraft | null>(null);
  const [banner, setBanner] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  const termsQuery = useQuery({
    queryKey: ["timetable", "terms"],
    queryFn: () => api.listTerms(),
  });

  useEffect(() => {
    const terms = termsQuery.data;
    if (!terms || terms.length === 0) return;
    if (!selectedTermId || !terms.some((t) => t.id === selectedTermId)) {
      setSelectedTermId(terms[0].id);
      setSavedTermId(terms[0].id);
    }
  }, [termsQuery.data, selectedTermId]);

  const settingsQuery = useQuery({
    queryKey: ["timetable", "settings", selectedTermId],
    queryFn: () => api.getTermSettings(selectedTermId!),
    enabled: Boolean(selectedTermId),
  });

  useEffect(() => {
    if (settingsQuery.data) {
      setDraft(toDraft(settingsQuery.data.settings));
    }
  }, [settingsQuery.data]);

  const baselineDraft = useMemo(
    () => (settingsQuery.data ? toDraft(settingsQuery.data.settings) : null),
    [settingsQuery.data]
  );

  const dirtyCount = useMemo(
    () => (draft && baselineDraft ? countDraftChanges(draft, baselineDraft) : 0),
    [draft, baselineDraft]
  );
  const isDirty = dirtyCount > 0;

  const errors = useMemo(() => (draft ? validateDraft(draft) : {}), [draft]);
  const hasErrors = Object.keys(errors).length > 0;

  const saveMutation = useMutation({
    mutationFn: (payload: TermSettings) => api.updateTermSettings(selectedTermId!, payload),
    onSuccess: (res) => {
      queryClient.setQueryData(["timetable", "settings", selectedTermId], res);
      setDraft(toDraft(res.settings));
      setBanner({ kind: "success", text: "Solver settings saved for this term." });
    },
    onError: (err: unknown) => {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not save solver settings.",
      });
    },
  });

  const handleResetToDefaults = () => {
    if (!settingsQuery.data) return;
    setDraft(toDraft(settingsQuery.data.defaults));
    setBanner({
      kind: "success",
      text: "Defaults loaded into the form. Click Save Settings to apply them.",
    });
  };

  const handleDiscardChanges = () => {
    if (!baselineDraft) return;
    setDraft(baselineDraft);
    setBanner(null);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft || hasErrors || !selectedTermId) return;
    setBanner(null);
    const seedRaw = draft.random_seed.trim();
    saveMutation.mutate({
      working_days: [...draft.working_days].sort((a, b) => a - b),
      solver_time_limit_seconds: Number(draft.solver_time_limit_seconds),
      w_gap: Number(draft.w_gap),
      w_day_length: Number(draft.w_day_length),
      w_home_room: Number(draft.w_home_room),
      w_extra_room: Number(draft.w_extra_room),
      w_room_switch: Number(draft.w_room_switch),
      w_afternoon: Number(draft.w_afternoon),
      w_start: Number(draft.w_start),
      band_mode: draft.band_mode,
      allow_single_period_in_band_mode: draft.allow_single_period_in_band_mode,
      allow_cross_band_sessions: draft.allow_cross_band_sessions,
      one_lab_per_half_day: draft.one_lab_per_half_day,
      random_seed: seedRaw === "" ? null : Number(seedRaw),
      exam_duration_minutes: Number(draft.exam_duration_minutes),
      w_exam_room_stability: Number(draft.w_exam_room_stability),
      min_rest_days: Number(draft.min_rest_days),
      min_rest_days_hard: draft.min_rest_days_hard,
      seating_ratio: Number(draft.seating_ratio),
      use_ethiopian_clock: draft.use_ethiopian_clock,
    });
  };

  const terms = termsQuery.data ?? [];

  const renderNumericField = (spec: NumericSettingSpec) => {
    if (!draft) return null;
    const err = errors[spec.key];
    const inputId = `setting-${spec.key}`;
    const helpId = `${inputId}-help`;
    const errId = `${inputId}-error`;
    return (
      <div className="field" key={spec.key}>
        <label htmlFor={inputId}>{spec.label}</label>
        <input
          id={inputId}
          type="number"
          inputMode="numeric"
          min={spec.min}
          max={spec.max}
          className="input mono"
          value={draft[spec.key]}
          aria-invalid={Boolean(err)}
          aria-describedby={err ? `${helpId} ${errId}` : helpId}
          onChange={(e) => {
            setBanner(null);
            setDraft({ ...draft, [spec.key]: e.target.value });
          }}
        />
        <span id={helpId} className="field-hint">
          {spec.helper}
        </span>
        {err && (
          <span
            id={errId}
            role="alert"
            style={{ fontSize: "0.8125rem", color: "var(--danger)", fontWeight: 600 }}
          >
            {err}
          </span>
        )}
      </div>
    );
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Solver Settings</h1>
          <p className="page-subtitle">
            Tune soft scheduling weights, time-band rules, and default runtime limits for future
            timetable generations in this term
          </p>
        </div>
      </div>

      {banner && (
        <div
          className={`alert ${banner.kind === "success" ? "alert-success" : "alert-error"}`}
          role={banner.kind === "error" ? "alert" : "status"}
        >
          {banner.kind === "success" ? (
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          )}
          <div className="alert-body">{banner.text}</div>
        </div>
      )}

      {terms.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={<Settings2 size={18} strokeWidth={1.5} />}
            title="No academic terms yet"
            description="Create a term before configuring solver weights and scheduling options."
            action={
              <Link to="/staff/timetable/terms" className="btn btn-primary btn-sm">
                Go to Terms &amp; Imports
              </Link>
            }
          />
        </div>
      ) : (
        <form onSubmit={handleSubmit} noValidate>
          <div className="settings-layout">
            <section
              className="card settings-card-wide"
              aria-labelledby="settings-term-heading"
            >
              <div className="card-header">
                <div>
                  <h2 id="settings-term-heading" className="card-title">
                    Term &amp; Runtime Defaults
                  </h2>
                  <p className="card-desc">
                    Changes apply to new generation runs and never alter already-saved versions
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!settingsQuery.data || saveMutation.isPending}
                  onClick={handleResetToDefaults}
                >
                  <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Reset to defaults</span>
                </button>
              </div>

              <div className="form-grid" style={{ alignItems: "start" }}>
                <div className="field">
                  <label htmlFor="settings-term">Academic Term</label>
                  <select
                    id="settings-term"
                    className="select"
                    value={selectedTermId ?? ""}
                    onChange={(e) => {
                      const id = Number(e.target.value);
                      setBanner(null);
                      setSelectedTermId(id);
                      setSavedTermId(id);
                    }}
                  >
                    {terms.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                        {t.faculty_name || t.faculty_code
                          ? ` — ${t.faculty_name || t.faculty_code}`
                          : ""}{" "}
                        ({t.academic_year || t.semester || "Term"})
                      </option>
                    ))}
                  </select>
                  <span className="field-hint">
                    Settings are stored per term and used by future runs.
                  </span>
                </div>

                {draft && renderNumericField(NUMERIC_SETTINGS[0])}

                {draft && (
                  <div className="field">
                    <label htmlFor="setting-random_seed">Default random seed (optional)</label>
                    <input
                      id="setting-random_seed"
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={SEED_MAX}
                      placeholder="Automatic"
                      className="input mono"
                      value={draft.random_seed}
                      aria-invalid={Boolean(errors.random_seed)}
                      aria-describedby={
                        errors.random_seed
                          ? "setting-random_seed-help setting-random_seed-error"
                          : "setting-random_seed-help"
                      }
                      onChange={(e) => {
                        setBanner(null);
                        setDraft({ ...draft, random_seed: e.target.value });
                      }}
                    />
                    <span id="setting-random_seed-help" className="field-hint">
                      Leave blank to pick a fresh seed automatically, or enter a number to reproduce
                      the same schedule.
                    </span>
                    {errors.random_seed && (
                      <span
                        id="setting-random_seed-error"
                        role="alert"
                        style={{ fontSize: "0.8125rem", color: "var(--danger)", fontWeight: 600 }}
                      >
                        {errors.random_seed}
                      </span>
                    )}
                  </div>
                )}
              </div>
            </section>

            {settingsQuery.isLoading && !draft && (
              <div className="card settings-card-wide">
                <p style={{ margin: 0, color: "var(--text-muted)" }}>Loading term settings…</p>
              </div>
            )}

            {settingsQuery.isError && (
              <div className="alert alert-error settings-card-wide" role="alert" style={{ marginBottom: 0 }}>
                <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">Could not load settings for the selected term.</div>
              </div>
            )}

            {draft && (
              <>
                <section className="card" aria-labelledby="settings-rules-heading">
                  <div className="card-header">
                    <div>
                      <h2 id="settings-rules-heading" className="card-title">
                        Structural Scheduling Rules
                      </h2>
                      <p className="card-desc">
                        Hard rules enforced during both feasibility search and optimisation
                      </p>
                    </div>
                  </div>

                  <div
                    className="inset-band"
                    style={
                      errors.working_days
                        ? { outline: "1px solid var(--danger)", marginBottom: 16 }
                        : { marginBottom: 16 }
                    }
                  >
                    <fieldset
                      style={{ margin: 0, padding: 0, border: 0 }}
                      aria-describedby={
                        errors.working_days
                          ? "setting-working_days-error"
                          : "setting-working_days-help"
                      }
                    >
                      <legend
                        style={{
                          padding: 0,
                          marginBottom: 8,
                          fontSize: "0.9375rem",
                          fontWeight: 600,
                          color: "var(--text)",
                        }}
                      >
                        Working days (Mon–Sat)
                      </legend>
                      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                        {WORKING_DAY_OPTIONS.map((d) => {
                          const checked = draft.working_days.includes(d.num);
                          return (
                            <label
                              key={d.num}
                              className="check-chip"
                              htmlFor={`setting-day-${d.num}`}
                            >
                              <input
                                id={`setting-day-${d.num}`}
                                type="checkbox"
                                checked={checked}
                                aria-label={d.label}
                                onChange={() => {
                                  setBanner(null);
                                  const next = checked
                                    ? draft.working_days.filter((x) => x !== d.num)
                                    : [...draft.working_days, d.num].sort((a, b) => a - b);
                                  setDraft({ ...draft, working_days: next });
                                }}
                              />
                              <span>{d.short}</span>
                            </label>
                          );
                        })}
                      </div>
                      <p
                        id="setting-working_days-help"
                        className="field-hint"
                        style={{ margin: "10px 0 0" }}
                      >
                        Enable Saturday for faculties that schedule classes six days a week. At
                        least one day is required.
                      </p>
                      {errors.working_days && (
                        <p
                          id="setting-working_days-error"
                          role="alert"
                          style={{
                            margin: "6px 0 0",
                            fontSize: "0.8125rem",
                            color: "var(--danger)",
                            fontWeight: 600,
                          }}
                        >
                          {errors.working_days}
                        </p>
                      )}
                    </fieldset>
                  </div>

                  <div>
                    <label
                      htmlFor="setting-band_mode"
                      style={{ ...TOGGLE_ROW_STYLE, borderTop: "none", paddingTop: 4 }}
                    >
                      <input
                        id="setting-band_mode"
                        type="checkbox"
                        checked={draft.band_mode}
                        onChange={(e) => {
                          setBanner(null);
                          setDraft({ ...draft, band_mode: e.target.checked });
                        }}
                        style={{ marginTop: 4, accentColor: "var(--brand)", flexShrink: 0 }}
                      />
                      <span>
                        <strong style={TOGGLE_TITLE_STYLE}>BDU time-band alignment</strong>
                        <span className="field-hint" style={{ display: "block", marginTop: 0 }}>
                          Align every class and lab to Bahir Dar University&apos;s 2+3 morning and
                          2+3 afternoon bands (never crossing lunch).
                        </span>
                      </span>
                    </label>

                    <label
                      htmlFor="setting-allow_single_period_in_band_mode"
                      style={TOGGLE_ROW_STYLE}
                    >
                      <input
                        id="setting-allow_single_period_in_band_mode"
                        type="checkbox"
                        checked={draft.allow_single_period_in_band_mode}
                        onChange={(e) => {
                          setBanner(null);
                          setDraft({
                            ...draft,
                            allow_single_period_in_band_mode: e.target.checked,
                          });
                        }}
                        style={{ marginTop: 4, accentColor: "var(--brand)", flexShrink: 0 }}
                      />
                      <span>
                        <strong style={TOGGLE_TITLE_STYLE}>
                          Allow 1-period sessions in band mode
                        </strong>
                        <span className="field-hint" style={{ display: "block", marginTop: 0 }}>
                          When enabled, single-period tutorials or lectures may be placed in any
                          valid period while time-band alignment is active.
                        </span>
                      </span>
                    </label>

                    <label
                      htmlFor="setting-allow_cross_band_sessions"
                      style={TOGGLE_ROW_STYLE}
                    >
                      <input
                        id="setting-allow_cross_band_sessions"
                        type="checkbox"
                        checked={draft.allow_cross_band_sessions}
                        onChange={(e) => {
                          setBanner(null);
                          setDraft({ ...draft, allow_cross_band_sessions: e.target.checked });
                        }}
                        style={{ marginTop: 4, accentColor: "var(--brand)", flexShrink: 0 }}
                      />
                      <span>
                        <strong style={TOGGLE_TITLE_STYLE}>
                          Allow sessions to span across bands (never lunch)
                        </strong>
                        <span className="field-hint" style={{ display: "block", marginTop: 0 }}>
                          Permit multi-period sessions (such as long labs or workshops) to cross the
                          mid-morning or mid-afternoon band boundary while still never crossing
                          lunch.
                        </span>
                      </span>
                    </label>

                    <label
                      htmlFor="setting-one_lab_per_half_day"
                      style={{ ...TOGGLE_ROW_STYLE, paddingBottom: 0 }}
                    >
                      <input
                        id="setting-one_lab_per_half_day"
                        type="checkbox"
                        checked={draft.one_lab_per_half_day}
                        onChange={(e) => {
                          setBanner(null);
                          setDraft({ ...draft, one_lab_per_half_day: e.target.checked });
                        }}
                        style={{ marginTop: 4, accentColor: "var(--brand)", flexShrink: 0 }}
                      />
                      <span>
                        <strong style={TOGGLE_TITLE_STYLE}>
                          At most one lab block per half-day
                        </strong>
                        <span className="field-hint" style={{ display: "block", marginTop: 0 }}>
                          Limit each section to one lab block per morning and one per afternoon. A
                          G1/G2 lab pair counts as one block.
                        </span>
                      </span>
                    </label>
                  </div>
                </section>

                <section className="card" aria-labelledby="settings-exam-heading">
                  <div className="card-header">
                    <div>
                      <h2 id="settings-exam-heading" className="card-title">
                        Exam Scheduling Settings
                      </h2>
                      <p className="card-desc">
                        Configure Ethiopian clock parsing, exam duration, room stability, seating
                        capacity ratio, and rest-day spacing for exam generation
                      </p>
                    </div>
                  </div>
                  <div className="form-grid form-grid-2" style={{ alignItems: "start" }}>
                    {NUMERIC_SETTINGS.filter((s) => s.group === "exam").map(renderNumericField)}
                    <div className="field">
                      <label htmlFor="setting-seating_ratio">Exam seating capacity ratio</label>
                      <input
                        id="setting-seating_ratio"
                        type="number"
                        step="0.05"
                        min={0.25}
                        max={2.0}
                        className="input mono"
                        value={draft.seating_ratio}
                        aria-invalid={Boolean(errors.seating_ratio)}
                        aria-describedby={
                          errors.seating_ratio
                            ? "setting-seating_ratio-help setting-seating_ratio-error"
                            : "setting-seating_ratio-help"
                        }
                        onChange={(e) => {
                          setBanner(null);
                          setDraft({ ...draft, seating_ratio: e.target.value });
                        }}
                      />
                      <span id="setting-seating_ratio-help" className="field-hint">
                        Multiplier on section enrollment when an exam omits min capacity (0.25–2.0;
                        1.0 = full seating).
                      </span>
                      {errors.seating_ratio && (
                        <span
                          id="setting-seating_ratio-error"
                          role="alert"
                          style={{ fontSize: "0.8125rem", color: "var(--danger)", fontWeight: 600 }}
                        >
                          {errors.seating_ratio}
                        </span>
                      )}
                    </div>
                  </div>

                  <hr className="card-divider" />

                  <div>
                    <label
                      htmlFor="setting-use_ethiopian_clock"
                      style={{ ...TOGGLE_ROW_STYLE, borderTop: "none", paddingTop: 0 }}
                    >
                      <input
                        id="setting-use_ethiopian_clock"
                        type="checkbox"
                        checked={draft.use_ethiopian_clock}
                        onChange={(e) => {
                          setBanner(null);
                          setDraft({ ...draft, use_ethiopian_clock: e.target.checked });
                        }}
                        style={{ marginTop: 4, accentColor: "var(--brand)", flexShrink: 0 }}
                      />
                      <span>
                        <strong style={TOGGLE_TITLE_STYLE}>
                          Use Ethiopian clock for exam start times
                        </strong>
                        <span className="field-hint" style={{ display: "block", marginTop: 0 }}>
                          Interpret slot start times such as 2:30 (8:30 AM) and 8:00 (2:00 PM) on
                          the Ethiopian clock.
                        </span>
                      </span>
                    </label>

                    <label
                      htmlFor="setting-min_rest_days_hard"
                      style={{ ...TOGGLE_ROW_STYLE, paddingBottom: 0 }}
                    >
                      <input
                        id="setting-min_rest_days_hard"
                        type="checkbox"
                        checked={draft.min_rest_days_hard}
                        onChange={(e) => {
                          setBanner(null);
                          setDraft({ ...draft, min_rest_days_hard: e.target.checked });
                        }}
                        style={{ marginTop: 4, accentColor: "var(--brand)", flexShrink: 0 }}
                      />
                      <span>
                        <strong style={TOGGLE_TITLE_STYLE}>
                          Enforce minimum rest days as a hard rule
                        </strong>
                        <span className="field-hint" style={{ display: "block", marginTop: 0 }}>
                          When off, minimum rest days is a soft preference. Turn on to forbid
                          shorter gaps strictly.
                        </span>
                      </span>
                    </label>
                  </div>
                </section>

                <section className="card" aria-labelledby="settings-rooms-heading">
                  <div className="card-header">
                    <div>
                      <h2 id="settings-rooms-heading" className="card-title">
                        Room Stability Weights (Soft)
                      </h2>
                      <p className="card-desc">
                        Higher numbers push the solver harder to keep sections in one home room.
                        Soft weights never make a valid timetable infeasible.
                      </p>
                    </div>
                  </div>
                  <div className="form-grid form-grid-2" style={{ alignItems: "start" }}>
                    {NUMERIC_SETTINGS.filter((s) => s.group === "rooms").map(renderNumericField)}
                  </div>
                </section>

                <section className="card" aria-labelledby="settings-student-heading">
                  <div className="card-header">
                    <div>
                      <h2 id="settings-student-heading" className="card-title">
                        Student Day Quality Weights (Soft)
                      </h2>
                      <p className="card-desc">
                        Set any weight to <span className="mono">0</span> to turn that preference
                        off
                      </p>
                    </div>
                  </div>
                  <div className="form-grid form-grid-2" style={{ alignItems: "start" }}>
                    {NUMERIC_SETTINGS.filter((s) => s.group === "student_day").map(
                      renderNumericField
                    )}
                  </div>
                </section>
              </>
            )}
          </div>

          {draft && (
            <div
              className={isDirty ? "sticky-save-bar" : undefined}
              style={isDirty ? undefined : { marginTop: 20 }}
              data-testid={isDirty ? "sticky-save-bar" : "settings-actions-bar"}
            >
              <div
                className={isDirty ? "sticky-save-bar-inner" : "row"}
                style={isDirty ? undefined : { justifyContent: "flex-end", gap: 10 }}
              >
                {isDirty && (
                  <div className="sticky-save-bar-status" role="status" aria-live="polite">
                    <span className="badge badge-primary" style={{ fontVariantNumeric: "tabular-nums" }}>
                      {dirtyCount} unsaved {dirtyCount === 1 ? "change" : "changes"}
                    </span>
                    {hasErrors && (
                      <span style={{ fontSize: "0.875rem", color: "var(--danger)", fontWeight: 600 }}>
                        Fix highlighted errors before saving
                      </span>
                    )}
                  </div>
                )}
                <div className={isDirty ? "sticky-save-bar-actions" : "row"} style={{ gap: 10 }}>
                  {isDirty && (
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      disabled={saveMutation.isPending}
                      onClick={handleDiscardChanges}
                    >
                      Discard changes
                    </button>
                  )}
                  <Link to="/staff/timetable/generate" className="btn">
                    Back to Generate &amp; Versions
                  </Link>
                  <button
                    type="submit"
                    className="btn btn-primary"
                    disabled={hasErrors || saveMutation.isPending}
                  >
                    <Save size={15} strokeWidth={1.5} aria-hidden="true" />
                    <span>{saveMutation.isPending ? "Saving…" : "Save Settings"}</span>
                  </button>
                </div>
              </div>
            </div>
          )}
        </form>
      )}
    </div>
  );
}
