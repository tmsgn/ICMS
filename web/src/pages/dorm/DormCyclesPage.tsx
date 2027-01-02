import React, { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Download, Play } from "lucide-react";
import {
  cancelStudents,
  confirmStudents,
  createCycle,
  downloadStudentsTemplate,
  generateAllocation,
  listCycleStudents,
  listCycles,
  previewStudents,
  updateCycleSettings,
  type Cycle,
  type ImportPreview,
} from "../../api/dorm";
import { EmptyState, FileDropzone, useDocumentTitle } from "../../components/ui";
import { CountsRibbon, CycleStatusBadge, ErrorAlert, PreviewIssues, SuccessAlert, download } from "./common";

const EDITABLE = ["draft", "generated"];

export function DormCyclesPage() {
  useDocumentTitle("Allocation cycles");
  const qc = useQueryClient();
  const cycles = useQuery({ queryKey: ["dorm", "cycles"], queryFn: listCycles });
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [form, setForm] = useState({ name: "", academic_year: "", semester: "" });
  const create = useMutation({
    mutationFn: () => createCycle(form),
    onSuccess: () => {
      setForm({ name: "", academic_year: "", semester: "" });
      qc.invalidateQueries({ queryKey: ["dorm", "cycles"] });
    },
  });
  const selected = cycles.data?.find((c) => c.id === selectedId) ?? null;

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">Allocation cycles</h1>
          <p className="page-subtitle">One cycle per semester: import the student list, set the order, generate, review.</p>
        </div>
      </div>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">New cycle</h2>
        </div>
        <form className="form-grid form-grid-2" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
          <div className="field">
            <label htmlFor="cycle-name">Cycle name</label>
            <input id="cycle-name" className="input" required value={form.name} placeholder="2019 E.C. Semester 1"
                   onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="cycle-year">Academic year</label>
            <input id="cycle-year" className="input" required value={form.academic_year}
                   onChange={(e) => setForm({ ...form, academic_year: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="cycle-semester">Semester</label>
            <input id="cycle-semester" className="input" required value={form.semester}
                   onChange={(e) => setForm({ ...form, semester: e.target.value })} />
          </div>
          <div className="field" style={{ alignSelf: "end" }}>
            <button type="submit" className="btn btn-primary" disabled={create.isPending}>Create cycle</button>
          </div>
        </form>
        <ErrorAlert error={create.error} />
      </section>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">Cycles</h2>
        </div>
        <ErrorAlert error={cycles.error} />
        {cycles.data && cycles.data.length === 0 && (
          <EmptyState title="No cycles yet" description="Create the first allocation cycle above." />
        )}
        {cycles.data && cycles.data.length > 0 && (
          <div className="table-wrap">
            <table className="data-table data-table-compact">
              <thead>
                <tr>
                  <th scope="col">Cycle</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="num">Students</th>
                  <th scope="col" className="num">Placed</th>
                  <th scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {cycles.data.map((c) => (
                  <tr key={c.id} aria-selected={c.id === selectedId}>
                    <td>{c.name}</td>
                    <td><CycleStatusBadge status={c.status} /></td>
                    <td className="num">{c.student_count}</td>
                    <td className="num">{c.placed_count}</td>
                    <td>
                      <div className="row">
                        <button type="button" className="btn btn-sm" aria-label={`Manage ${c.name}`}
                                onClick={() => setSelectedId(c.id)}>
                          Manage
                        </button>
                        {c.status !== "draft" && (
                          <Link className="btn btn-sm btn-primary" to={`/staff/dorm/cycles/${c.id}`}>Review</Link>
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

      {selected && <CyclePanel key={selected.id} cycle={selected} />}
    </div>
  );
}

function CyclePanel({ cycle }: { cycle: Cycle }) {
  const qc = useQueryClient();
  const editable = EDITABLE.includes(cycle.status);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["dorm", "cycles"] });
    qc.invalidateQueries({ queryKey: ["dorm", "students", cycle.id] });
    qc.invalidateQueries({ queryKey: ["dorm", "allocation", cycle.id] });
    qc.invalidateQueries({ queryKey: ["dorm", "unplaced", cycle.id] });
  };
  const students = useQuery({ queryKey: ["dorm", "students", cycle.id], queryFn: () => listCycleStudents(cycle.id) });
  const generate = useMutation({ mutationFn: () => generateAllocation(cycle.id), onSuccess: refresh });

  return (
    <section className="card" data-testid="cycle-panel">
      <div className="card-header">
        <h2 className="card-title">{cycle.name}</h2>
        <CycleStatusBadge status={cycle.status} />
      </div>
      {!editable && (
        <p className="card-desc">This cycle is {cycle.status}; its student list and settings can't change.</p>
      )}
      <CountsRibbon items={[["students", cycle.student_count], ["regular", cycle.regular_count],
                            ["excluded", cycle.excluded_count], ["placed", cycle.placed_count]]} />
      {editable && <StudentUpload cycle={cycle} onSaved={refresh} />}
      {editable && <SettingsForm cycle={cycle} onSaved={refresh} />}
      {editable && (
        <div className="stack">
          <ErrorAlert error={generate.error} />
          <div className="row">
            <button type="button" className="btn btn-primary" disabled={generate.isPending || cycle.regular_count === 0}
                    onClick={() => generate.mutate()}>
              <Play size={15} strokeWidth={1.6} aria-hidden="true" />
              {generate.isPending ? "Generating…" : cycle.status === "generated" ? "Generate again" : "Generate"}
            </button>
            {cycle.status === "generated" && (
              <Link className="btn" to={`/staff/dorm/cycles/${cycle.id}`}>Open review</Link>
            )}
          </div>
          {generate.isSuccess && <SuccessAlert>Allocation generated. Open the review to check it.</SuccessAlert>}
        </div>
      )}
      {students.data && students.data.length > 0 && (
        <details>
          <summary>Student list ({students.data.length})</summary>
          <div className="table-wrap">
            <table className="data-table data-table-compact">
              <thead>
                <tr>
                  <th scope="col">ID</th><th scope="col">Name</th><th scope="col">Sex</th>
                  <th scope="col">Batch</th><th scope="col">Department</th><th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {students.data.map((s) => (
                  <tr key={s.cycle_student_id}>
                    <td className="mono">{s.student_id}</td><td>{s.full_name}</td><td>{s.sex}</td>
                    <td>{s.batch}</td><td>{s.department}</td><td>{s.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}

function StudentUpload({ cycle, onSaved }: { cycle: Cycle; onSaved: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const previewM = useMutation({
    mutationFn: (f: File) => previewStudents(cycle.id, f),
    onSuccess: (p) => { setPreview(p); setSaved(null); },
  });
  const confirmM = useMutation({
    mutationFn: () => confirmStudents(cycle.id, preview!.batch_id),
    onSuccess: (r) => {
      const c = r.counts;
      setSaved(`Student list saved: ${c.students} students (${c.excluded} excluded)` +
               (c.allocation_cleared ? ". The previous allocation was cleared." : "."));
      setPreview(null);
      setFile(null);
      onSaved();
    },
  });
  const cancelM = useMutation({ mutationFn: () => cancelStudents(cycle.id, preview!.batch_id), onSuccess: () => setPreview(null) });

  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 className="card-title">Student list</h3>
        <button type="button" className="btn btn-sm" onClick={() => download(downloadStudentsTemplate(), "dorm_students_template.xlsx")}>
          <Download size={15} strokeWidth={1.6} aria-hidden="true" /> Template
        </button>
      </div>
      <p className="card-desc">Columns: student_id, full_name, sex, batch, department, status (regular or excluded).</p>
      <FileDropzone id={`students-file-${cycle.id}`} label="Student list workbook" file={file} onFileChange={setFile} />
      <div className="row">
        <button type="button" className="btn" disabled={!file || previewM.isPending} onClick={() => file && previewM.mutate(file)}>
          Preview students
        </button>
      </div>
      <ErrorAlert error={previewM.error} />
      {saved && <SuccessAlert>{saved}</SuccessAlert>}
      {preview && (
        <div className="stack">
          {preview.resets_allocation && (
            <div className="alert alert-warning" role="alert">
              <AlertTriangle size={16} strokeWidth={1.5} aria-hidden="true" />
              <div className="alert-body">
                Confirming clears the current allocation. The cycle goes back to draft and must be generated again.
              </div>
            </div>
          )}
          <CountsRibbon items={[["rows", preview.counts.total_rows ?? 0], ["valid", preview.counts.valid_rows ?? 0],
                                ["skipped", (preview.counts.error_rows ?? 0) + (preview.counts.duplicate_rows ?? 0)]]} />
          <PreviewIssues preview={preview} />
          <ErrorAlert error={confirmM.error} />
          <div className="row">
            <button type="button" className="btn btn-primary" disabled={confirmM.isPending || (preview.counts.valid_rows ?? 0) === 0}
                    onClick={() => confirmM.mutate()}>
              Confirm student list
            </button>
            <button type="button" className="btn" onClick={() => cancelM.mutate()}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

const splitList = (text: string) => text.split(",").map((s) => s.trim()).filter(Boolean);

function SettingsForm({ cycle, onSaved }: { cycle: Cycle; onSaved: () => void }) {
  const [batchOrder, setBatchOrder] = useState(cycle.settings.batch_order.join(", "));
  const [deptOrder, setDeptOrder] = useState(cycle.settings.department_order.join(", "));
  const [fresh, setFresh] = useState(cycle.settings.fresh_block_per_batch);
  const [overflow, setOverflow] = useState(cycle.settings.allow_batch_overflow);
  const save = useMutation({
    mutationFn: () => updateCycleSettings(cycle.id, {
      batch_order: splitList(batchOrder), department_order: splitList(deptOrder),
      fresh_block_per_batch: fresh, allow_batch_overflow: overflow,
    }),
    onSuccess: onSaved,
  });
  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <h3 className="card-title">Allocation settings</h3>
      <div className="form-grid form-grid-2">
        <div className="field">
          <label htmlFor={`batch-order-${cycle.id}`}>Batch order</label>
          <input id={`batch-order-${cycle.id}`} className="input" value={batchOrder} placeholder="empty = ascending"
                 onChange={(e) => setBatchOrder(e.target.value)} />
          <span className="field-hint">Comma-separated. Batches not listed follow in ascending order.</span>
        </div>
        <div className="field">
          <label htmlFor={`dept-order-${cycle.id}`}>Department order</label>
          <input id={`dept-order-${cycle.id}`} className="input" value={deptOrder} placeholder="empty = alphabetical"
                 onChange={(e) => setDeptOrder(e.target.value)} />
          <span className="field-hint">Comma-separated. Departments not listed follow alphabetically.</span>
        </div>
      </div>
      <label className="check-chip">
        <input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} />
        <span>Fresh block for each batch</span>
      </label>
      <label className="check-chip">
        <input type="checkbox" checked={overflow} onChange={(e) => setOverflow(e.target.checked)} />
        <span>Let a batch use leftover beds in other blocks when its own run out</span>
      </label>
      <ErrorAlert error={save.error} />
      <div className="row">
        <button type="submit" className="btn" disabled={save.isPending}>Save settings</button>
        {save.isSuccess && <span role="status">Saved.</span>}
      </div>
    </form>
  );
}
