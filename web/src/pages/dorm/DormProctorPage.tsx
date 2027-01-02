import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download } from "lucide-react";
import {
  downloadMyNoticeBoard,
  getMyBlock,
  listMyBlocks,
  verifyBed,
  type ProctorBed,
  type ProctorBlockSummary,
  type VerifyResult,
} from "../../api/dorm";
import { EmptyState, useDocumentTitle } from "../../components/ui";
import { ErrorAlert, download, errorMessage } from "./common";

// Phone-first: everything is one column of full-width cards; buttons wrap and stay large.

export function DormProctorPage() {
  useDocumentTitle("My blocks");
  const mine = useQuery({ queryKey: ["dorm", "proctor", "blocks"], queryFn: listMyBlocks });

  if (mine.error) return <ErrorAlert error={mine.error} />;
  if (!mine.data) return <p role="status">Loading…</p>;
  const { cycle, blocks } = mine.data;

  return (
    <div className="stack" style={{ maxWidth: 760 }}>
      <div className="page-header" style={{ flexWrap: "wrap" }}>
        <div>
          <h1 className="page-title">My blocks</h1>
          {cycle && <p className="page-subtitle">{cycle.name}</p>}
        </div>
        {cycle && (
          <button type="button" className="btn btn-sm" onClick={() => download(downloadMyNoticeBoard(), `dorm-notice-board-${cycle.id}.pdf`)}>
            <Download size={15} strokeWidth={1.6} aria-hidden="true" /> My notice board
          </button>
        )}
      </div>
      {!cycle && (
        <EmptyState title="No published allocation yet." description="When the dorm office publishes the allocation, your blocks appear here." />
      )}
      {cycle && blocks.length === 0 && (
        <EmptyState title="No blocks are assigned to you." description="Ask the dorm office to assign your blocks." />
      )}
      {cycle && blocks.map((b) => <BlockSection key={b.id} summary={b} />)}
    </div>
  );
}

function BlockSection({ summary }: { summary: ProctorBlockSummary }) {
  const block = useQuery({ queryKey: ["dorm", "proctor", "block", summary.id], queryFn: () => getMyBlock(summary.id) });
  return (
    <section className="card" data-testid={`proctor-block-${summary.id}`}>
      <div className="card-header" style={{ flexWrap: "wrap" }}>
        <h2 className="card-title">Block {summary.code}</h2>
        <span className="card-desc" style={{ margin: 0 }}>
          {summary.beds_assigned} assigned · {summary.verified} verified · {summary.absent} absent ·{" "}
          {summary.discrepancy} discrepancy · {summary.unchecked} to check
        </span>
      </div>
      <ErrorAlert error={block.error} />
      {block.data?.rooms.map((room) => (
        <div key={room.id} className="stack" style={{ marginBottom: 16 }}>
          <h3 className="card-title" style={{ fontSize: "1rem" }}>Room {room.code}{room.floor ? ` · floor ${room.floor}` : ""}</h3>
          {room.beds.map((bed) => <BedCard key={bed.id} bed={bed} />)}
        </div>
      ))}
    </section>
  );
}

const STATUS_CLASS: Record<string, string> = {
  verified: "badge-success",
  assigned: "badge-primary",
  vacant: "badge-neutral",
  unavailable: "badge-neutral",
};

function BedCard({ bed }: { bed: ProctorBed }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const record = useMutation({
    mutationFn: (result: VerifyResult) => verifyBed(bed.id, result, note.trim() || null),
    onSuccess: () => {
      setNote("");
      qc.invalidateQueries({ queryKey: ["dorm", "proctor"] });
    },
  });
  const occupied = bed.student != null;
  const flagged = bed.latest && bed.latest.result !== "present" ? bed.latest : null;
  return (
    <div className="inset-band stack" data-testid={`bed-${bed.id}`} style={{ gap: 8 }}>
      <div className="row" style={{ flexWrap: "wrap", justifyContent: "space-between" }}>
        <strong>Bed {bed.label}</strong>
        <span className={`badge ${STATUS_CLASS[bed.status] ?? "badge-neutral"}`}>{bed.status}</span>
      </div>
      {bed.student ? (
        <div>
          <div>{bed.student.full_name}</div>
          <div className="mono">{bed.student.student_id}</div>
          <div>{bed.student.department} · batch {bed.student.batch}</div>
        </div>
      ) : (
        <div className="card-desc" style={{ margin: 0 }}>No student assigned.</div>
      )}
      {flagged && (
        <div className="alert alert-warning" role="note">
          <div className="alert-body">Last check: {flagged.result}{flagged.note ? ` — ${flagged.note}` : ""}</div>
        </div>
      )}
      <label htmlFor={`note-${bed.id}`} className="sr-only">Note for bed {bed.label}</label>
      <textarea id={`note-${bed.id}`} className="input" rows={2} maxLength={500} placeholder="Note (optional)"
                value={note} onChange={(e) => setNote(e.target.value)} />
      <div className="row" style={{ flexWrap: "wrap" }}>
        <button type="button" className="btn btn-primary" disabled={!occupied || record.isPending}
                onClick={() => record.mutate("present")}>Present</button>
        <button type="button" className="btn" disabled={!occupied || record.isPending}
                onClick={() => record.mutate("absent")}>Absent</button>
        <button type="button" className="btn" disabled={record.isPending}
                onClick={() => record.mutate("discrepancy")}>Discrepancy</button>
      </div>
      {record.error && <div className="alert alert-error" role="alert"><div className="alert-body">{errorMessage(record.error)}</div></div>}
    </div>
  );
}
