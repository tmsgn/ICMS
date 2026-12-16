# ICMS Web Dashboard — Design Notes & System Specification

## 1. References Studied
To move away from generic template output and design a credible, data-heavy institutional product for Bahir Dar University, we studied four established references:

1. **Linear & Stripe Dashboard (Data-Heavy Workspace Ergonomics)**
   - Neutral, low-noise chrome so the primary work artifact (here, the BDU timetable grid and version tables) dominates visual attention.
   - Dense, scannable tables with sticky headers, right-aligned `tabular-nums`, subtle 1px horizontal dividers, and restrained status indicators.
   - Zero decorative gradients, glows, or walls of identical cards.
2. **IBM Carbon & GitHub Primer (Layered Token Architecture)**
   - Strict 4px/8px spacing increments (`4, 8, 12, 16, 20, 24, 32, 48px`).
   - Layered surface tokens (`--bg-canvas`, `--bg-surface`, `--bg-subtle`, `--bg-hover`) so Light and Dark modes swap seamlessly while preserving WCAG AA+ contrast (`>= 4.5:1` for body text, `>= 3:1` for UI controls).
   - Semantic "color as meaning": neutral chrome with one institutional brand accent; green, amber, and red reserved strictly for status, warnings, and constraint violations.
3. **University Timetabling & Mobile Schedule UX**
   - On desktop, the 5-day × 10-period BDU timetable grid is the hero artifact with subtle session-type left-accent bars and tints (`Lecture`, `Tutorial`, `Lab`, `Lec & Tut`) and clear 3-tier hierarchy inside every cell: **Course Name** -> **Type & Group (`G1`/`G2`)** -> **Room & Instructor**.
   - On narrow phones (`<= 720px`), squeezing 5 columns into 375px causes horizontal scrolling fatigue; instead, the public timetable defaults to a **Day-by-Day Agenda View** with horizontal day selector tabs (`Mon`–`Fri`, auto-selecting today's weekday or Monday on weekends) plus a one-tap toggle to the full week grid.
4. **Accessible Component Foundations**
   - `lucide-react` for uniform 1.75px-stroke iconography (never emojis as icons).
   - Native semantic HTML landmarks (`<header>`, `<nav>`, `<main>`, `<footer>`, `<dialog>`/`role="dialog"`), keyboard-accessible tabs, visible `:focus-visible` rings, `aria-live` status banners, and `color-scheme: light | dark`.

---

## 2. Chosen Design Direction: "Academic Editorial Precision"
Bahir Dar University's ICMS is an official campus operations system used daily by scheduling officers and consulted by thousands of students on phones. The visual direction is **calm, institutional, crisp, and authoritative**:

- **Brand Identity**: Deep BDU Academic Navy (`#0f3d5e`) paired with slate-stone neutrals (`#f6f7f9` canvas, `#ffffff` surfaces in Light; `#0b111a` canvas, `#121a26` surfaces in Dark). One cohesive BDU ICMS crest/monogram mark in the header, login screen, favicon, and footer.
- **Website + App Continuity**:
  - Public Landing (`/`) introduces ICMS for both students (instant published schedules, no login required) and university staff (Timetable live; Dormitory and Cafeteria modules clearly previewed as upcoming).
  - Public Timetable (`/timetable`) shares the same header, footer, typography, and theme toggle as the landing page, optimized for mobile reading and A4 landscape printing.
  - Staff Portal (`/login` and `/staff/*`) carries the exact same typography, palette, and component grammar into a focused left-sidebar operational workspace.

---

## 3. Design Tokens & Rules

### Typography (Unified Across App & Timetable Grid)
- **Primary Sans**: `"Inter", "Segoe UI", system-ui, -apple-system, sans-serif` (used everywhere, including inside the timetable grid, eliminating font-switching clashes).
- **Tabular / Code Mono**: `"JetBrains Mono", ui-monospace, SFMono-Regular, Consolas, monospace` for Ethiopian clock ranges (`2:00-2:50`, `3:50-4:30`), room codes, and numeric metrics, always paired with `font-variant-numeric: tabular-nums`.
- **Type Scale**:
  - `11px` (`0.6875rem`, 600, uppercase, `+0.06em` tracking): section eyebrows, table headers
  - `12px` (`0.75rem`, 500): badges, cell metadata, captions, helper tooltips
  - `13px` (`0.8125rem`, 400/600): dense data tables and timetable grid cells
  - `14px` (`0.875rem`, 400/500): body copy, form inputs, buttons, navigation
  - `18px` (`1.125rem`, 600): card & panel headings
  - `24px` (`1.5rem`, 700, `-0.02em` tracking): workspace page titles
  - `36px` (`2.25rem`, 700, `-0.03em` tracking): public landing hero headline

### Spacing & Radius Scale
- **Spacing**: `4px`, `8px`, `12px`, `16px`, `20px`, `24px`, `32px`, `48px`.
- **Border Radius**: `4px` (badges, chips), `6px` (buttons, inputs, tabs), `10px` (cards, panels, dialogs).

### Color Roles (Light / Dark)
| Role | Light | Dark | Purpose |
| :--- | :--- | :--- | :--- |
| Canvas | `#f6f7f9` | `#0b111a` | Page background |
| Surface | `#ffffff` | `#121a26` | Cards, tables, sidebar |
| Subtle surface | `#eef1f5` | `#192333` | Table headers, lunch band, stat wells |
| Border / Strong | `#dde3ea` / `#bcc6d3` | `#243145` / `#384a66` | Hairline dividers and grid rules |
| Text primary / muted | `#0f172a` / `#475569` | `#f1f5f9` / `#94a3b8` | High-contrast readable copy |
| Brand accent / CTA | `#0f3d5e` (hover `#0b2e47`) | `#1d6fa5` CTA / `#60b4eb` links | Primary actions, active nav, focus rings |
| Success | `#157347` on `#e8f5ee` | `#4ade80` on `#112e21` | Published status, 0 violations, committed |
| Warning | `#9a5800` on `#fef5e7` | `#fbbf24` on `#33250e` | Warnings, edited badge, cancelled jobs |
| Danger | `#b42318` on `#feeceb` | `#f87171` on `#361519` | Constraint violations, errors, destructive actions |
| Session: Lecture | `#1e40af` bar on `#eff6ff` | `#60a5fa` bar on `#16233b` | Lecture blocks in timetable grid |
| Session: Tutorial | `#15803d` bar on `#f0fdf4` | `#4ade80` bar on `#122b1e` | Tutorial blocks in timetable grid |
| Session: Lab | `#b45309` bar on `#fffbeb` | `#fbbf24` bar on `#302411` | Lab blocks in timetable grid |

### Component States
Every interactive component defines explicit styles for: **default**, **hover**, **focus-visible** (`2px solid` accent with `2px` offset), **active/selected**, **disabled** (`0.48` opacity, `not-allowed`, paired with an explicit plain-language explanation when an action is gated), **loading** (subtle spinner or skeleton rows), **error**, and **empty** (structured empty-state block with icon, clear explanation, and next action).

### Microcopy & Plain-Language Terminology
- No developer notes, no raw internal API route paths, no placeholder copy.
- Technical solver terms are labeled in plain language for officers with inline/hover explanations:
  - `Solver status` -> **Schedule quality** (*Optimal = best possible score; Feasible = valid zero-clash schedule found within the time limit.*)
  - `Objective` -> **Penalty score** (*Lower is better; counts soft preferences like idle gaps and extra rooms.*)
  - `Gaps` -> **Idle periods** (*Empty teaching periods between classes for a student group on the same day.*)
  - `Long days` -> **Days over 8 periods** (*Student group days exceeding 8 teaching periods.*)
  - `Multi-room` -> **Room changes** (*Sections assigned to more than one lecture room during the week.*)
