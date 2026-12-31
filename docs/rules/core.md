# Core Foundation Rules (Confirmed)

Source: `AGENTS.md` and `docs/decisions/0001-stack-and-scope.md`.

- **Staff-only accounts**: Students do not have accounts. Staff roles are fixed: `admin`, `timetable_officer`, `dorm_officer`, `cafeteria_officer`, `cafeteria_gate`, `dorm_proctor` (created per building by the dorm officer, never seeded).
- **Explicit RBAC**: Every protected route uses `require_roles(...)`. `admin` passes only where `"admin"` is explicitly listed. Missing/invalid/expired tokens return `401`; disallowed roles return `403`.
- **Canonical student ID**: `BDU` + 7 digits, uppercase, no spaces or slashes (e.g., `BDU1602534`). Normalised through `app.core.student_id.normalise()`. Student IDs do not encode year of study.
- **Shared table**: Modules never import each other; they share only the `students` table through `core`.
- **Preview-then-commit imports**: Uploads create a server-side `import_batches` preview with row-by-row errors, duplicates, changed values, and counts. Nothing is saved to domain tables until confirmed. Re-imports update and add without deleting unless `allow_delete=True` is explicitly selected.
- **Audit log**: Every login (success and failure) and every import commit/cancel is recorded in `audit_log`.
- **Secrets**: Never committed. `JWT_SECRET` fails loudly at startup if left as a placeholder when `ENVIRONMENT != "local"`.
