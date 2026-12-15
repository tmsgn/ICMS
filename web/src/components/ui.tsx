import React, { useEffect, useId, useRef, useState } from "react";
import { HelpCircle, Upload, FileSpreadsheet, X } from "lucide-react";

export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} — BDU ICMS` : "Bahir Dar University — ICMS";
  }, [title]);
}

export function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      style={{ flexShrink: 0 }}
    >
      <rect width="32" height="32" rx="7" fill="var(--brand)" />
      <rect x="6" y="7" width="20" height="4" rx="1.5" fill="#e2e8f0" />
      <rect x="6" y="13.5" width="8.5" height="4.5" rx="1" fill="#60b4eb" />
      <rect x="17.5" y="13.5" width="8.5" height="4.5" rx="1" fill="#cbd5e1" />
      <rect x="6" y="20.5" width="8.5" height="4.5" rx="1" fill="#cbd5e1" />
      <rect x="17.5" y="20.5" width="8.5" height="4.5" rx="1" fill="#4ade80" />
    </svg>
  );
}

export function HelpTip({ label, text }: { label: string; text: string }) {
  const [open, setOpen] = useState(false);
  const tipId = useId();
  return (
    <span
      className="help-tip"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        className="help-tip-btn"
        aria-label={`Explain ${label}`}
        aria-describedby={open ? tipId : undefined}
        onClick={() => setOpen((v) => !v)}
        onBlur={() => setOpen(false)}
      >
        <HelpCircle size={13} strokeWidth={1.9} />
      </button>
      {open && (
        <span id={tipId} role="tooltip" className="help-tip-popover">
          {text}
        </span>
      )}
    </span>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  testId,
}: {
  icon?: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
  testId?: string;
}) {
  return (
    <div className="empty-state" data-testid={testId}>
      {icon && <div className="empty-state-icon">{icon}</div>}
      <h3 className="empty-state-title">{title}</h3>
      <p className="empty-state-desc">{description}</p>
      {action && <div className="empty-state-action">{action}</div>}
    </div>
  );
}

export function FileDropzone({
  id,
  label,
  accept = ".xlsx",
  file,
  onFileChange,
  hint = "Excel workbooks (.xlsx) up to 10 MB",
}: {
  id: string;
  label: string;
  accept?: string;
  file: File | null;
  onFileChange: (file: File | null) => void;
  hint?: string;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const dropped = e.dataTransfer.files?.[0] ?? null;
    if (dropped) onFileChange(dropped);
  };

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div
        className={`dropzone ${dragging ? "dropzone-active" : ""} ${file ? "dropzone-filled" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        onClick={() => inputRef.current?.click()}
      >
        <input
          ref={inputRef}
          id={id}
          type="file"
          accept={accept}
          className="sr-only"
          onChange={(e) => onFileChange(e.target.files?.[0] ?? null)}
        />
        {file ? (
          <div className="dropzone-selected" onClick={(e) => e.stopPropagation()}>
            <FileSpreadsheet size={20} strokeWidth={1.75} className="dropzone-icon-accent" />
            <div className="dropzone-meta">
              <div className="dropzone-filename">{file.name}</div>
              <div className="dropzone-hint">
                {(file.size / 1024).toFixed(1)} KB — click Upload &amp; Preview to validate
              </div>
            </div>
            <button
              type="button"
              className="btn-icon"
              aria-label="Remove selected file"
              onClick={() => {
                onFileChange(null);
                if (inputRef.current) inputRef.current.value = "";
              }}
            >
              <X size={15} />
            </button>
          </div>
        ) : (
          <div className="dropzone-empty">
            <Upload size={20} strokeWidth={1.75} className="dropzone-icon" />
            <div className="dropzone-meta">
              <div className="dropzone-prompt">
                <strong>Choose a workbook</strong> or drag and drop here
              </div>
              <div className="dropzone-hint">{hint}</div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
