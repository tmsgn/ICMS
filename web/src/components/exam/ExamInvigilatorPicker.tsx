import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Plus, Search, X } from "lucide-react";

interface ExamInvigilatorPickerProps {
  availableNames: string[];
  selected: string[];
  onChange: (next: string[]) => void;
  maxSuggestions?: number;
}

export function ExamInvigilatorPicker({
  availableNames,
  selected,
  onChange,
  maxSuggestions = 10,
}: ExamInvigilatorPickerProps) {
  const inputId = useId();
  const listId = useId();
  const listRef = useRef<HTMLDivElement | null>(null);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);

  const selectedSet = useMemo(() => new Set(selected), [selected]);

  const { suggestions, totalMatching } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matches = availableNames.filter((name) => {
      if (selectedSet.has(name)) return false;
      if (!q) return true;
      return name.toLowerCase().includes(q);
    });
    return {
      suggestions: matches.slice(0, maxSuggestions),
      totalMatching: matches.length,
    };
  }, [availableNames, selectedSet, query, maxSuggestions]);

  useEffect(() => {
    if (open && listRef.current && typeof listRef.current.scrollIntoView === "function") {
      listRef.current.scrollIntoView({ block: "nearest" });
    }
  }, [open, suggestions.length]);

  useEffect(() => {
    setActiveIndex(-1);
  }, [query, open]);

  const addName = (name: string) => {
    if (!selectedSet.has(name)) {
      onChange([...selected, name]);
    }
    setQuery("");
    setActiveIndex(-1);
  };

  const removeName = (name: string) => {
    onChange(selected.filter((n) => n !== name));
  };

  if (availableNames.length === 0) {
    return (
      <div className="field">
        <label htmlFor={inputId}>Invigilators (optional)</label>
        <p style={{ margin: 0, fontSize: "0.8125rem", color: "var(--text-muted)" }}>
          No invigilators configured yet. Add them under{" "}
          <strong>Days, Slots &amp; Halls</strong> if you want to assign invigilators.
        </p>
      </div>
    );
  }

  return (
    <div className="field" data-testid="exam-invigilator-picker">
      <label htmlFor={inputId}>
        Invigilators (optional) — {selected.length} assigned
      </label>

      {selected.length > 0 && (
        <div className="row" style={{ gap: 6, marginBottom: 4 }} aria-label="Selected invigilators">
          {selected.map((name) => (
            <span
              key={name}
              className="badge badge-primary"
              style={{ display: "inline-flex", alignItems: "center", gap: 4, paddingRight: 4 }}
            >
              <span>{name}</span>
              <button
                type="button"
                aria-label={`Remove invigilator ${name}`}
                onClick={() => removeName(name)}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  border: "none",
                  background: "transparent",
                  color: "inherit",
                  padding: 2,
                  cursor: "pointer",
                  borderRadius: 4,
                }}
              >
                <X size={12} strokeWidth={2} aria-hidden="true" />
              </button>
            </span>
          ))}
        </div>
      )}

      <div>
        <div style={{ position: "relative" }}>
          <Search
            size={14}
            strokeWidth={1.5}
            aria-hidden="true"
            style={{
              position: "absolute",
              left: 10,
              top: "50%",
              transform: "translateY(-50%)",
              color: "var(--text-muted)",
              pointerEvents: "none",
            }}
          />
          <input
            id={inputId}
            type="text"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={open}
            aria-controls={open ? listId : undefined}
            aria-activedescendant={
              open && activeIndex >= 0 && suggestions[activeIndex]
                ? `${listId}-opt-${activeIndex}`
                : undefined
            }
            className="input"
            style={{ paddingLeft: 32 }}
            placeholder={`Search ${availableNames.length} invigilators to add…`}
            value={query}
            onFocus={() => setOpen(true)}
            onBlur={() => {
              // Delay closing so clicks on inline options register cleanly
              window.setTimeout(() => setOpen(false), 150);
            }}
            onChange={(e) => {
              setQuery(e.target.value);
              setOpen(true);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape" && open) {
                e.preventDefault();
                e.stopPropagation();
                setOpen(false);
              } else if (e.key === "ArrowDown") {
                e.preventDefault();
                if (!open) {
                  setOpen(true);
                  setActiveIndex(suggestions.length > 0 ? 0 : -1);
                } else if (suggestions.length > 0) {
                  setActiveIndex((prev) => (prev + 1) % suggestions.length);
                }
              } else if (e.key === "ArrowUp" && open && suggestions.length > 0) {
                e.preventDefault();
                setActiveIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1));
              } else if (e.key === "Enter" && open) {
                if (activeIndex >= 0 && suggestions[activeIndex]) {
                  e.preventDefault();
                  addName(suggestions[activeIndex]);
                } else if (suggestions.length === 1) {
                  e.preventDefault();
                  addName(suggestions[0]);
                }
              }
            }}
          />
        </div>

        {open && (
          <div
            ref={listRef}
            id={listId}
            role="listbox"
            aria-label="Matching invigilators"
            style={{
              marginTop: 6,
              border: "1px solid var(--border)",
              borderRadius: "var(--radius-md)",
              background: "var(--bg-surface)",
              maxHeight: 168,
              overflowY: "auto",
            }}
          >
            {suggestions.length === 0 ? (
              <div style={{ padding: "10px 12px", fontSize: "0.8125rem", color: "var(--text-muted)" }}>
                {query.trim()
                  ? `No unassigned invigilators match "${query.trim()}".`
                  : "All configured invigilators are already assigned."}
              </div>
            ) : (
              <>
                {suggestions.map((name, idx) => {
                  const isActive = idx === activeIndex;
                  return (
                    <button
                      key={name}
                      id={`${listId}-opt-${idx}`}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      onMouseDown={(e) => {
                        e.preventDefault();
                      }}
                      onClick={() => addName(name)}
                      onMouseEnter={() => setActiveIndex(idx)}
                      style={{
                        display: "flex",
                        width: "100%",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        padding: "8px 12px",
                        border: "none",
                        borderBottom: "1px solid var(--border)",
                        background: isActive ? "var(--bg-subtle)" : "transparent",
                        color: "var(--text)",
                        fontFamily: "inherit",
                        fontSize: "0.8125rem",
                        textAlign: "left",
                        cursor: "pointer",
                      }}
                    >
                      <span>{name}</span>
                      <Plus size={13} strokeWidth={1.75} aria-hidden="true" style={{ color: "var(--text-muted)" }} />
                    </button>
                  );
                })}
                {totalMatching > maxSuggestions && (
                  <div
                    style={{
                      padding: "6px 12px",
                      fontSize: "0.75rem",
                      color: "var(--text-muted)",
                      background: "var(--bg-canvas)",
                    }}
                  >
                    Showing {suggestions.length} of {totalMatching} matches — type to narrow results.
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
