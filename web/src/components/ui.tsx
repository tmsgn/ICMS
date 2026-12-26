import React, { useEffect, useId, useRef, useState } from "react";
import { HelpCircle, Upload, FileSpreadsheet, X } from "lucide-react";

export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} — BDU ICMS` : "Bahir Dar University — ICMS";
  }, [title]);
}

export function BrandMark({ size = 30 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      className="brand-mark"
    >
      <rect
        x="0.5"
        y="0.5"
        width="31"
        height="31"
        rx="7.5"
        fill="var(--brand-mark-bg, #0f4360)"
        stroke="var(--brand-mark-ring, rgba(255, 255, 255, 0.2))"
      />
      <path d="M7.5 10.5H24.5" stroke="#f8fafc" strokeWidth="1.75" strokeLinecap="round" />
      <path d="M12.5 10.5V22.5" stroke="#f8fafc" strokeWidth="1.5" strokeOpacity="0.6" />
      <rect x="7.5" y="13.5" width="3" height="2.2" rx="0.75" fill="#f8fafc" fillOpacity="0.78" />
      <rect x="7.5" y="17.6" width="3" height="2.2" rx="0.75" fill="#f8fafc" fillOpacity="0.52" />
      <rect x="15" y="13.5" width="9.5" height="3.6" rx="1.25" fill="#f8fafc" />
      <rect x="15" y="19" width="6.5" height="3.25" rx="1.25" fill="#7ec5ec" />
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
        <HelpCircle size={15} strokeWidth={1.6} aria-hidden="true" />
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
      {icon && (
        <div className="empty-state-icon" aria-hidden="true">
          {icon}
        </div>
      )}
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
  hint = "Excel workbooks (.xlsx) up to 10\u00A0MB",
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
            <FileSpreadsheet
              size={20}
              strokeWidth={1.6}
              className="dropzone-icon-accent"
              aria-hidden="true"
            />
            <div className="dropzone-meta">
              <div className="dropzone-filename">{file.name}</div>
              <div className="dropzone-hint">
                {(file.size / 1024).toFixed(1)} KB — ready to validate on preview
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
              <X size={16} strokeWidth={1.6} aria-hidden="true" />
            </button>
          </div>
        ) : (
          <div className="dropzone-empty">
            <Upload size={20} strokeWidth={1.6} className="dropzone-icon" aria-hidden="true" />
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
