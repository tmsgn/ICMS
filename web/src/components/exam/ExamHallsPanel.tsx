import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Building2, CheckCircle2, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { api, ApiError, TermRoom } from "../../api/client";
import { buildRoomDisplayMap } from "../../utils/roomDisplay";
import { EmptyState } from "../ui";

interface ExamHallsPanelProps {
  termId: number;
}

const ROOM_TYPE_SUGGESTIONS = [
  "lecture_hall",
  "classroom",
  "auditorium",
  "lab",
  "computer_lab",
  "drawing_room",
  "workshop",
];

function normalizeRoomTypeToken(raw: string): string {
  return raw
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "_");
}

function uniqueRoomTypes(primary: string, extras: string[]): string[] {
  const result: string[] = [];
  const seen = new Set<string>();
  for (const raw of [primary, ...extras]) {
    const clean = raw.trim();
    if (!clean) continue;
    const key = clean.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(clean);
  }
  return result;
}

function effectiveRoomTypes(room: TermRoom): string[] {
  return uniqueRoomTypes(room.room_type, room.room_types ?? []);
}

export function formatRoomTypeLabel(raw: string): string {
  if (!raw) return "—";
  return raw
    .trim()
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function ExamHallsPanel({ termId }: ExamHallsPanelProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [code, setCode] = useState("");
  const [building, setBuilding] = useState("");
  const [capacity, setCapacity] = useState("60");
  const [roomType, setRoomType] = useState("lecture_hall");
  const [extraTypesInput, setExtraTypesInput] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [editingCode, setEditingCode] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  const roomsQuery = useQuery({
    queryKey: ["timetable", "rooms", termId],
    queryFn: () => api.listTermRooms(termId),
    enabled: Boolean(termId),
  });

  const parsedExtraTypes = useMemo(() => {
    return extraTypesInput
      .split(",")
      .map((part) => normalizeRoomTypeToken(part))
      .filter(Boolean);
  }, [extraTypesInput]);

  const previewRoomTypes = useMemo(() => {
    const primary = normalizeRoomTypeToken(roomType);
    return uniqueRoomTypes(primary, parsedExtraTypes);
  }, [roomType, parsedExtraTypes]);

  const roomTypeSuggestions = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    const existing = (roomsQuery.data ?? []).flatMap((r) => effectiveRoomTypes(r));
    for (const raw of [...ROOM_TYPE_SUGGESTIONS, ...existing]) {
      const clean = raw.trim();
      if (!clean) continue;
      const key = clean.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      list.push(clean);
    }
    return list;
  }, [roomsQuery.data]);

  const upsertMutation = useMutation({
    mutationFn: () => {
      const primary = normalizeRoomTypeToken(roomType);
      const allTypes = uniqueRoomTypes(primary, parsedExtraTypes);
      return api.upsertTermRoom(termId, {
        code: code.trim(),
        building: building.trim(),
        capacity: Number(capacity),
        room_type: primary,
        room_types: allTypes,
        display_name: displayName.trim() || undefined,
      });
    },
    onSuccess: (room) => {
      setFeedback({
        kind: "success",
        text: `${editingCode ? "Updated" : "Saved"} hall ${room.code} (${room.capacity} seats).`,
      });
      setCode("");
      setBuilding("");
      setCapacity("60");
      setRoomType("lecture_hall");
      setExtraTypesInput("");
      setDisplayName("");
      setEditingCode(null);
      queryClient.invalidateQueries({ queryKey: ["timetable", "rooms", termId] });
    },
    onError: (err) => {
      setFeedback({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Could not save exam hall.",
      });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (roomId: number) => api.deleteTermRoom(termId, roomId),
    onSuccess: () => {
      setFeedback({ kind: "success", text: "Exam hall removed." });
      queryClient.invalidateQueries({ queryKey: ["timetable", "rooms", termId] });
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) {
        setFeedback({
          kind: "error",
          text: err.message || "Cannot delete this hall because it is used by a saved schedule placement.",
        });
      } else {
        setFeedback({
          kind: "error",
          text: err instanceof ApiError ? err.message : "Could not delete exam hall.",
        });
      }
    },
  });

  const rooms = roomsQuery.data ?? [];
  const roomDisplayMap = useMemo(() => buildRoomDisplayMap(rooms), [rooms]);
  const filteredRooms = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return rooms;
    return rooms.filter((r) => {
      const types = effectiveRoomTypes(r);
      const formattedName = (roomDisplayMap.get(r.code) ?? "").toLowerCase();
      return (
        r.code.toLowerCase().includes(q) ||
        r.building.toLowerCase().includes(q) ||
        r.display_name.toLowerCase().includes(q) ||
        formattedName.includes(q) ||
        types.some(
          (t) =>
            t.toLowerCase().includes(q) ||
            formatRoomTypeLabel(t).toLowerCase().includes(q)
        )
      );
    });
  }, [rooms, roomDisplayMap, search]);

  const handleEdit = (room: TermRoom) => {
    const primary = room.room_type || "lecture_hall";
    const extras = effectiveRoomTypes(room).filter(
      (t) => t.toLowerCase() !== primary.toLowerCase()
    );
    setEditingCode(room.code);
    setCode(room.code);
    setBuilding(room.building || "");
    setCapacity(String(room.capacity));
    setRoomType(primary);
    setExtraTypesInput(extras.join(", "));
    setDisplayName(room.display_name || "");
    setFeedback(null);
  };

  const handleCancelEdit = () => {
    setEditingCode(null);
    setCode("");
    setBuilding("");
    setCapacity("60");
    setRoomType("lecture_hall");
    setExtraTypesInput("");
    setDisplayName("");
  };

  const handleRemoveExtraType = (typeToRemove: string) => {
    const remaining = parsedExtraTypes.filter(
      (t) => t.toLowerCase() !== typeToRemove.toLowerCase()
    );
    setExtraTypesInput(remaining.join(", "));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cap = Number(capacity);
    if (!code.trim()) {
      setFeedback({ kind: "error", text: "Hall code is required." });
      return;
    }
    if (!normalizeRoomTypeToken(roomType)) {
      setFeedback({ kind: "error", text: "Primary room type is required." });
      return;
    }
    if (!Number.isFinite(cap) || cap < 1) {
      setFeedback({ kind: "error", text: "Capacity must be at least 1 seat." });
      return;
    }
    upsertMutation.mutate();
  };

  return (
    <section className="card" aria-labelledby="exam-halls-heading" data-testid="exam-halls-panel">
      <div className="card-header">
        <div>
          <h2 id="exam-halls-heading" className="card-title">
            Exam Halls &amp; Rooms ({rooms.length})
          </h2>
          <p className="card-desc">
            Manage rooms available for scheduling on this term. Enter any custom room type and optional additional types for multi-purpose rooms.
          </p>
        </div>
      </div>

      {feedback && (
        <div
          className={`alert ${feedback.kind === "success" ? "alert-success" : "alert-error"}`}
          role={feedback.kind === "error" ? "alert" : "status"}
          data-testid="exam-halls-feedback"
        >
          {feedback.kind === "success" ? (
            <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          )}
          <div className="alert-body">{feedback.text}</div>
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        style={{
          padding: 14,
          borderRadius: "var(--radius-md)",
          border: "1px solid var(--border)",
          background: "var(--bg-canvas)",
          marginBottom: 16,
        }}
      >
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
          <strong style={{ fontSize: "0.8125rem" }}>
            {editingCode ? `Update Hall (${editingCode})` : "Add or Update Hall"}
          </strong>
          {editingCode && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={handleCancelEdit}>
              <X size={13} strokeWidth={1.5} aria-hidden="true" />
              Cancel Edit
            </button>
          )}
        </div>
        <div
          className="form-grid"
          style={{ gridTemplateColumns: "minmax(120px, 1fr) minmax(120px, 1fr) minmax(90px, 0.7fr) minmax(160px, 1.2fr) auto" }}
        >
          <div className="field">
            <label htmlFor="hall-code">Hall Code</label>
            <input
              id="hall-code"
              className="input mono"
              placeholder="e.g. HALL-1A"
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="hall-building">Building</label>
            <input
              id="hall-building"
              className="input"
              placeholder="e.g. Block 21"
              value={building}
              onChange={(e) => setBuilding(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="hall-capacity">Capacity</label>
            <input
              id="hall-capacity"
              type="number"
              min={1}
              className="input mono"
              value={capacity}
              onChange={(e) => setCapacity(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="hall-type">Room Type</label>
            <input
              id="hall-type"
              type="text"
              list="hall-type-suggestions"
              className="input"
              autoComplete="off"
              placeholder="e.g. lecture_hall or custom lab"
              value={roomType}
              onChange={(e) => setRoomType(e.target.value)}
            />
            <datalist id="hall-type-suggestions">
              {roomTypeSuggestions.map((rt) => (
                <option key={rt} value={rt} />
              ))}
            </datalist>
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={upsertMutation.isPending}
          >
            <Plus size={15} strokeWidth={1.5} aria-hidden="true" />
            <span>{editingCode ? "Update Hall" : "Add Hall"}</span>
          </button>
        </div>

        <div className="field" style={{ marginTop: 10 }}>
          <label htmlFor="hall-extra-types">Additional Room Types (optional, comma-separated)</label>
          <input
            id="hall-extra-types"
            type="text"
            className="input"
            autoComplete="off"
            placeholder="e.g. thermodynamics_lab, tutorial_room"
            aria-describedby="hall-extra-types-help"
            value={extraTypesInput}
            onChange={(e) => setExtraTypesInput(e.target.value)}
          />
          <span
            id="hall-extra-types-help"
            style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}
          >
            Multi-type rooms can serve any of their listed room types during scheduling.
          </span>
          {previewRoomTypes.length > 0 && (
            <div
              className="row"
              style={{ gap: 6, flexWrap: "wrap", marginTop: 6 }}
              data-testid="room-types-preview"
            >
              {previewRoomTypes.map((t, idx) => (
                <span key={t.toLowerCase()} className="badge badge-neutral" style={{ gap: 4 }}>
                  <span>{formatRoomTypeLabel(t)}</span>
                  {idx > 0 && (
                    <button
                      type="button"
                      className="btn-icon"
                      style={{ width: 16, height: 16, padding: 0, border: "none" }}
                      aria-label={`Remove room type ${formatRoomTypeLabel(t)}`}
                      onClick={() => handleRemoveExtraType(t)}
                    >
                      <X size={11} strokeWidth={2} aria-hidden="true" />
                    </button>
                  )}
                </span>
              ))}
            </div>
          )}
        </div>
      </form>

      <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
        <div className="field" style={{ flex: "1 1 240px", maxWidth: 360 }}>
          <label htmlFor="hall-search" className="sr-only">
            Search halls
          </label>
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
              id="hall-search"
              type="search"
              className="input"
              style={{ paddingLeft: 32 }}
              placeholder="Search halls by code, building, or type…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>
      </div>

      {roomsQuery.isLoading ? (
        <p style={{ color: "var(--text-muted)", fontSize: "0.875rem" }}>Loading rooms…</p>
      ) : roomsQuery.isError ? (
        <div className="alert alert-error" role="alert">
          <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" />
          <div className="alert-body">
            {roomsQuery.error instanceof ApiError
              ? roomsQuery.error.message
              : "Could not load rooms for this term."}
          </div>
        </div>
      ) : filteredRooms.length === 0 ? (
        <EmptyState
          icon={<Building2 size={18} strokeWidth={1.5} />}
          title={rooms.length === 0 ? "No halls configured yet" : "No matching halls"}
          description={
            rooms.length === 0
              ? "Add an exam hall above or import a class timetable workbook containing rooms."
              : "Try a different search term."
          }
        />
      ) : (
        <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Code</th>
                <th>Building</th>
                <th>Type(s)</th>
                <th className="num">Capacity</th>
                <th style={{ width: 120 }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredRooms.map((room) => {
                const allTypes = effectiveRoomTypes(room);
                const formattedName = roomDisplayMap.get(room.code) ?? room.code;
                return (
                  <tr key={room.id}>
                    <td className="mono" style={{ fontWeight: 500 }}>
                      {room.code}
                      {formattedName &&
                        formattedName.toLowerCase() !== room.code.toLowerCase() && (
                          <div
                            style={{
                              fontSize: "0.75rem",
                              fontFamily: "var(--font-sans)",
                              color: "var(--text-muted)",
                            }}
                          >
                            {formattedName}
                          </div>
                        )}
                    </td>
                    <td>{room.building || "—"}</td>
                    <td>
                      <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
                        {allTypes.map((rt) => (
                          <span key={rt} className="badge badge-neutral">
                            {formatRoomTypeLabel(rt)}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="num mono">{room.capacity}</td>
                    <td>
                      <div className="row" style={{ gap: 4 }}>
                        <button
                          type="button"
                          className="btn-icon"
                          aria-label={`Edit hall ${room.code}`}
                          onClick={() => handleEdit(room)}
                        >
                          <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          className="btn-icon"
                          aria-label={`Delete hall ${room.code}`}
                          disabled={deleteMutation.isPending}
                          onClick={() => deleteMutation.mutate(room.id)}
                        >
                          <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
