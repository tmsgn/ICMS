# ICMS Web Dashboard — Design Notes & System Specification

## 1. Design Direction: Blue Nile Slate & Swiss University Scheduling Ledger
Bahir Dar University's ICMS is an official campus operations system used daily by scheduling officers and consulted by thousands of students on phones without logging in.

- **Character**: Architectural, precise, grounded. Neutral, low-noise chrome keeps visual attention on the primary work artifact: the Bahir Dar University 10-period Ethiopian-clock timetable grid and version ledgers.
- **World**: Limestone daylight drafting paper in light mode and calibrated true graphite in dark mode, paired with one disciplined Nile cobalt-teal accent (`#11435e` in light; `#59a9d6` / crisp off-white primary CTA `#eceef2` in dark). No decorative gradients, glowing shadows, neon borders, or walls of identical icon cards.
- **Product Moments**:
  1. **Landing Hero (`/`)**: Open-canvas asymmetric split pairing concise institutional typography with a live-coded Bahir Dar University 10-period schedule preview (which adapts to a single full-width day column on narrow phones), followed by a hairline-ruled 3-column capability index and Campus Office ledger.
  2. **The BDU 10-Period Grid (`/timetable` and `/staff/timetable/versions/:id`)**: Crisp 1 px hairlines, subtle 2.5 px left cadence bars for Lecture, Tutorial, and Lab sessions, right-aligned tabular Ethiopian-clock period rail (`2:00-2:50` through `11:15-12:05` with exact `3:50-4:30` label and `6:30-7:30` lunch band), and zero-shift floating Drag Inspector HUD during interactive drag-and-drop.
- **Signature Details**: Single-ink architectural `BrandMark` emblem, right-aligned `tabular-nums` Ethiopian-clock time rail, status ledger dot, and keyboard keycaps (`Ctrl Z`) on undo controls.

---

## 2. Typography & Self-Hosted Offline Fonts
Fonts are **self-hosted locally** via `@fontsource` packages imported in `web/src/main.tsx` (bundled into `dist/assets/*.woff2` by Vite) with zero external CDN or Google Fonts requests, so the interface renders identically on offline or air-gapped campus networks.

- **Interface Sans**: `"Instrument Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` — weights **400, 500, 600** (`@fontsource/instrument-sans/400.css`, `500.css`, `600.css`).
- **Tabular / Time Mono**: `"IBM Plex Mono", ui-monospace, SFMono-Regular, Consolas, monospace` — weights **400, 500** (`@fontsource/ibm-plex-mono/400.css`, `500.css`), always paired with `font-variant-numeric: tabular-nums` for Ethiopian clock ranges, period codes, seeds, penalties, and room codes.
- **Type Rules**:
  - Hierarchy comes from size and 3-tier text contrast (`--text`, `--text-secondary`, `--text-muted`), not heavy 700–900 bold weights.
  - **Sentence case** everywhere (including sidebar section labels, table headers, and timetable day headers — no wide-tracked ALL-CAPS labels).
  - Negative letter-spacing only on large display headings (`-0.02em` to `-0.03em`); zero negative tracking below 16 px. `text-wrap: balance` on headings.

---

## 3. Spacing, Geometry & Iconography
- **Strict 4 px Spacing Scale**: `4, 8, 12, 16, 20, 24, 32, 40, 48, 64 px`.
- **Nested Border Radii**:
  - `4 px` (`--radius-xs`): keycaps, cell tags, compact chips
  - `6 px` (`--radius-sm`): badges, section chips, compact controls
  - `8 px` (`--radius-md`): buttons, inputs, nav rows, segmented controls
  - `12 px` (`--radius-lg`): cards, workspaces, panels
  - `16 px` (`--radius-xl`): modal dialogs, hero preview window
- **Iconography**: `lucide-react` unified at `strokeWidth={1.5}` (`14–16 px`), taking the color of their text role, with `aria-hidden="true"` on decorative icons. Never emojis as icons.

---

## 4. Color Roles (Light / Dark — WCAG AA+ Verified)

| Role | Light | Dark (Graphite) | Purpose |
| :--- | :--- | :--- | :--- |
| Sidebar rail | `#f2f4f6` | `#0e1013` | Deeper quiet navigation rail |
| Page canvas | `#f8f9fa` | `#131519` | Page background |
| Surface | `#ffffff` | `#191c22` | Cards, tables, inputs, modals |
| Subtle / Raised | `#f1f3f5` | `#20242c` | Table headers, active dark rows, segmented tracks |
| Hairline / Strong border | `rgba(20,24,31,0.09)` / `0.16` | `rgba(236,238,242,0.085)` / `0.16` | Subtle dividers and input borders |
| Text primary / secondary / muted | `#14181f` / `#434c59` / `#5c6675` | `#eceef2` / `#a8b0bc` / `#939caa` | Strict 3-tier readable hierarchy |
| Brand accent / Primary CTA | `#11435e` (white ink) | `#59a9d6` accent / `#eceef2` CTA (`#111318` ink) | Primary actions, active selections, focus rings |
| Success | `#166534` on `#edf8f1` | `#4cc38a` on `rgba(76,195,138,0.12)` | Published status, 0 violations, valid drop zones |
| Warning | `#8f4a07` on `#fdf5e8` | `#e5a93c` on `rgba(229,169,60,0.12)` | Valid swap targets, warnings, manually edited badge |
| Danger | `#b42318` on `#fdf0ef` | `#f06a6a` on `rgba(240,106,106,0.13)` | Hard rule violations, errors, destructive actions |
| Quiet blocked drop zone | `#f1f3f5` + subtle diagonal hatch | `#171a20` + subtle diagonal hatch | Non-intrusive blocked slots with Ban icon + hover reason |
| Session: Lecture | `#255a8a` bar on `#f4f7fb` | `#63a4d8` bar on `#17212d` | Lecture blocks |
| Session: Tutorial | `#227350` bar on `#f2f8f4` | `#4cc38a` bar on `#14231d` | Tutorial blocks |
| Session: Lab | `#a3620a` bar on `#fbf6ec` | `#e0a643` bar on `#261f14` | Lab blocks |

---

## 5. Layout, Components, Motion & Accessibility
- **App Shell**: Sticky `248 px` sidebar rail on desktop (`214 px` at `821–1024 px`; collapses to top bar at `<= 820 px` so `768 px` portrait tablets fit all 5 teaching days with `0 px` horizontal overflow). Route-aware topbar breadcrumb replaces static headers. Skip-to-main-content link on both public and staff shells.
- **Public Mobile Timetable (`<= 720 px`)**: Automatically switches to a Day-by-Day Agenda view with `Mon–Fri` tabs and a one-tap `Week grid` toggle, while `@media print` formats an A4 landscape official noticeboard grid.
- **Interactive States & Motion**: Single easing curve `cubic-bezier(0.22, 1, 0.36, 1)`, explicit property transitions only (never `transition: all`), subtle press feedback (`scale(0.98)`), `overscroll-behavior: contain` on modal dialogs, `color-scheme` + dynamic `<meta name="theme-color">` sync, and full `@media (prefers-reduced-motion: reduce)` support.
- **Plain-Language Officer Terminology**:
  - `Solver status` -> **Quality** (`Optimal` / `Feasible`)
  - `Objective` -> **Penalty** (lower is better)
  - `Gaps` -> **Idle periods**
  - `Long days` -> **Days >8**
  - `Multi-room` -> **Room changes**
