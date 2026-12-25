export interface RoomDisplayLike {
  code: string;
  display_name?: string | null;
}

/**
 * Return normalized (trimmed, lowercased) display names shared by 2+ rooms.
 * Blank names and names equal to the room's own code are ignored.
 */
export function getDuplicateRoomDisplayNames(
  rooms: ReadonlyArray<RoomDisplayLike>
): Set<string> {
  const counts = new Map<string, number>();
  for (const room of rooms) {
    const code = (room.code ?? "").trim();
    const name = (room.display_name ?? "").trim();
    if (!name || name.toLowerCase() === code.toLowerCase()) continue;
    const norm = name.toLowerCase();
    counts.set(norm, (counts.get(norm) ?? 0) + 1);
  }
  const duplicates = new Set<string>();
  for (const [norm, count] of counts.entries()) {
    if (count >= 2) duplicates.add(norm);
  }
  return duplicates;
}

/**
 * Format a room's human-readable label, appending `(${code})` only when
 * `displayName` is shared by multiple rooms and does not already include `code`.
 */
export function formatRoomDisplayName(
  code: string,
  displayName: string | null | undefined,
  duplicateDisplayNames: ReadonlySet<string>
): string {
  const cleanCode = (code ?? "").trim();
  const cleanName = (displayName ?? "").trim();
  if (!cleanName || cleanName.toLowerCase() === cleanCode.toLowerCase()) {
    return cleanCode;
  }
  const normName = cleanName.toLowerCase();
  if (
    duplicateDisplayNames.has(normName) &&
    cleanCode &&
    !normName.includes(cleanCode.toLowerCase())
  ) {
    return `${cleanName} (${cleanCode})`;
  }
  return cleanName;
}

/**
 * Build a map from room code -> formatted display name for a list of term rooms.
 */
export function buildRoomDisplayMap(
  rooms: ReadonlyArray<RoomDisplayLike>
): Map<string, string> {
  const duplicates = getDuplicateRoomDisplayNames(rooms);
  const map = new Map<string, string>();
  for (const room of rooms) {
    const cleanCode = (room.code ?? "").trim();
    if (!cleanCode) continue;
    map.set(
      cleanCode,
      formatRoomDisplayName(cleanCode, room.display_name, duplicates)
    );
  }
  return map;
}

/**
 * Resolve a room label coming from an API cell/option payload, preferring:
 * 1) an already-disambiguated `apiDisplayName` that includes `code`,
 * 2) the term's precomputed `roomDisplayMap` entry,
 * 3) `formatRoomDisplayName` using optional `fallbackDuplicates`.
 */
export function resolveRoomDisplayLabel(
  code: string,
  apiDisplayName: string | null | undefined,
  roomDisplayMap?: ReadonlyMap<string, string>,
  fallbackDuplicates?: ReadonlySet<string>
): string {
  const cleanCode = (code ?? "").trim();
  const cleanApi = (apiDisplayName ?? "").trim();
  if (cleanApi && cleanCode && cleanApi.toLowerCase().includes(cleanCode.toLowerCase())) {
    return cleanApi;
  }
  if (cleanCode && roomDisplayMap?.has(cleanCode)) {
    return roomDisplayMap.get(cleanCode)!;
  }
  return formatRoomDisplayName(cleanCode, cleanApi, fallbackDuplicates ?? new Set());
}

/**
 * Format a `<select>` option label combining room code and display name without
 * duplicating the code when the display name already contains or equals it.
 *
 * Examples:
 * - ("NDA-5", "NDA-5") -> "NDA-5"
 * - ("DBL-1", "Database Lab (DBL-1)") -> "Database Lab (DBL-1)"
 * - ("KDU-1", "Korea Dual-Use Lab") -> "KDU-1 — Korea Dual-Use Lab"
 */
export function formatRoomOptionLabel(
  code: string,
  displayName: string | null | undefined
): string {
  const cleanCode = (code ?? "").trim();
  const cleanName = (displayName ?? "").trim();
  if (!cleanName || cleanName.toLowerCase() === cleanCode.toLowerCase()) {
    return cleanCode;
  }
  if (cleanCode && cleanName.toLowerCase().includes(cleanCode.toLowerCase())) {
    return cleanName;
  }
  return `${cleanCode} — ${cleanName}`;
}
