import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Building2, CheckCircle2, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { api, ApiError, TermRoom } from "../../api/client";
import { EmptyState } from "../ui";

interface ExamHallsPanelProps {
  termId: number;
}

const ROOM_TYPES = [
  { value: "lecture_hall", label: "Lecture Hall" },
  { value: "classroom", label: "Classroom" },
  { value: "auditorium", label: "Auditorium" },
  { value: "lab", label: "Lab" },
];

export function formatRoomTypeLabel(raw: string): string {
  if (!raw) return "—";
  const match = ROOM_TYPES.find((t) => t.value === raw);
  if (match) return match.label;
  return raw
    .trim()
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function ExamHallsPanel({ termId }: ExamHallsPanelProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [code, setCode] = useState("");
  const [building, setBuilding] = useState("");
  const [capacity, setCapacity] = useState("60");
  const [roomType, setRoomType] = useState("lecture_hall");
  const [displayName, setDisplayName] = useState("");
  const [editingCode, setEditingCode] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  const roomsQuery = useQuery({
    queryKey: ["timetable", "rooms", termId],
    queryFn: () => api.listTermRooms(termId),
    enabled: Boolean(termId),
  });

  const upsertMutation = useMutation({
    mutationFn: () =>
      api.upsertTermRoom(termId, {
        code: code.trim(),
        building: building.trim(),
        capacity: Number(capacity),
        room_type: roomType,
        display_name: displayName.trim() || undefined,
      }),
    onSuccess: (room) => {
      setFeedback({
        kind: "success",
        text: `${editingCode ? "Updated" : "Saved"} hall ${room.code} (${room.capacity} seats).`,
      });
      setCode("");
      setBuilding("");
      setCapacity("60");
      setRoomType("lecture_hall");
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
  const filteredRooms = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return rooms;
    return rooms.filter(
      (r) =>
        r.code.toLowerCase().includes(q) ||
        r.building.toLowerCase().includes(q) ||
        r.display_name.toLowerCase().includes(q) ||
        r.room_type.toLowerCase().includes(q) ||
        formatRoomTypeLabel(r.room_type).toLowerCase().includes(q)
    );
  }, [rooms, search]);

  const handleEdit = (room: TermRoom) => {
    setEditingCode(room.code);
    setCode(room.code);
    setBuilding(room.building || "");
    setCapacity(String(room.capacity));
    setRoomType(room.room_type || "lecture_hall");
    setDisplayName(room.display_name || "");
    setFeedback(null);
  };

  const handleCancelEdit = () => {
    setEditingCode(null);
    setCode("");
    setBuilding("");
    setCapacity("60");
    setRoomType("lecture_hall");
    setDisplayName("");
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cap = Number(capacity);
    if (!code.trim()) {
      setFeedback({ kind: "error", text: "Hall code is required." });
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
            Manage rooms available for exam scheduling on this term. Updating an existing code adjusts its capacity and details.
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
          style={{ gridTemplateColumns: "minmax(120px, 1fr) minmax(120px, 1fr) minmax(90px, 0.7fr) minmax(140px, 1fr) auto" }}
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
            <select
              id="hall-type"
              className="select"
              value={roomType}
              onChange={(e) => setRoomType(e.target.value)}
            >
              {ROOM_TYPES.map((rt) => (
                <option key={rt.value} value={rt.value}>
                  {rt.label}
                </option>
              ))}
            </select>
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
                <th>Type</th>
                <th className="num">Capacity</th>
                <th style={{ width: 120 }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredRooms.map((room) => (
                <tr key={room.id}>
                  <td className="mono" style={{ fontWeight: 500 }}>
                    {room.code}
                    {room.display_name && room.display_name !== room.code && (
                      <div style={{ fontSize: "0.75rem", fontFamily: "var(--font-sans)", color: "var(--text-muted)" }}>
                        {room.display_name}
                      </div>
                    )}
                  </td>
                  <td>{room.building || "—"}</td>
                  <td>
                    <span className="badge badge-neutral">
                      {formatRoomTypeLabel(room.room_type)}
                    </span>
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
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
