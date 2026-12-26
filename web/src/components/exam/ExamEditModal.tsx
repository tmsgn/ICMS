import React, { useEffect, useState } from "react";
import { AlertCircle, Check, Pin, X } from "lucide-react";
import { ExamInvigilatorPicker } from "./ExamInvigilatorPicker";
import { ExamItemDraft, ExamSlotDraft, validateExamItem } from "./types";

interface ExamEditModalProps {
  mode: "add" | "edit";
  initialExam: ExamItemDraft;
  examDays: string[];
  slots: ExamSlotDraft[];
  invigilatorNames: string[];
  onClose: () => void;
  onSave: (exam: ExamItemDraft) => void;
}

export function ExamEditModal({
  mode,
  initialExam,
  examDays,
  slots,
  invigilatorNames,
  onClose,
  onSave,
}: ExamEditModalProps) {
  const [form, setForm] = useState<ExamItemDraft>(() => ({
    ...initialExam,
    invigilators: [...initialExam.invigilators],
    allowed_slots: [...initialExam.allowed_slots],
  }));
  const [errors, setErrors] = useState<string[]>([]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const validDays = examDays.map((d) => d.trim()).filter(Boolean);
  const validSlots = slots.filter((s) => s.code.trim());

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const issues = validateExamItem(form);
    if (issues.length > 0) {
      setErrors(issues);
      return;
    }
    setErrors([]);
    onSave({
      ...form,
      code: form.code.trim(),
      course_code: form.course_code.trim(),
      course_name: form.course_name.trim(),
      common_group: form.common_group.trim(),
      fixed_day: form.fixed_day.trim(),
      fixed_slot_code: form.fixed_slot_code.trim(),
    });
  };

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="modal-panel"
        style={{ maxWidth: 640 }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="exam-edit-modal-title"
        data-testid="exam-edit-modal"
      >
        <div className="modal-header">
          <div>
            <h2 id="exam-edit-modal-title" className="card-title" style={{ marginBottom: 2 }}>
              {mode === "add" ? "Add Exam" : `Edit Exam — ${initialExam.course_code || initialExam.code}`}
            </h2>
            <p className="card-desc" style={{ marginTop: 0 }}>
              Changes are staged locally until you click Save Changes on the Exam Schedule page.
            </p>
          </div>
          <button
            type="button"
            className="btn-icon"
            onClick={onClose}
            aria-label="Close exam dialog"
          >
            <X size={16} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", minHeight: 0, flex: 1 }}>
          <div className="modal-body" style={{ gap: 14, paddingBottom: 16 }}>
            {errors.length > 0 && (
              <div className="alert alert-error" role="alert" data-testid="exam-modal-errors" style={{ marginBottom: 0 }}>
                <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
                <div className="alert-body">
                  <strong>Please fix the following:</strong>
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                    {errors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            <div className="form-grid">
              <div className="field">
                <label htmlFor="modal-ex-code">Exam Code</label>
                <input
                  id="modal-ex-code"
                  className="input mono"
                  value={form.code}
                  onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
                  placeholder="e.g. EX-01"
                />
              </div>
              <div className="field">
                <label htmlFor="modal-ex-ccode">Course Code</label>
                <input
                  id="modal-ex-ccode"
                  className="input mono"
                  value={form.course_code}
                  onChange={(e) => setForm((f) => ({ ...f, course_code: e.target.value }))}
                  placeholder="e.g. COMP101"
                />
              </div>
              <div className="field" style={{ gridColumn: "1 / -1" }}>
                <label htmlFor="modal-ex-cname">Course Name</label>
                <input
                  id="modal-ex-cname"
                  className="input"
                  value={form.course_name}
                  onChange={(e) => setForm((f) => ({ ...f, course_name: e.target.value }))}
                  placeholder="e.g. Data Structures"
                />
              </div>
              <div className="field">
                <label htmlFor="modal-ex-secs">Section Codes (comma-separated)</label>
                <input
                  id="modal-ex-secs"
                  className="input mono"
                  value={form.section_codes_text}
                  onChange={(e) => setForm((f) => ({ ...f, section_codes_text: e.target.value }))}
                  placeholder="e.g. CS-2A, CS-2B"
                />
              </div>
              <div className="field">
                <label htmlFor="modal-ex-cap">Minimum Capacity (0 = auto)</label>
                <input
                  id="modal-ex-cap"
                  type="number"
                  min={0}
                  className="input mono"
                  value={form.min_capacity}
                  onChange={(e) =>
                    setForm((f) => ({
                      ...f,
                      min_capacity: e.target.value === "" ? 0 : Number(e.target.value),
                    }))
                  }
                />
              </div>
              <div className="field" style={{ gridColumn: "1 / -1" }}>
                <label htmlFor="modal-ex-group">Common-Exam Group (optional)</label>
                <input
                  id="modal-ex-group"
                  className="input mono"
                  value={form.common_group}
                  onChange={(e) => setForm((f) => ({ ...f, common_group: e.target.value }))}
                  placeholder="Exams sharing the same group sit at the same date and shift"
                />
              </div>
            </div>

            {validSlots.length > 0 && (
              <fieldset style={{ border: "none", margin: 0, padding: 0 }}>
                <legend
                  style={{
                    fontSize: "0.875rem",
                    fontWeight: 600,
                    color: "var(--text-secondary)",
                    marginBottom: 8,
                  }}
                >
                  Allowed Shifts (leave blank for any shift)
                </legend>
                <div className="row" style={{ gap: 8 }}>
                  {validSlots.map((slot) => {
                    const code = slot.code.trim();
                    const checked = form.allowed_slots.includes(code);
                    return (
                      <label key={code} className="check-chip">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setForm((f) => ({
                              ...f,
                              allowed_slots: checked
                                ? f.allowed_slots.filter((c) => c !== code)
                                : [...f.allowed_slots, code],
                            }))
                          }
                        />
                        <span className="mono">{code}</span>
                        {slot.label && (
                          <span style={{ color: "var(--text-muted)", fontSize: "0.8125rem" }}>
                            {slot.label}
                          </span>
                        )}
                      </label>
                    );
                  })}
                </div>
              </fieldset>
            )}

            <hr className="card-divider" style={{ margin: "2px 0" }} />

            <div className="inset-band">
              <div className="row" style={{ gap: 6, marginBottom: 10 }}>
                <Pin size={14} strokeWidth={1.5} aria-hidden="true" style={{ color: "var(--brand-text)" }} />
                <strong style={{ fontSize: "0.875rem" }}>Pinned Date &amp; Shift (optional)</strong>
              </div>
              <div className="form-grid">
                <div className="field">
                  <label htmlFor="modal-ex-fixed-day">Pinned Date</label>
                  <select
                    id="modal-ex-fixed-day"
                    className="select mono"
                    value={validDays.includes(form.fixed_day) ? form.fixed_day : form.fixed_day ? "__early__" : ""}
                    onChange={(e) => {
                      const v = e.target.value;
                      if (v === "__early__") return;
                      setForm((f) => ({ ...f, fixed_day: v }));
                    }}
                  >
                    <option value="">Not pinned</option>
                    {form.fixed_day && !validDays.includes(form.fixed_day) && (
                      <option value="__early__">{form.fixed_day} (Early exam exception)</option>
                    )}
                    {validDays.map((day) => (
                      <option key={day} value={day}>
                        {day}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="modal-ex-fixed-slot">Pinned Shift</label>
                  <select
                    id="modal-ex-fixed-slot"
                    className="select"
                    value={form.fixed_slot_code}
                    onChange={(e) => setForm((f) => ({ ...f, fixed_slot_code: e.target.value }))}
                  >
                    <option value="">Not pinned</option>
                    {form.fixed_slot_code &&
                      !validSlots.some((s) => s.code.trim() === form.fixed_slot_code) && (
                        <option value={form.fixed_slot_code}>
                          {form.fixed_slot_code} (custom)
                        </option>
                      )}
                    {validSlots.map((slot) => (
                      <option key={slot.code} value={slot.code.trim()}>
                        {slot.code.trim()} {slot.label ? `— ${slot.label}` : ""}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field" style={{ gridColumn: "1 / -1" }}>
                  <label htmlFor="modal-ex-early-day">
                    Or Early Exam Date Before Exam Period (EC, optional exception)
                  </label>
                  <input
                    id="modal-ex-early-day"
                    className="input mono"
                    value={form.fixed_day && !validDays.includes(form.fixed_day) ? form.fixed_day : ""}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, fixed_day: e.target.value.trim() }))
                    }
                    placeholder="e.g. 2/5/2019 (non-Sunday date before normal exam days)"
                  />
                  <span style={{ fontSize: "0.8125rem", color: "var(--text-muted)" }}>
                    Use when class and teacher agree to take this exam early. Marked clearly as an exception in the schedule and PDF.
                  </span>
                </div>
              </div>
            </div>

            <div className="inset-band">
              <div className="row" style={{ gap: 6, marginBottom: 8 }}>
                <strong style={{ fontSize: "0.875rem" }}>
                  Officer Rest-Day Exception (Finals)
                </strong>
              </div>
              <label className="check-chip" style={{ marginBottom: form.rest_day_exception ? 10 : 0 }}>
                <input
                  type="checkbox"
                  checked={Boolean(form.rest_day_exception)}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, rest_day_exception: e.target.checked }))
                  }
                />
                <span>Allow this exam without a free rest day before/after (shown before publishing)</span>
              </label>
              {form.rest_day_exception && (
                <div className="field">
                  <label htmlFor="modal-ex-rest-reason">Exception Reason (optional)</label>
                  <input
                    id="modal-ex-rest-reason"
                    className="input"
                    value={form.rest_day_exception_reason}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, rest_day_exception_reason: e.target.value }))
                    }
                    placeholder="e.g. Approved by faculty dean for tight exam window"
                  />
                </div>
              )}
            </div>

            <ExamInvigilatorPicker
              availableNames={invigilatorNames}
              selected={form.invigilators}
              onChange={(next) => setForm((f) => ({ ...f, invigilators: next }))}
            />
          </div>

          <div className="modal-footer">
            <button type="button" className="btn btn-sm" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-sm btn-primary">
              <Check size={14} strokeWidth={1.75} aria-hidden="true" />
              <span>{mode === "add" ? "Add to Draft" : "Apply Changes"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
