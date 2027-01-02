import React, { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, Download } from "lucide-react";
import { ApiError } from "../../api/client";
import {
  approveCycle,
  assignStudent,
  closeCycle,
  downloadNoticeBoard,
  downloadPortalExport,
  downloadUnplacedExport,
  getAllocation,
  getVerificationProgress,
  listUnplaced,
  moveStudent,
  publishCycle,
  reopenCycle,
  swapStudents,
  unassignStudent,
  type AllocationView,
  type ReviewBed,
  type ReviewBlock,
  type ReviewRoom,
  type UnplacedStudent,
} from "../../api/dorm";
import { EmptyState, useDocumentTitle } from "../../components/ui";
import { CycleStatusBadge, Dialog, ErrorAlert, download, errorMessage } from "./common";

const SEX = { M: "Male", F: "Female" } as const;

interface FreeBed {
  id: number;
  label: string;
}

/** Vacant, usable beds in blocks for ``sex``, labelled "M1 · 101 · bed 3". */
function freeBeds(view: AllocationView, sex: "M" | "F"): FreeBed[] {
  const out: FreeBed[] = [];
  for (const block of view.blocks) {
    if (block.sex !== sex) continue;
    for (const room of block.rooms)
      for (const bed of room.beds)
        if (bed.status === "vacant") out.push({ id: bed.id, label: `${block.code} · ${room.code} · bed ${bed.label}` });
  }
  return out;
}

function placedStudents(view: AllocationView) {
  const out: { id: number; label: string; sex: "M" | "F" }[] = [];
  for (const block of view.blocks)
    for (const room of block.rooms)
      for (const bed of room.beds)
        if (bed.student)
          out.push({ id: bed.student.cycle_student_id, sex: bed.student.sex,
                     label: `${bed.student.full_name ?? bed.student.student_id} (${block.code} · ${room.code} · bed ${bed.label})` });
  return out;
}

export function DormReviewPage() {
  const cycleId = Number(useParams().cycleId);
  const qc = useQueryClient();
  const allocation = useQuery({ queryKey: ["dorm", "allocation", cycleId], queryFn: () => getAllocation(cycleId) });
  const unplaced = useQuery({ queryKey: ["dorm", "unplaced", cycleId], queryFn: () => listUnplaced(cycleId) });
  const view = allocation.data;
  const status = view?.cycle.status;
  const progress = useQuery({
    queryKey: ["dorm", "progress", cycleId],
    queryFn: () => getVerificationProgress(cycleId),
    enabled: status === "published" || status === "closed",
  });
  useDocumentTitle(view ? `Review ${view.cycle.name}` : "Allocation review");

  const [blockFilter, setBlockFilter] = useState<string>("all");
  const [openRoom, setOpenRoom] = useState<number | null>(null);
  const [publishConflict, setPublishConflict] = useState<string | null>(null);

  const refresh = () => {
    for (const key of ["allocation", "unplaced", "progress", "cycles"]) qc.invalidateQueries({ queryKey: ["dorm", key] });
  };
  const lifecycle = useMutation({
    mutationFn: async (action: "approve" | "reopen" | "publish" | "publish-close" | "close") => {
      if (action === "approve") return approveCycle(cycleId);
      if (action === "reopen") return reopenCycle(cycleId);
      if (action === "close") return closeCycle(cycleId);
      return publishCycle(cycleId, action === "publish-close");
    },
    onSuccess: () => {
      setPublishConflict(null);
      refresh();
    },
    onError: (err, action) => {
      // The backend's only 409 for publish from an approved cycle is "another cycle is published".
      if (action === "publish" && err instanceof ApiError && err.status === 409 && /is published/.test(err.message)) {
        setPublishConflict(err.message);
      }
    },
  });

  const cancelConflict = () => {
    setPublishConflict(null);
    lifecycle.reset();
  };

  const blocks = useMemo(
    () => (view ? view.blocks.filter((b) => blockFilter === "all" || String(b.id) === blockFilter) : []),
    [view, blockFilter]
  );

  if (allocation.error) return <ErrorAlert error={allocation.error} />;
  if (!view) return <p role="status">Loading allocation…</p>;

  const s = view.summary;
  const editable = status === "generated";
  const exportable = status === "approved" || status === "published";
  const room = openRoom != null ? findRoom(view.blocks, openRoom) : null;

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <Link to="/staff/dorm/cycles" className="btn btn-sm btn-ghost">
            <ArrowLeft size={15} strokeWidth={1.6} aria-hidden="true" /> Cycles
          </Link>
          <h1 className="page-title">{view.cycle.name}</h1>
          <p className="page-subtitle">
            <CycleStatusBadge status={view.cycle.status} /> {s.placed} of {s.students} students placed
          </p>
        </div>
        <div className="row" style={{ flexWrap: "wrap" }}>
          {editable && (
            <button type="button" className="btn btn-primary" disabled={s.violations > 0 || lifecycle.isPending}
                    title={s.violations > 0 ? `Fix the ${s.violations} hard-rule violations first.` : "Lock this allocation"}
                    onClick={() => lifecycle.mutate("approve")}>
              Approve
            </button>
          )}
          {status === "approved" && (
            <>
              <button type="button" className="btn" disabled={lifecycle.isPending} onClick={() => lifecycle.mutate("reopen")}>Reopen</button>
              <button type="button" className="btn btn-primary" disabled={lifecycle.isPending} onClick={() => lifecycle.mutate("publish")}>Publish</button>
            </>
          )}
          {status === "published" && (
            <button type="button" className="btn" disabled={lifecycle.isPending} onClick={() => lifecycle.mutate("close")}>Close cycle</button>
          )}
        </div>
      </div>

      {lifecycle.error && !publishConflict && <ErrorAlert error={lifecycle.error} />}
      {publishConflict && (
        <Dialog title="Another cycle is published" onClose={cancelConflict} busy={lifecycle.isPending}
                footer={<>
                  <button type="button" className="btn btn-sm" onClick={cancelConflict} disabled={lifecycle.isPending}>Cancel</button>
                  <button type="button" className="btn btn-primary btn-sm" disabled={lifecycle.isPending}
                          onClick={() => lifecycle.mutate("publish-close")}>Close it and publish</button>
                </>}>
          <p className="card-desc">{publishConflict}</p>
          <p className="card-desc">Closing makes the old cycle read-only history. Only one cycle can be published.</p>
          {lifecycle.variables === "publish-close" && <ErrorAlert error={lifecycle.error} />}
        </Dialog>
      )}

      <section className="card">
        <p className="summary-line" data-testid="summary-line">
          <strong>{`${s.violations} hard-rule violations · ${s.warnings} warnings · ${s.unplaced} unplaced`}</strong>
        </p>
        {view.cycle.settings_changed_since_run && editable && (
          <div className="alert alert-warning" role="alert">
            <AlertTriangle size={16} strokeWidth={1.5} aria-hidden="true" />
            <div className="alert-body">Settings changed since the last run. Generate again to apply them.</div>
          </div>
        )}
        {view.violations.length > 0 && (
          <div className="alert alert-error" role="alert">
            <div className="alert-body">
              <ul style={{ margin: 0, paddingLeft: 18 }}>{view.violations.map((v, i) => <li key={i}>{v.message}</li>)}</ul>
            </div>
          </div>
        )}
        {view.warnings.length > 0 && (
          <details>
            <summary>{view.warnings.length} warnings</summary>
            <ul>{view.warnings.map((w, i) => <li key={i}>{w.message}</li>)}</ul>
          </details>
        )}
        {exportable && (
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" className="btn btn-sm" onClick={() => download(downloadPortalExport(cycleId), `dorm-portal-${cycleId}.xlsx`)}>
              <Download size={15} strokeWidth={1.6} aria-hidden="true" /> Portal export
            </button>
            <button type="button" className="btn btn-sm" onClick={() => download(downloadUnplacedExport(cycleId), `dorm-unplaced-${cycleId}.xlsx`)}>
              <Download size={15} strokeWidth={1.6} aria-hidden="true" /> Unplaced report
            </button>
            <button type="button" className="btn btn-sm" onClick={() => download(downloadNoticeBoard(cycleId), `dorm-notice-board-${cycleId}.pdf`)}>
              <Download size={15} strokeWidth={1.6} aria-hidden="true" /> Notice board PDF
            </button>
          </div>
        )}
      </section>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">Rooms</h2>
          <div className="field" style={{ margin: 0 }}>
            <label htmlFor="block-filter" className="sr-only">Block</label>
            <select id="block-filter" className="select" value={blockFilter} onChange={(e) => setBlockFilter(e.target.value)}>
              <option value="all">All blocks</option>
              {view.blocks.map((b) => <option key={b.id} value={String(b.id)}>{b.code} ({SEX[b.sex]})</option>)}
            </select>
          </div>
        </div>
        {view.blocks.length === 0 && <EmptyState title="No blocks" description="Import the inventory first." />}
        <div className="table-wrap">
          <table className="data-table data-table-compact">
            <thead>
              <tr>
                <th scope="col">Room</th><th scope="col">Sex</th><th scope="col">Department(s)</th>
                <th scope="col">Batch</th><th scope="col" className="num">Assigned/Capacity</th><th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {blocks.flatMap((b) => b.rooms.map((r) => (
                <tr key={r.id} data-testid={`room-row-${r.id}`} aria-selected={openRoom === r.id}>
                  <td>
                    <button type="button" className="btn btn-sm btn-ghost" aria-label={`Open room ${r.code}`}
                            onClick={() => setOpenRoom(openRoom === r.id ? null : r.id)}>
                      {b.code} · {r.code}
                    </button>
                  </td>
                  <td>{SEX[b.sex]}</td>
                  <td>{r.departments.join(", ") || "—"}</td>
                  <td>{r.batches.join(", ") || "—"}</td>
                  <td className="num">{r.assigned} / {r.capacity}</td>
                  <td>{roomStatus(r, view)}</td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
        {room && <RoomPanel key={room.room.id} cycleId={cycleId} view={view} block={room.block} room={room.room} editable={editable} onChanged={refresh} />}
      </section>

      <UnplacedList cycleId={cycleId} view={view} rows={unplaced.data ?? []} editable={editable} onChanged={refresh} />

      {progress.data && progress.data.length > 0 && (
        <section className="card">
          <div className="card-header"><h2 className="card-title">Proctor checks</h2></div>
          <div className="table-wrap">
            <table className="data-table data-table-compact">
              <thead>
                <tr>
                  <th scope="col">Block</th><th scope="col" className="num">Assigned</th><th scope="col" className="num">Verified</th>
                  <th scope="col" className="num">Absent</th><th scope="col" className="num">Discrepancy</th><th scope="col" className="num">Unchecked</th>
                </tr>
              </thead>
              <tbody>
                {progress.data.map((p) => (
                  <tr key={p.block_id}>
                    <td>{p.code}</td><td className="num">{p.assigned}</td><td className="num">{p.verified}</td>
                    <td className="num">{p.absent}</td><td className="num">{p.discrepancy}</td><td className="num">{p.unchecked}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

function findRoom(blocks: ReviewBlock[], roomId: number) {
  for (const block of blocks) for (const room of block.rooms) if (room.id === roomId) return { block, room };
  return null;
}

function roomStatus(room: ReviewRoom, view: AllocationView): string {
  if (view.violations.some((v) => v.room_id === room.id)) return "Violation";
  if (!room.is_available || room.usable_beds === 0) return "Unavailable";
  if (view.warnings.some((w) => w.room_id === room.id)) return "Warning";
  if (room.assigned === 0) return "Empty";
  return room.assigned >= room.usable_beds ? "Full" : "Has space";
}

type Action = { kind: "move" | "swap"; bed: ReviewBed } | null;

function RoomPanel({ cycleId, view, block, room, editable, onChanged }: {
  cycleId: number; view: AllocationView; block: ReviewBlock; room: ReviewRoom; editable: boolean; onChanged: () => void;
}) {
  const [action, setAction] = useState<Action>(null);
  const [target, setTarget] = useState<string>("");
  const run = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => { setAction(null); setTarget(""); onChanged(); },
  });
  const student = action?.bed.student;
  const choices = action && student
    ? action.kind === "move"
      ? freeBeds(view, student.sex).map((b) => ({ value: String(b.id), label: b.label }))
      : placedStudents(view).filter((p) => p.id !== student.cycle_student_id && p.sex === student.sex)
                            .map((p) => ({ value: String(p.id), label: p.label }))
    : [];
  const nameOf = (bed: ReviewBed) => bed.student?.full_name ?? bed.student?.student_id ?? "";

  return (
    <div className="inset-band stack" data-testid="room-panel">
      <h3 className="card-title">Room {block.code} · {room.code}</h3>
      <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {room.beds.map((bed) => (
          <li key={bed.id} className="row" style={{ flexWrap: "wrap" }}>
            <span className="mono">Bed {bed.label}</span>
            <span className="badge badge-neutral">{bed.status}</span>
            {bed.student ? (
              <>
                <span>{bed.student.student_id} · {bed.student.full_name} · {bed.student.department} · {bed.student.batch}</span>
                {bed.basis === "manual" && <span className="badge badge-primary">manual</span>}
                {bed.verification && bed.verification.result !== "present" && (
                  <span className="badge badge-warning" title={bed.verification.note ?? ""}>{bed.verification.result}</span>
                )}
                {editable && (
                  <>
                    <button type="button" className="btn btn-sm" aria-label={`Move ${nameOf(bed)}`}
                            onClick={() => { setAction({ kind: "move", bed }); setTarget(""); run.reset(); }}>Move</button>
                    <button type="button" className="btn btn-sm" aria-label={`Swap ${nameOf(bed)}`}
                            onClick={() => { setAction({ kind: "swap", bed }); setTarget(""); run.reset(); }}>Swap</button>
                    <button type="button" className="btn btn-sm" aria-label={`Unassign ${nameOf(bed)}`} disabled={run.isPending}
                            onClick={() => run.mutate(() => unassignStudent(cycleId, bed.student!.cycle_student_id))}>Unassign</button>
                  </>
                )}
              </>
            ) : (
              <span>—</span>
            )}
          </li>
        ))}
      </ul>
      {action && student && (
        <form className="row" style={{ flexWrap: "wrap" }} onSubmit={(e) => {
          e.preventDefault();
          if (!target) return;
          const id = Number(target);
          run.mutate(() => action.kind === "move"
            ? moveStudent(cycleId, student.cycle_student_id, id)
            : swapStudents(cycleId, student.cycle_student_id, id));
        }}>
          <label htmlFor="room-action-target">{action.kind === "move" ? "Move to bed" : "Swap with"}</label>
          <select id="room-action-target" className="select" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">Choose…</option>
            {choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </select>
          <button type="submit" className="btn btn-primary btn-sm" disabled={!target || run.isPending}>
            {action.kind === "move" ? "Move" : "Swap"}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => setAction(null)}>Cancel</button>
        </form>
      )}
      {run.error && <div className="alert alert-error" role="alert"><div className="alert-body">{errorMessage(run.error)}</div></div>}
    </div>
  );
}

function UnplacedList({ cycleId, view, rows, editable, onChanged }: {
  cycleId: number; view: AllocationView; rows: UnplacedStudent[]; editable: boolean; onChanged: () => void;
}) {
  const [targets, setTargets] = useState<Record<number, string>>({});
  const assign = useMutation({
    mutationFn: (a: { student: number; bed: number }) => assignStudent(cycleId, a.student, a.bed),
    onSuccess: () => {
      setTargets({});
      onChanged();
    },
  });
  return (
    <section className="card">
      <div className="card-header"><h2 className="card-title">Unplaced students ({rows.length})</h2></div>
      {rows.length === 0 && <p className="card-desc">Everyone has a bed.</p>}
      <ErrorAlert error={assign.error} />
      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="data-table data-table-compact">
            <thead>
              <tr>
                <th scope="col">ID</th><th scope="col">Name</th><th scope="col">Sex</th><th scope="col">Batch</th>
                <th scope="col">Department</th><th scope="col">Reason</th>{editable && <th scope="col">Assign</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((u) => {
                const label = u.full_name ?? u.student_id;
                const options = freeBeds(view, u.sex);
                const chosen = targets[u.cycle_student_id] ?? "";
                const chosenFree = options.some((b) => String(b.id) === chosen);
                return (
                  <tr key={u.cycle_student_id} data-testid={`unplaced-${u.cycle_student_id}`}>
                    <td className="mono">{u.student_id}</td><td>{u.full_name}</td><td>{u.sex}</td><td>{u.batch}</td>
                    <td>{u.department}</td><td>{u.reason}</td>
                    {editable && (
                      <td>
                        <div className="row">
                          <label htmlFor={`assign-${u.cycle_student_id}`} className="sr-only">Bed for {label}</label>
                          <select id={`assign-${u.cycle_student_id}`} className="select"
                                  value={chosenFree ? chosen : ""}
                                  onChange={(e) => setTargets({ ...targets, [u.cycle_student_id]: e.target.value })}>
                            <option value="">Choose a bed…</option>
                            {options.map((b) => <option key={b.id} value={String(b.id)}>{b.label}</option>)}
                          </select>
                          <button type="button" className="btn btn-sm" disabled={!chosenFree || assign.isPending}
                                  onClick={() => assign.mutate({ student: u.cycle_student_id, bed: Number(chosen) })}>
                            Assign
                          </button>
                        </div>
                      </td>
                    )}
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
