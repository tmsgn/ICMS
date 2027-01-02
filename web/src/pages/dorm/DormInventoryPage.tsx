import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download } from "lucide-react";
import {
  cancelInventory,
  confirmInventory,
  downloadInventoryTemplate,
  listBlocks,
  previewInventory,
  setBedAvailable,
  setRoomAvailable,
  type Block,
  type ImportPreview,
} from "../../api/dorm";
import { EmptyState, FileDropzone, useDocumentTitle } from "../../components/ui";
import { CountsRibbon, ErrorAlert, PreviewIssues, SuccessAlert, download } from "./common";

const SEX = { M: "Male", F: "Female" } as const;

export function DormInventoryPage() {
  useDocumentTitle("Dorm inventory");
  const qc = useQueryClient();
  const blocks = useQuery({ queryKey: ["dorm", "blocks"], queryFn: listBlocks });
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [allowDelete, setAllowDelete] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [openBlock, setOpenBlock] = useState<number | null>(null);

  const previewM = useMutation({
    mutationFn: (f: File) => previewInventory(f),
    onSuccess: (p) => {
      setPreview(p);
      setSaved(null);
      setAllowDelete(false);
    },
  });
  const confirmM = useMutation({
    mutationFn: () => confirmInventory(preview!.batch_id, allowDelete),
    onSuccess: (res) => {
      const c = res.counts;
      setSaved(`Import saved: ${c.rooms_created ?? 0} rooms added, ${c.rooms_updated ?? 0} updated, ` +
               `${c.beds_created ?? 0} beds added, ${c.beds_removed ?? 0} removed.`);
      setPreview(null);
      setFile(null);
      qc.invalidateQueries({ queryKey: ["dorm", "blocks"] });
    },
  });
  const cancelM = useMutation({
    mutationFn: () => cancelInventory(preview!.batch_id),
    onSuccess: () => setPreview(null),
  });
  const toggle = useMutation({
    mutationFn: (a: { kind: "room" | "bed"; id: number; value: boolean }) =>
      a.kind === "room" ? setRoomAvailable(a.id, a.value) : setBedAvailable(a.id, a.value),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["dorm", "blocks"] }),
  });

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Dorm inventory</h1>
          <p className="page-subtitle">Blocks, rooms and beds. Import the room list from Excel, one row per room.</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => download(downloadInventoryTemplate(), "dorm_inventory_template.xlsx")}>
          <Download size={15} strokeWidth={1.6} aria-hidden="true" /> Template
        </button>
      </div>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">Import rooms</h2>
        </div>
        <p className="card-desc">
          Columns: block_code, block_name, sex, room, floor, capacity, available. Nothing is saved until you confirm.
        </p>
        <FileDropzone id="dorm-inventory-file" label="Inventory workbook" file={file} onFileChange={setFile} />
        <div className="row">
          <button type="button" className="btn btn-primary" disabled={!file || previewM.isPending}
                  onClick={() => file && previewM.mutate(file)}>
            {previewM.isPending ? "Checking…" : "Preview"}
          </button>
        </div>
        <ErrorAlert error={previewM.error} />
        {saved && <SuccessAlert>{saved}</SuccessAlert>}

        {preview && (
          <div className="stack" data-testid="inventory-preview">
            <CountsRibbon items={[
              ["rows", preview.counts.total_rows ?? 0], ["valid", preview.counts.valid_rows ?? 0],
              ["new rooms", preview.counts.new ?? 0], ["changed", preview.counts.updated ?? 0],
              ["skipped", (preview.counts.error_rows ?? 0) + (preview.counts.duplicate_rows ?? 0)],
            ]} />
            <PreviewIssues preview={preview} />
            <label className="check-chip">
              <input type="checkbox" checked={allowDelete} onChange={(e) => setAllowDelete(e.target.checked)} />
              <span>Delete rooms missing from the file (rooms with students are never deleted)</span>
            </label>
            <ErrorAlert error={confirmM.error} />
            <div className="row">
              <button type="button" className="btn btn-primary" disabled={confirmM.isPending || (preview.counts.valid_rows ?? 0) === 0}
                      onClick={() => confirmM.mutate()}>
                {confirmM.isPending ? "Saving…" : "Confirm import"}
              </button>
              <button type="button" className="btn" onClick={() => cancelM.mutate()} disabled={cancelM.isPending}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">Blocks</h2>
        </div>
        <ErrorAlert error={blocks.error ?? toggle.error} />
        {blocks.data && blocks.data.length === 0 && (
          <EmptyState title="No blocks yet" description="Import the inventory workbook to add blocks, rooms and beds." />
        )}
        {blocks.data && blocks.data.length > 0 && (
          <div className="table-wrap">
            <table className="data-table data-table-compact">
              <thead>
                <tr>
                  <th scope="col">Block</th>
                  <th scope="col">Sex</th>
                  <th scope="col" className="num">Rooms</th>
                  <th scope="col" className="num">Usable / total beds</th>
                  <th scope="col">Proctors</th>
                  <th scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {blocks.data.map((b) => (
                  <React.Fragment key={b.id}>
                    <tr data-testid={`block-row-${b.code}`}>
                      <td>
                        <strong className="mono">{b.code}</strong> {b.name !== b.code && <span>{b.name}</span>}
                        {!b.is_active && <span className="badge badge-neutral">inactive</span>}
                      </td>
                      <td>{SEX[b.sex]}</td>
                      <td className="num">{b.rooms.length}</td>
                      <td className="num">{b.beds_usable} / {b.beds_total}</td>
                      <td>
                        {b.proctor_count > 0 ? b.proctor_count : <span className="badge badge-warning">No proctor</span>}
                      </td>
                      <td>
                        <button type="button" className="btn btn-sm" aria-expanded={openBlock === b.id}
                                onClick={() => setOpenBlock(openBlock === b.id ? null : b.id)}>
                          {openBlock === b.id ? "Hide rooms" : "Rooms"}
                        </button>
                      </td>
                    </tr>
                    {openBlock === b.id && (
                      <tr>
                        <td colSpan={6}>
                          <RoomList block={b} busy={toggle.isPending}
                                    onToggle={(kind, id, value) => toggle.mutate({ kind, id, value })} />
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function RoomList({ block, busy, onToggle }: {
  block: Block;
  busy: boolean;
  onToggle: (kind: "room" | "bed", id: number, value: boolean) => void;
}) {
  return (
    <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {block.rooms.map((room) => (
        <li key={room.id}>
          <div className="row">
            <strong>Room {room.code}</strong>
            {room.floor && <span>floor {room.floor}</span>}
            <span>{room.capacity} beds</span>
            <label className="check-chip">
              <input type="checkbox" checked={room.is_available} disabled={busy}
                     onChange={(e) => onToggle("room", room.id, e.target.checked)} />
              <span>Room available</span>
            </label>
          </div>
          <div className="row" style={{ flexWrap: "wrap" }}>
            {room.beds.map((bed) => (
              <label key={bed.id} className="check-chip">
                <input type="checkbox" checked={bed.is_available} disabled={busy}
                       onChange={(e) => onToggle("bed", bed.id, e.target.checked)}
                       aria-label={`Bed ${bed.label} in room ${room.code} available`} />
                <span>Bed {bed.label}</span>
              </label>
            ))}
          </div>
        </li>
      ))}
    </ul>
  );
}
