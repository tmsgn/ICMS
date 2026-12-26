import React, { useEffect, useMemo, useState } from "react";
import { AlertCircle, ArrowLeftRight, CheckCircle2, Info, Move, X } from "lucide-react";
import {
  FeasibleMovesResponse,
  OfficerGridEntry,
  SlotFeasibilityInfo,
  SwapCandidateInfo,
} from "../api/client";
import {
  getDuplicateRoomDisplayNames,
  resolveRoomDisplayLabel,
} from "../utils/roomDisplay";

interface MoveDestinationModalProps {
  entry: OfficerGridEntry;
  feasibility: FeasibleMovesResponse | null;
  loading: boolean;
  error: string | null;
  busy: boolean;
  roomDisplayMap?: ReadonlyMap<string, string>;
  onClose: () => void;
  onConfirmMove: (slot: SlotFeasibilityInfo, roomCode: string) => void;
  onConfirmSwap: (candidate: SwapCandidateInfo) => void;
}

function qualityBadgeTone(text: string): string {
  if (text.startsWith("+")) return "badge-warning";
  if (text.startsWith("-") || text === "Home room") return "badge-success";
  if (text === "Non-home room") return "badge-warning";
  return "badge-neutral";
}

export function MoveDestinationModal({
  entry,
  feasibility,
  loading,
  error,
  busy,
  roomDisplayMap,
  onClose,
  onConfirmMove,
  onConfirmSwap,
}: MoveDestinationModalProps) {
  const [chosenRooms, setChosenRooms] = useState<Record<string, string>>({});

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  // Deduplicate lab-pair slots pointing to the same (day, primary_start_block, partner_start_block)
  const validDestinations = useMemo(() => {
    if (!feasibility || feasibility.locked) return [];
    const seen = new Set<string>();
    const out: SlotFeasibilityInfo[] = [];
    for (const slot of feasibility.slots) {
      if (!slot.valid || slot.valid_rooms.length === 0) continue;
      if (slot.is_current && slot.valid_rooms.length <= 1) continue;
      const key = `${slot.day}:${slot.primary_start_block}:${slot.partner_start_block ?? ""}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(slot);
    }
    return out;
  }, [feasibility]);

  // Collect unique valid swap candidates across slots
  const swapOptions = useMemo(() => {
    if (!feasibility || feasibility.locked) return [];
    const seen = new Set<string>();
    const out: SwapCandidateInfo[] = [];
    for (const slot of feasibility.slots) {
      for (const sc of slot.swap_candidates) {
        const key = `${sc.session_code}:${sc.occurrence}`;
        if (seen.has(key)) continue;
        seen.add(key);
        out.push(sc);
      }
    }
    return out;
  }, [feasibility]);

  const slotKey = (s: SlotFeasibilityInfo) =>
    `${s.day}:${s.primary_start_block}:${s.partner_start_block ?? ""}`;

  const getSelectedRoom = (slot: SlotFeasibilityInfo): string => {
    const k = slotKey(slot);
    const saved = chosenRooms[k];
    if (saved && slot.valid_rooms.some((r) => r.room_code === saved)) {
      return saved;
    }
    // If staying in current slot, default to first non-current room so changing room is 1 click
    if (slot.is_current) {
      const alt = slot.valid_rooms.find((r) => !r.is_current_room);
      if (alt) return alt.room_code;
    }
    return slot.valid_rooms[0]?.room_code ?? "";
  };

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="modal-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="move-picker-title"
        data-testid="move-picker-modal"
      >
        <div className="modal-header">
          <div style={{ minWidth: 0 }}>
            <h2 id="move-picker-title" className="card-title" style={{ marginBottom: 4 }}>
              Move {entry.course_name}
            </h2>
            <div style={{ fontSize: "0.875rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
              {[
                entry.session_type,
                entry.group,
                entry.sections.join(", "),
                `Currently ${entry.day_name} ${entry.start_label || ""} (${resolveRoomDisplayLabel(
                  entry.room,
                  entry.room_display,
                  roomDisplayMap
                )})`,
              ]
                .filter(Boolean)
                .join(" · ")}
            </div>
          </div>
          <button
            type="button"
            className="btn-icon"
            aria-label="Close destination picker"
            onClick={onClose}
          >
            <X size={16} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>

        <div className="modal-body">
          {feasibility?.unit_description && (
            <div className="alert alert-info" style={{ marginBottom: 0 }}>
              <Info size={16} strokeWidth={1.5} aria-hidden="true" />
              <div className="alert-body">
                <strong>{feasibility.unit_description}</strong>
              </div>
            </div>
          )}

          {loading && (
            <p style={{ color: "var(--text-muted)", margin: 0 }} role="status">
              Checking valid destinations and room availability…
            </p>
          )}

          {error && (
            <div className="alert alert-error" role="alert" style={{ marginBottom: 0 }}>
              <AlertCircle size={16} aria-hidden="true" />
              <div className="alert-body">{error}</div>
            </div>
          )}

          {!loading && feasibility?.locked && (
            <div className="alert alert-warning" role="status" style={{ marginBottom: 0 }}>
              <AlertCircle size={16} aria-hidden="true" />
              <div className="alert-body">{feasibility.lock_reason}</div>
            </div>
          )}

          {!loading && feasibility && !feasibility.locked && (
            <>
              <div>
                <h3 style={{ margin: "0 0 10px", fontSize: "0.9375rem", fontWeight: 600, color: "var(--text)" }}>
                  Valid Destinations ({validDestinations.length})
                </h3>
                {validDestinations.length === 0 ? (
                  <div className="alert alert-warning" style={{ marginBottom: 0 }}>
                    <AlertCircle size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
                    <div className="alert-body">
                      <strong>No valid direct destination available for this session.</strong>
                      {feasibility.blocking_summary.length > 0 && (
                        <div style={{ marginTop: 8, display: "flex", flexWrap: "wrap", gap: 6 }}>
                          {feasibility.blocking_summary.map((b) => (
                            <span key={b.kind} className="badge badge-danger">
                              {b.rule_label} ({b.count})
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="stack" style={{ gap: 8 }}>
                    {validDestinations.map((slot) => {
                      const k = slotKey(slot);
                      const selectedRoom = getSelectedRoom(slot);
                      const roomObj =
                        slot.valid_rooms.find((r) => r.room_code === selectedRoom) ??
                        slot.valid_rooms[0];

                      const slotRoomDupes = getDuplicateRoomDisplayNames(
                        slot.valid_rooms.map((vr) => ({
                          code: vr.room_code,
                          display_name: vr.room_display,
                        }))
                      );
                      return (
                        <div key={k} className="picker-slot-row" data-testid={`picker-slot-${slot.day}-${slot.primary_start_block}`}>
                          <div style={{ minWidth: 0 }}>
                            <div style={{ fontWeight: 600, fontSize: "0.9375rem", color: "var(--text)" }}>
                              {slot.day_name} · <span className="mono">{slot.time_label}</span>
                              {slot.is_current && (
                                <span
                                  className="badge badge-neutral"
                                  style={{ marginLeft: 6 }}
                                >
                                  Current slot
                                </span>
                              )}
                            </div>
                            <div
                              style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: 5,
                                marginTop: 6,
                              }}
                            >
                              {(roomObj?.quality_delta.summary ?? []).map((item, i) => (
                                <span
                                  key={i}
                                  className={`badge ${qualityBadgeTone(item)}`}
                                >
                                  {item}
                                </span>
                              ))}
                            </div>
                          </div>

                          <div style={{ minWidth: 0 }}>
                            <label htmlFor={`picker-room-${k}`} className="sr-only">
                              Room for {slot.day_name} {slot.time_label}
                            </label>
                            <select
                              id={`picker-room-${k}`}
                              className="select"
                              style={{ width: "100%", height: 36, fontSize: "0.875rem", padding: "0 10px" }}
                              value={selectedRoom}
                              onChange={(e) =>
                                setChosenRooms((prev) => ({ ...prev, [k]: e.target.value }))
                              }
                            >
                              {slot.valid_rooms.map((vr) => (
                                <option key={vr.room_code} value={vr.room_code}>
                                  {resolveRoomDisplayLabel(
                                    vr.room_code,
                                    vr.room_display,
                                    roomDisplayMap,
                                    slotRoomDupes
                                  )}
                                  {vr.is_home_room ? " (Home)" : ""}
                                  {vr.is_current_room ? " (Current)" : ""}
                                </option>
                              ))}
                            </select>
                          </div>

                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={busy || !selectedRoom}
                            onClick={() => onConfirmMove(slot, selectedRoom)}
                          >
                            <Move size={14} strokeWidth={1.5} aria-hidden="true" />
                            <span>Move here</span>
                          </button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {swapOptions.length > 0 && (
                <>
                  <hr className="card-divider" style={{ margin: "2px 0" }} />
                  <div>
                    <h3 style={{ margin: "0 0 10px", fontSize: "0.9375rem", fontWeight: 600, color: "var(--text)" }}>
                      Valid Swaps ({swapOptions.length})
                    </h3>
                    <div className="stack" style={{ gap: 8 }}>
                      {swapOptions.map((sc) => (
                        <div
                          key={`${sc.session_code}:${sc.occurrence}`}
                          className="picker-slot-row"
                          style={{
                            display: "flex",
                            flexWrap: "wrap",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: 12,
                          }}
                          data-testid={`picker-swap-${sc.session_code}`}
                        >
                          <div style={{ minWidth: 0, flex: "1 1 220px" }}>
                            <div style={{ fontWeight: 600, fontSize: "0.9375rem", color: "var(--text)" }}>
                              Swap with {sc.course_name || sc.session_code}
                              {sc.session_type ? ` (${sc.session_type})` : ""}
                            </div>
                            <div style={{ fontSize: "0.8125rem", color: "var(--text-secondary)", marginTop: 2 }}>
                              {[
                                sc.sections?.join(", "),
                                sc.day_name && sc.time_label
                                  ? `${sc.day_name}, ${sc.time_label}`
                                  : null,
                                resolveRoomDisplayLabel(
                                  sc.room_code,
                                  sc.room_display,
                                  roomDisplayMap
                                ),
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </div>
                            <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginTop: 6 }}>
                              {sc.quality_delta.summary.map((item, i) => (
                                <span key={i} className={`badge ${qualityBadgeTone(item)}`}>
                                  {item}
                                </span>
                              ))}
                            </div>
                          </div>

                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={busy}
                            onClick={() => onConfirmSwap(sc)}
                          >
                            <ArrowLeftRight size={14} strokeWidth={1.5} aria-hidden="true" />
                            <span>Swap</span>
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )}

              {validDestinations.length > 0 && feasibility.blocking_summary.length > 0 && (
                <div className="inset-band" style={{ fontSize: "0.8125rem", color: "var(--text-secondary)" }}>
                  <CheckCircle2
                    size={14}
                    aria-hidden="true"
                    style={{ verticalAlign: "middle", marginRight: 6, color: "var(--success)" }}
                  />
                  Other slots are blocked by:{" "}
                  {feasibility.blocking_summary
                    .slice(0, 4)
                    .map((b) => `${b.rule_label} (${b.count})`)
                    .join(", ")}
                  .
                </div>
              )}
            </>
          )}
        </div>

        <div className="modal-footer">
          <button type="button" className="btn btn-sm" onClick={onClose}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
