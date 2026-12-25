import React, { useEffect, useState } from "react";
import { Download, Info, X } from "lucide-react";

export type PdfExportScope = "full" | "sections" | "teachers" | "rooms";

interface ExportPdfModalProps {
  versionNumber: number;
  isPublished: boolean;
  busy: boolean;
  onClose: () => void;
  onConfirm: (scope: PdfExportScope) => void;
}

const SCOPE_OPTIONS: ReadonlyArray<{
  value: PdfExportScope;
  label: string;
  description: string;
}> = [
  {
    value: "full",
    label: "Full timetable",
    description: "Sections, teachers, and rooms in one PDF with navigation bookmarks.",
  },
  {
    value: "sections",
    label: "Sections only",
    description: "One landscape page per student section.",
  },
  {
    value: "teachers",
    label: "Teachers only",
    description: "One landscape page per instructor.",
  },
  {
    value: "rooms",
    label: "Rooms only",
    description: "One landscape page per scheduled room.",
  },
];

export function ExportPdfModal({
  versionNumber,
  isPublished,
  busy,
  onClose,
  onConfirm,
}: ExportPdfModalProps) {
  const [scope, setScope] = useState<PdfExportScope>("full");

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, onClose]);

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
        style={{ maxWidth: 480 }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-pdf-title"
        data-testid="export-pdf-modal"
      >
        <div className="modal-header">
          <div>
            <h2 id="export-pdf-title" className="card-title" style={{ marginBottom: 4 }}>
              Export PDF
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
            onConfirm(scope);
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
                Pages to include
              </legend>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {SCOPE_OPTIONS.map((opt) => {
                  const selected = scope === opt.value;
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
                        name="pdf-export-scope"
                        value={opt.value}
                        checked={selected}
                        disabled={busy}
                        onChange={() => setScope(opt.value)}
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

            {!isPublished && (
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
                <span>Unpublished versions include a subtle DRAFT stamp on every page.</span>
              </div>
            )}
          </div>

          <div className="modal-footer">
            <button type="button" className="btn btn-sm" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="btn btn-sm btn-primary" disabled={busy}>
              <Download size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>{busy ? "Exporting…" : "Download PDF"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
