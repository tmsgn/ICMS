import React, { useEffect, useState } from "react";
import { Download, FileSpreadsheet, Info, X } from "lucide-react";
import type { ExamExcelLayout, ExamPdfLayout } from "../api/client";

interface ExportExamModalProps {
  format: "pdf" | "excel";
  versionNumber: number;
  isPublished: boolean;
  busy: boolean;
  onClose: () => void;
  onConfirmPdf?: (layout: ExamPdfLayout) => void;
  onConfirmExcel?: (layout: ExamExcelLayout) => void;
}

const PDF_OPTIONS: ReadonlyArray<{
  value: ExamPdfLayout;
  label: string;
  description: string;
}> = [
  {
    value: "bdu",
    label: "BDU Official Flat Table",
    description:
      "9-column sheet grouped by Department, Year, Sem., and Sec with Ethiopian date & clock.",
  },
  {
    value: "full",
    label: "Full (Master + Per-Section)",
    description: "Master timetable followed by one landscape page per section with bookmarks.",
  },
  {
    value: "master",
    label: "Master Schedule Only",
    description: "Chronological list of all exams with rooms and invigilators.",
  },
  {
    value: "sections",
    label: "Per-Section Pages Only",
    description: "One landscape exam schedule page per student section.",
  },
];

const EXCEL_OPTIONS: ReadonlyArray<{
  value: ExamExcelLayout;
  label: string;
  description: string;
}> = [
  {
    value: "bdu",
    label: "BDU Official Flat Table (.xlsx)",
    description:
      "Merged Department / Year / Sem. / Sec cells with Ethiopian dates stored strictly as text.",
  },
  {
    value: "master",
    label: "Master Schedule Table (.xlsx)",
    description: "Chronological table including exam codes, common groups, and invigilators.",
  },
];

export function ExportExamModal({
  format,
  versionNumber,
  isPublished,
  busy,
  onClose,
  onConfirmPdf,
  onConfirmExcel,
}: ExportExamModalProps) {
  const [pdfLayout, setPdfLayout] = useState<ExamPdfLayout>("bdu");
  const [excelLayout, setExcelLayout] = useState<ExamExcelLayout>("bdu");

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, onClose]);

  const options = format === "pdf" ? PDF_OPTIONS : EXCEL_OPTIONS;
  const current = format === "pdf" ? pdfLayout : excelLayout;

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div
        className="modal-panel"
        style={{ maxWidth: 500 }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-exam-title"
        data-testid="export-exam-modal"
      >
        <div className="modal-header">
          <div>
            <h2 id="export-exam-title" className="card-title" style={{ marginBottom: 4 }}>
              Export Exam Schedule ({format === "pdf" ? "PDF" : "Excel"})
            </h2>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span className={`badge ${isPublished ? "badge-success" : "badge-neutral"}`}>
                v{versionNumber} · {isPublished ? "Published" : "Draft"}
              </span>
            </div>
          </div>
          <button
            type="button"
            className="btn-icon"
            onClick={onClose}
            disabled={busy}
            aria-label="Close export dialog"
          >
            <X size={16} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (format === "pdf" && onConfirmPdf) {
              onConfirmPdf(pdfLayout);
            } else if (format === "excel" && onConfirmExcel) {
              onConfirmExcel(excelLayout);
            }
          }}
          style={{ display: "flex", flexDirection: "column", minHeight: 0, flex: 1 }}
        >
          <div className="modal-body" style={{ gap: 14 }}>
            <fieldset style={{ border: "none", margin: 0, padding: 0 }}>
              <legend
                style={{
                  fontSize: "0.875rem",
                  fontWeight: 600,
                  color: "var(--text-secondary)",
                  marginBottom: 10,
                }}
              >
                Choose export layout
              </legend>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {options.map((opt) => {
                  const selected = current === opt.value;
                  return (
                    <label
                      key={opt.value}
                      style={{
                        display: "flex",
                        alignItems: "flex-start",
                        gap: 10,
                        padding: "12px 14px",
                        borderRadius: "var(--radius-md)",
                        border: `1px solid ${
                          selected ? "var(--brand-border)" : "var(--border)"
                        }`,
                        background: selected ? "var(--brand-soft)" : "var(--bg-canvas)",
                        cursor: busy ? "not-allowed" : "pointer",
                      }}
                    >
                      <input
                        type="radio"
                        name="exam-export-layout"
                        value={opt.value}
                        checked={selected}
                        disabled={busy}
                        onChange={() => {
                          if (format === "pdf") {
                            setPdfLayout(opt.value as ExamPdfLayout);
                          } else {
                            setExcelLayout(opt.value as ExamExcelLayout);
                          }
                        }}
                        style={{
                          marginTop: 3,
                          accentColor: "var(--brand)",
                          flexShrink: 0,
                        }}
                      />
                      <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                        <span
                          style={{
                            fontSize: "0.9375rem",
                            fontWeight: 600,
                            color: "var(--text)",
                          }}
                        >
                          {opt.label}
                        </span>
                        <span
                          style={{
                            fontSize: "0.875rem",
                            color: "var(--text-secondary)",
                            lineHeight: 1.45,
                          }}
                        >
                          {opt.description}
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            {format === "pdf" && !isPublished && (
              <div
                className="inset-band"
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 8,
                  color: "var(--text-secondary)",
                  fontSize: "0.875rem",
                  lineHeight: 1.45,
                }}
              >
                <Info
                  size={15}
                  strokeWidth={1.5}
                  aria-hidden="true"
                  style={{ flexShrink: 0, marginTop: 2, color: "var(--brand-text)" }}
                />
                <span>
                  Unpublished versions include a subtle DRAFT stamp and both Ethiopian and Gregorian
                  generation dates in the footer.
                </span>
              </div>
            )}
          </div>

          <div className="modal-footer">
            <button type="button" className="btn btn-sm" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="btn btn-sm btn-primary" disabled={busy}>
              {format === "pdf" ? (
                <Download size={14} strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <FileSpreadsheet size={14} strokeWidth={1.5} aria-hidden="true" />
              )}
              <span>
                {busy
                  ? "Exporting…"
                  : format === "pdf"
                    ? "Download PDF"
                    : "Download Excel"}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
