/**
 * Timestamp formatting helpers that always interpret naive ISO-8601 strings
 * from SQLite/FastAPI as UTC and render them in the user's local timezone.
 */

const HAS_TZ_RE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

export function parseUtcIso(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const trimmed = iso.trim();
  if (!trimmed) return null;
  const normalized = HAS_TZ_RE.test(trimmed) ? trimmed : `${trimmed}Z`;
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? null : d;
}

const LOCAL_DATE_TIME_FMT = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

const LOCAL_DATE_FMT = new Intl.DateTimeFormat(undefined, {
  year: "numeric",
  month: "short",
  day: "numeric",
});

export function formatLocalDateTime(iso: string | null | undefined): string {
  const d = parseUtcIso(iso);
  return d ? LOCAL_DATE_TIME_FMT.format(d) : "—";
}

export function formatLocalDate(iso: string | null | undefined): string {
  const d = parseUtcIso(iso);
  return d ? LOCAL_DATE_FMT.format(d) : "";
}

export function formatLocalTime(iso: string | null | undefined): string {
  const d = parseUtcIso(iso);
  return d ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
}
