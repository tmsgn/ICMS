import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Pencil, UserPlus } from "lucide-react";
import {
  createProctor,
  deactivateProctor,
  listBlocks,
  listProctors,
  reactivateProctor,
  resetProctorPassword,
  updateProctor,
  type Block,
  type Proctor,
} from "../../api/dorm";
import { EmptyState, useDocumentTitle } from "../../components/ui";
import { Dialog, ErrorAlert } from "./common";

type Mode =
  | { kind: "create" }
  | { kind: "edit"; proctor: Proctor }
  | { kind: "reset"; proctor: Proctor }
  | { kind: "deactivate"; proctor: Proctor }
  | { kind: "password"; username: string; password: string }
  | null;

const nameOf = (p: Proctor) => p.full_name || p.username;

export function DormProctorsPage() {
  useDocumentTitle("Dorm proctors");
  const qc = useQueryClient();
  const proctors = useQuery({ queryKey: ["dorm", "proctors"], queryFn: listProctors });
  const blocks = useQuery({ queryKey: ["dorm", "blocks"], queryFn: listBlocks });
  const [mode, setMode] = useState<Mode>(null);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["dorm", "proctors"] });
    qc.invalidateQueries({ queryKey: ["dorm", "blocks"] });
  };
  const reactivate = useMutation({ mutationFn: (id: number) => reactivateProctor(id), onSuccess: refresh });

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Proctors</h1>
          <p className="page-subtitle">One account per proctor. Each proctor sees and checks only their assigned blocks.</p>
        </div>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setMode({ kind: "create" })}>
          <UserPlus size={15} strokeWidth={1.6} aria-hidden="true" /> New proctor
        </button>
      </div>

      <section className="card">
        <ErrorAlert error={proctors.error ?? reactivate.error} />
        {proctors.data && proctors.data.length === 0 && (
          <EmptyState title="No proctors yet" description="Create a proctor account and assign its blocks." />
        )}
        {proctors.data && proctors.data.length > 0 && (
          <div className="table-wrap">
            <table className="data-table data-table-compact">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Username</th>
                  <th scope="col">Phone</th>
                  <th scope="col">Blocks</th>
                  <th scope="col">Status</th>
                  <th scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {proctors.data.map((p) => (
                  <tr key={p.user_id}>
                    <td>{p.full_name ?? <em>no profile yet</em>}</td>
                    <td className="mono">{p.username}</td>
                    <td>{p.phone ?? "—"}</td>
                    <td>{p.blocks.length ? p.blocks.map((b) => b.code).join(", ") : <span className="badge badge-warning">none</span>}</td>
                    <td>
                      <span className={`badge ${p.is_active ? "badge-success" : "badge-neutral"}`}>
                        {p.is_active ? "active" : "deactivated"}
                      </span>
                    </td>
                    <td>
                      <div className="row">
                        <button type="button" className="btn btn-sm" aria-label={`Edit ${nameOf(p)}`}
                                onClick={() => setMode({ kind: "edit", proctor: p })}>
                          <Pencil size={14} strokeWidth={1.6} aria-hidden="true" /> Edit
                        </button>
                        <button type="button" className="btn btn-sm" aria-label={`Reset password for ${nameOf(p)}`}
                                onClick={() => setMode({ kind: "reset", proctor: p })}>
                          <KeyRound size={14} strokeWidth={1.6} aria-hidden="true" /> Reset password
                        </button>
                        {p.is_active ? (
                          <button type="button" className="btn btn-sm btn-danger" aria-label={`Deactivate ${nameOf(p)}`}
                                  onClick={() => setMode({ kind: "deactivate", proctor: p })}>
                            Deactivate
                          </button>
                        ) : (
                          <button type="button" className="btn btn-sm" aria-label={`Reactivate ${nameOf(p)}`}
                                  disabled={reactivate.isPending} onClick={() => reactivate.mutate(p.user_id)}>
                            Reactivate
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {(mode?.kind === "create" || mode?.kind === "edit") && (
        <ProctorForm
          blocks={blocks.data ?? []}
          proctor={mode.kind === "edit" ? mode.proctor : undefined}
          onClose={() => setMode(null)}
          onCreated={(username, password) => {
            refresh();
            setMode({ kind: "password", username, password });
          }}
          onSaved={() => {
            refresh();
            setMode(null);
          }}
        />
      )}
      {mode?.kind === "reset" && (
        <ResetDialog proctor={mode.proctor} onClose={() => setMode(null)}
                     onDone={(password) => setMode({ kind: "password", username: mode.proctor.username, password })} />
      )}
      {mode?.kind === "deactivate" && (
        <DeactivateDialog proctor={mode.proctor} onClose={() => setMode(null)} onDone={() => { refresh(); setMode(null); }} />
      )}
      {mode?.kind === "password" && (
        <Dialog title="Temporary password" onClose={() => setMode(null)}
                footer={<button type="button" className="btn btn-primary btn-sm" onClick={() => setMode(null)}>I have noted it</button>}>
          <p className="card-desc">
            Give this password to <strong>{mode.username}</strong> in person. It is shown only once; if it is lost,
            reset it again.
          </p>
          <p className="mono" style={{ fontSize: "1.25rem", userSelect: "all" }} data-testid="temporary-password">
            {mode.password}
          </p>
        </Dialog>
      )}
    </div>
  );
}

function BlockPicker({ blocks, selected, onChange }: {
  blocks: Block[];
  selected: number[];
  onChange: (ids: number[]) => void;
}) {
  if (blocks.length === 0) return <p className="field-hint">No blocks yet. Import the inventory first.</p>;
  return (
    <fieldset className="field" style={{ border: "none", padding: 0, margin: 0 }}>
      <legend>Blocks</legend>
      <div className="row" style={{ flexWrap: "wrap" }}>
        {blocks.map((b) => (
          <label key={b.id} className="check-chip">
            <input
              type="checkbox"
              checked={selected.includes(b.id)}
              onChange={(e) => onChange(e.target.checked ? [...selected, b.id] : selected.filter((id) => id !== b.id))}
            />
            <span>{b.code} ({b.sex === "M" ? "male" : "female"})</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function ProctorForm({ blocks, proctor, onClose, onCreated, onSaved }: {
  blocks: Block[];
  proctor?: Proctor;
  onClose: () => void;
  onCreated: (username: string, password: string) => void;
  onSaved: () => void;
}) {
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState(proctor?.full_name ?? "");
  const [phone, setPhone] = useState(proctor?.phone ?? "");
  const [blockIds, setBlockIds] = useState<number[]>(proctor?.blocks.map((b) => b.id) ?? []);
  const save = useMutation({
    mutationFn: async () => {
      const common = { full_name: fullName, phone: phone.trim() || null, block_ids: blockIds };
      if (proctor) {
        await updateProctor(proctor.user_id, common);
        return null;
      }
      return createProctor({ username, ...common });
    },
    onSuccess: (res) => {
      save.reset(); // don't keep the temporary password in mutation state
      if (res) onCreated(res.proctor.username, res.temporary_password);
      else onSaved();
    },
  });
  return (
    <Dialog
      title={proctor ? `Edit ${nameOf(proctor)}` : "New proctor"}
      onClose={onClose}
      busy={save.isPending}
      footer={
        <>
          <button type="button" className="btn btn-sm" onClick={onClose} disabled={save.isPending}>Cancel</button>
          <button type="submit" form="proctor-form" className="btn btn-primary btn-sm" disabled={save.isPending}>
            {proctor ? "Save" : "Create proctor"}
          </button>
        </>
      }
    >
      <form id="proctor-form" className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        {!proctor && (
          <div className="field">
            <label htmlFor="proctor-username">Username</label>
            <input id="proctor-username" className="input mono" value={username} required autoComplete="off"
                   onChange={(e) => setUsername(e.target.value)} />
            <span className="field-hint">Lower-case letters, digits, dots, dashes or underscores.</span>
          </div>
        )}
        <div className="field">
          <label htmlFor="proctor-name">Full name</label>
          <input id="proctor-name" className="input" value={fullName} required onChange={(e) => setFullName(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="proctor-phone">Phone (optional)</label>
          <input id="proctor-phone" className="input" value={phone} inputMode="tel" onChange={(e) => setPhone(e.target.value)} />
        </div>
        <BlockPicker blocks={blocks} selected={blockIds} onChange={setBlockIds} />
        <ErrorAlert error={save.error} />
      </form>
    </Dialog>
  );
}

function ResetDialog({ proctor, onClose, onDone }: { proctor: Proctor; onClose: () => void; onDone: (pw: string) => void }) {
  const reset = useMutation({
    mutationFn: () => resetProctorPassword(proctor.user_id),
    onSuccess: (r) => {
      reset.reset(); // don't keep the temporary password in mutation state
      onDone(r.temporary_password);
    },
  });
  return (
    <Dialog title={`Reset password for ${nameOf(proctor)}?`} onClose={onClose} busy={reset.isPending}
            footer={<>
              <button type="button" className="btn btn-sm" onClick={onClose} disabled={reset.isPending}>Cancel</button>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => reset.mutate()} disabled={reset.isPending}>
                Reset password
              </button>
            </>}>
      <p className="card-desc">The old password stops working. A new temporary password is shown once.</p>
      <ErrorAlert error={reset.error} />
    </Dialog>
  );
}

function DeactivateDialog({ proctor, onClose, onDone }: { proctor: Proctor; onClose: () => void; onDone: () => void }) {
  const off = useMutation({ mutationFn: () => deactivateProctor(proctor.user_id), onSuccess: onDone });
  return (
    <Dialog title={`Deactivate ${nameOf(proctor)}?`} onClose={onClose} busy={off.isPending}
            footer={<>
              <button type="button" className="btn btn-sm" onClick={onClose} disabled={off.isPending}>Cancel</button>
              <button type="button" className="btn btn-danger btn-sm" onClick={() => off.mutate()} disabled={off.isPending}>
                Deactivate
              </button>
            </>}>
      <p className="card-desc">
        {proctor.username} is signed out at once and can't log in until reactivated. Their block assignments and
        past checks are kept.
      </p>
      <ErrorAlert error={off.error} />
    </Dialog>
  );
}
