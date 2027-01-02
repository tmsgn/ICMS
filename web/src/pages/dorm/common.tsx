// Small building blocks shared by the dorm pages (kept inside the module folder).
import React, { useEffect, useId, useRef } from "react";
import { AlertCircle, CheckCircle2, X } from "lucide-react";
import { ApiError } from "../../api/client";
import type { CycleStatus, ImportPreview } from "../../api/dorm";
import { triggerBlobDownload } from "../../utils/download";

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong.";
}

export function ErrorAlert({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div className="alert alert-error" role="alert">
      <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
      <div className="alert-body">{errorMessage(error)}</div>
    </div>
  );
}

export function SuccessAlert({ children }: { children: React.ReactNode }) {
  return (
    <div className="alert alert-success" role="status">
      <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
      <div className="alert-body">{children}</div>
    </div>
  );
}

export function Dialog({
  title,
  onClose,
  children,
  footer,
  busy = false,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
  busy?: boolean;
}) {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    // Move focus into the dialog, and give it back to whatever opened it on close.
    const opener = document.activeElement as HTMLElement | null;
    const first = panelRef.current?.querySelector<HTMLElement>(
      "input, select, textarea, button:not([aria-label='Close dialog']), [href]"
    );
    (first ?? panelRef.current)?.focus();
    return () => opener?.focus?.();
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
      if (e.key === "Tab" && panelRef.current) {
        // keep Tab inside the dialog
        const items = Array.from(panelRef.current.querySelectorAll<HTMLElement>(
          "input, select, textarea, button, [href]")).filter((el) => !el.hasAttribute("disabled"));
        if (items.length === 0) return;
        const [head, tail] = [items[0], items[items.length - 1]];
        if (e.shiftKey && document.activeElement === head) { e.preventDefault(); tail.focus(); }
        else if (!e.shiftKey && document.activeElement === tail) { e.preventDefault(); head.focus(); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);
  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div ref={panelRef} tabIndex={-1} className="modal-panel" style={{ maxWidth: 520 }} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="modal-header">
          <h2 id={titleId} className="card-title">
            {title}
          </h2>
          <button type="button" className="btn-icon" onClick={onClose} disabled={busy} aria-label="Close dialog">
            <X size={16} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  );
}

const STATUS_BADGE: Record<CycleStatus, string> = {
  draft: "badge-neutral",
  generated: "badge-warning",
  approved: "badge-primary",
  published: "badge-success",
  closed: "badge-neutral",
};

export function CycleStatusBadge({ status }: { status: CycleStatus }) {
  return <span className={`badge ${STATUS_BADGE[status]}`}>{status}</span>;
}

export async function download(request: Promise<Blob>, filename: string) {
  triggerBlobDownload(await request, filename);
}

/** The errors and duplicates of an import preview, as one table. */
export function PreviewIssues({ preview }: { preview: ImportPreview }) {
  const rows = [
    ...preview.errors.map((e) => ({ row: e.row, column: e.column, message: e.message })),
    ...preview.duplicates.map((d) => ({ row: d.row, column: "", message: d.message })),
  ].sort((a, b) => a.row - b.row);
  if (rows.length === 0) return <p className="card-desc">No problems found in the file.</p>;
  return (
    <div className="table-wrap">
      <table className="data-table data-table-compact">
        <caption className="sr-only">Rows that will be skipped</caption>
        <thead>
          <tr>
            <th scope="col">Row</th>
            <th scope="col">Column</th>
            <th scope="col">Problem (row is skipped)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${r.row}-${r.column}-${i}`}>
              <td className="num mono">{r.row}</td>
              <td className="mono">{r.column || "—"}</td>
              <td>{r.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CountsRibbon({ items }: { items: [string, number | string][] }) {
  return (
    <div className="summary-ribbon">
      {items.map(([label, value]) => (
        <div className="summary-ribbon-item" key={label}>
          <span className="summary-ribbon-value">{value}</span>
          <span className="summary-ribbon-label">{label}</span>
        </div>
      ))}
    </div>
  );
}
