---
name: Bahir Dar University ICMS
description: Official institutional scheduling ledger and academic operations portal for Bahir Dar University.
colors:
  nile-cobalt: "#0f4360"
  nile-cobalt-deep: "#0a3147"
  nile-cobalt-light: "#60b4e3"
  nile-cobalt-tint: "#eaf3f8"
  limestone-canvas: "#f8f9fa"
  ledger-paper: "#ffffff"
  slate-rail: "#eef1f5"
  limestone-subtle: "#edf0f4"
  ink-primary: "#131820"
  ink-secondary: "#3b4554"
  ink-muted: "#556070"
  basalt-canvas: "#131519"
  basalt-surface: "#181c23"
  basalt-rail: "#0d0f13"
  basalt-elevated: "#212630"
  chalk-primary: "#f0f2f5"
  chalk-secondary: "#bcc4d0"
  chalk-muted: "#9aa3b2"
  lecture-accent: "#256094"
  lecture-tint: "#eef5fc"
  tutorial-accent: "#1e744e"
  tutorial-tint: "#edf7f1"
  lab-accent: "#a66008"
  lab-tint: "#fdf5e7"
  status-success: "#156032"
  status-warning: "#854506"
  status-danger: "#b02016"
typography:
  display:
    fontFamily: "Source Serif 4, Georgia, Cambria, Times New Roman, serif"
    fontSize: "2.75rem"
    fontWeight: 600
    lineHeight: 1.12
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "Source Serif 4, Georgia, Cambria, Times New Roman, serif"
    fontSize: "1.875rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  section:
    fontFamily: "Source Sans 3, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Source Sans 3, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: "-0.005em"
  body:
    fontFamily: "Source Sans 3, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "0em"
  control:
    fontFamily: "Source Sans 3, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 500
    lineHeight: 1.35
    letterSpacing: "0em"
  grid-course:
    fontFamily: "Source Sans 3, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: "0em"
  metadata:
    fontFamily: "Source Sans 3, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 500
    lineHeight: 1.35
    letterSpacing: "0.005em"
  mono-code:
    fontFamily: "IBM Plex Mono, ui-monospace, SFMono-Regular, Consolas, monospace"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.3
    letterSpacing: "0.01em"
    fontFeature: "tnum"
rounded:
  xs: "4px"
  sm: "6px"
  md: "8px"
  lg: "12px"
  xl: "16px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  xl: "32px"
  xxl: "48px"
components:
  button-primary:
    backgroundColor: "{colors.nile-cobalt}"
    textColor: "{colors.ledger-paper}"
    rounded: "{rounded.md}"
    padding: "0 16px"
    height: "40px"
  button-primary-hover:
    backgroundColor: "{colors.nile-cobalt-deep}"
  button-secondary:
    backgroundColor: "{colors.ledger-paper}"
    textColor: "{colors.ink-primary}"
    rounded: "{rounded.md}"
    padding: "0 16px"
    height: "40px"
  input-field:
    backgroundColor: "{colors.ledger-paper}"
    textColor: "{colors.ink-primary}"
    rounded: "{rounded.md}"
    padding: "0 12px"
    height: "40px"
  card:
    backgroundColor: "{colors.ledger-paper}"
    rounded: "{rounded.lg}"
    padding: "20px 24px"
  badge:
    backgroundColor: "{colors.limestone-subtle}"
    textColor: "{colors.ink-secondary}"
    rounded: "{rounded.sm}"
    padding: "3px 9px"
---

# Design System: Bahir Dar University ICMS

## Overview
**Creative North Star: "The Blue Nile Academic Ledger"**

Bahir Dar University's Integrated Campus Management System (ICMS) is a working university registry—not a startup marketing site. Thousands of students check their class timetables and examination halls on phones in daylight without logging in, while faculty timetable officers import Excel workbooks, verify 18 constraint rules, drag-and-drop sessions across the Ethiopian 10-period clock, and publish official A4 noticeboard schedules from desktop monitors.

The interface follows the quiet precision of a Swiss-engineered academic ledger grounded in Bahir Dar's setting at the outlet of Lake Tana and the Blue Nile: crisp limestone paper surfaces, a single disciplined Nile Cobalt institutional accent, and unmistakably legible typography at real-world reading sizes (16px body floor, zero micro-text under 12px). Every page opens directly onto utility—students find their section schedule immediately; staff see their timetable grid and import tools above the fold.

Visual anti-references explicitly rejected across every surface: SaaS hero marketing pages with fake static previews, eyebrow/kicker labels above headlines, one-sided color bars slapped onto rounded cards, nested bordered cards inside bordered cards, oversized hero-metric boxes for single-digit counts, decorative `01 / 02 / 03` filler numbering, and dim sub-12px grey text.

**Key Characteristics:**
- **Editorial Academic Authority:** Self-hosted `Source Serif 4` headings paired with `Source Sans 3` 16px UI prose and `IBM Plex Mono` for Ethiopian local times, room codes, seeds, and student IDs.
- **High-Contrast Daylight & Calibrated Basalt Dark Mode:** Every text role meets or exceeds WCAG AA (≥ 4.5:1 normal, ≥ 3:1 large), with strong tonal separation for Lecture, Tutorial, and Lab/Practical sessions in both themes.
- **Utility First, Zero Decorative Chrome:** Direct interactive schedule lookup on `/`, single-row 56px mobile public header on 375px viewports, collapsible Getting Started progress strip on staff pages, and print-ready A4 landscape noticeboard grids.
- **100% Offline-Ready:** All fonts (`@fontsource/source-serif-4`, `@fontsource/source-sans-3`, `@fontsource/ibm-plex-mono`) are bundled directly into the Vite build with zero CDN dependencies.

---

## Colors

A quiet, high-contrast limestone-and-basalt neutral foundation anchored by one institutional Nile Cobalt accent and three restrained academic session tones (Lecture Cobalt, Tutorial Lake Emerald, Lab Tana Ochre).

### Primary
- **Nile Cobalt** (`--brand: #0f4360` light / `#60b4e3` dark): Primary institutional anchor, links (`--brand-text`), active focus rings, and light-mode primary action buttons (10.6:1 contrast with white text).
- **Nile Cobalt Deep** (`--brand-hover: #0a3147` light / `#7ec5ec` dark): Hover and pressed state for primary brand controls.
- **Nile Cobalt Tint** (`--brand-soft: #eaf3f8` light / `rgba(96, 180, 227, 0.14)` dark): Selected section chips, info banners, and active step highlights.

### Neutral (Light — Limestone Daylight)
- **Limestone Canvas** (`--bg-canvas: #f8f9fa`): Page backdrop; synced with `<meta name="theme-color">`.
- **Ledger Paper** (`--bg-surface: #ffffff`): Primary cards, tables, modals, and public/staff header surfaces.
- **Slate Rail** (`--bg-sidebar: #eef1f5`): Left staff navigation sidebar.
- **Limestone Subtle** (`--bg-subtle: #edf0f4`): Table headers, segmented tab tracks, recessed badges.
- **Ink Primary** (`--text: #131820`): Primary text and headings (17.9:1 on `#ffffff`, 16.6:1 on `#f8f9fa`).
- **Ink Secondary** (`--text-secondary: #3b4554`): Subtitles, form labels, secondary cell text (9.5:1 on `#ffffff`).
- **Ink Muted** (`--text-muted: #556070`): Timestamps, table headers, field hints (6.3:1 on `#ffffff`, 5.4:1 on `#edf0f4` — never drops below 4.5:1).

### Neutral (Dark — Basalt Graphite)
- **Basalt Canvas** (`--bg-canvas: #131519`): Page backdrop; synced with `<meta name="theme-color">` via pre-paint script and `AuthContext`.
- **Basalt Surface** (`--bg-surface: #181c23`): Cards, tables, and primary panels.
- **Basalt Rail** (`--bg-sidebar: #0d0f13`): Recessed staff navigation rail.
- **Basalt Elevated** (`--bg-subtle: #212630` / `--bg-hover: #2a303d`): Table headers, active controls, hover rows.
- **Chalk Primary** (`--text: #f0f2f5`): Primary text (15.3:1 on `#181c23`).
- **Chalk Secondary** (`--text-secondary: #bcc4d0`): Subtitles and labels (9.9:1 on `#181c23`).
- **Chalk Muted** (`--text-muted: #9aa3b2`): Captions and metadata (6.6:1 on `#181c23`, 5.8:1 on `#212630`).
- **Chalk Primary CTA** (`--btn-primary-bg: #edf1f5` with `#0f1318` text): High-visibility dark-mode primary action button (16.2:1 contrast).

### Semantic & BDU Timetable Session Cadence
| Role | Light Surface | Light Border / Accent | Light Foreground | Dark Surface | Dark Border / Accent | Dark Foreground |
|---|---|---|---|---|---|---|
| **Lecture (`Lec`)** | `#eef5fc` | `#256094` | `#163d61` | `#162638` | `#5aa9e6` | `#a5d3f7` |
| **Tutorial (`Tut`)** | `#edf7f1` | `#1e744e` | `#134a31` | `#132920` | `#4bc990` | `#9be8c2` |
| **Lab / Practical** | `#fdf5e7` | `#a66008` | `#693b04` | `#2c2112` | `#eba944` | `#f7cf86` |
| **Lunch Band** | `#eef1f5` | `rgba(19,24,32,0.12)` | `#4b5563` | `#1e232c` | `rgba(240,242,245,0.12)` | `#a8b2c2` |
| **Reserved Slot** | `#edf0f4` | `rgba(59,69,84,0.32)` | `#333d4b` | `#1f242d` | `rgba(240,242,245,0.26)` | `#c6ceda` |
| **Success** | `#ebf7f0` | `rgba(21,96,50,0.28)` | `#156032` | `rgba(87,207,150,0.14)` | `rgba(87,207,150,0.34)` | `#57cf96` |
| **Warning** | `#fdf4e7` | `rgba(133,69,6,0.30)` | `#854506` | `rgba(239,184,80,0.14)` | `rgba(239,184,80,0.34)` | `#efb850` |
| **Danger** | `#fceeed` | `rgba(176,32,22,0.28)` | `#b02016` | `rgba(245,124,124,0.15)` | `rgba(245,124,124,0.36)` | `#f57c7c` |

### Named Rules
**The Hue-Tinted Surface Rule.** On colored timetable cells and semantic alerts—especially in Dark mode—never render secondary metadata in flat neutral grey (`--text-muted`). Tint session badges and supporting lines from the cell's semantic foreground (`--lec-text`, `--tut-text`, `--lab-text`) or primary secondary ink (`--text-secondary`) so every instructor name and room code stays ≥ 5.5:1 against its cell background.

**The Square-Cell vs. Rounded-Card Accent Rule.** Inside the square-cornered BDU ledger table (`.bdu-grid td`, `border-radius: 0`), a crisp `3px` left accent border cleanly codes Lecture/Tutorial/Lab rows. On any rounded container (`border-radius > 0` such as `.agenda-card`, `.guide-strip`, or `.card`), one-sided accent borders are **strictly forbidden**—use a full tinted border (`1px solid var(--lec-card-border)`) paired with a tinted header band or leading pill badge.

---

## Typography

**Display & Page Titles:** `Source Serif 4` (self-hosted weights `500`, `600`, `700`; fallback `Georgia, Cambria, "Times New Roman", serif`). Carries institutional university gravity on hero headlines, page titles, and the staff login panel without sacrificing legibility.

**Body, UI & Tables:** `Source Sans 3` (self-hosted weights `400`, `500`, `600`, `700`; fallback `-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`). Engineered as a matched super-family to `Source Serif 4`, with open counters, unambiguous `I / l / 1` and `O / 0` differentiation for BDU course/room/student codes, and compact horizontal rhythm that prevents awkward wrapping inside 5- and 6-day timetable grids.

**Data & Codes:** `IBM Plex Mono` (self-hosted weights `400`, `500`, `600`; fallback `ui-monospace, SFMono-Regular, Consolas, monospace`). Strictly reserved for Ethiopian local clock bands (`2:00-2:50`), period codes (`P1`–`P10`), room codes (`NDC-11`), seeds, student IDs (`BDU1602534`), and keyboard hints—never used decoratively.

### Root & Type Scale (`html { font-size: 100%; }` → `1rem = 16px`)
Never override root `html` or `body` font-size below `16px`. Preserving `100%` honors browser zoom and user font-size preferences.

| Role | Font Family | Size (`rem` / `px`) | Weight | Line Height | Tracking | Selectors / Usage |
|---|---|---|---|---|---|---|
| **Display (Hero)** | Source Serif 4 | `clamp(2.25rem, 3.8vw, 3.125rem)` (36–50px) | 600 | 1.12 | `-0.025em` | `.hero-title`, `.auth-aside-title` |
| **Page Title (`h1`)** | Source Serif 4 | `1.875rem` (30px) / mobile `1.625rem` (26px) | 600 | 1.2 | `-0.02em` | `.page-title` on every public & staff page |
| **Section Heading (`h2`)** | Source Sans 3 | `1.25rem` (20px) | 700 | 1.3 | `-0.01em` | Portal band headings, major workspace dividers |
| **Card Title (`h2`/`h3`)** | Source Sans 3 | `1.125rem` (18px) | 600 | 1.35 | `-0.005em` | `.card-title`, `.modal-title`, `.empty-state-title` |
| **Body Lead** | Source Sans 3 | `1.125rem` (18px) | 400 | 1.6 | `0` | `.hero-lead` (measure capped at `56ch`) |
| **Body Default** | Source Sans 3 | **`1rem` (16px)** | 400 | 1.55 | `0` | `body`, `.page-subtitle`, `.alert`, prose (measure `45–72ch`) |
| **UI Control / Nav / Form** | Source Sans 3 | `0.9375rem` (15px) | 500–600 | 1.35 | `0` | `.btn`, `.input`, `.select`, `.nav-link`, `.site-nav-link`, `.field label`, `.data-table td` |
| **Compact Control / Grid Course** | Source Sans 3 | `0.875rem` (14px) | 500–600 | 1.35 | `0` | `.btn-sm`, `.tab-btn`, `.cell-course` (600), `.card-desc`, `.field-hint`, `.agenda-course` |
| **Metadata / Table Header / Times** | Source Sans 3 / Mono | `0.8125rem` (13px) | 500–600 | 1.35 | `0.005em` | `.badge`, `.data-table th`, `.cell-meta`, `.bdu-time-col`, `.section-chip`, `.agenda-time` |
| **Code Tag / Pill (Hard Floor)** | IBM Plex Mono / Sans | **`0.75rem` (12px)** | 500 | 1.3 | `0.01em` | `.cell-tag`, `.cell-room`, `.bdu-period-code`, `.kbd`, `.nav-placeholder-tag` |

### Named Rules
**The 12px Floor Rule.** No visible text element anywhere in the application may compute below `12px` (`0.75rem`), and ordinary body prose must remain at `16px` (`1rem`). All bold weights (`700`) are self-hosted so `<strong>` never triggers browser faux-bolding.

**The Dark-Mode Optical Compensation Rule.** Under `[data-theme="dark"]`, body copy increases line-height from `1.55` to `1.6` and adds `0.006em` tracking (and `0.01em` on dense table/grid text) to counter light-on-dark halation.

**The Smart Wrapping & Numerals Rule.** Headings (`h1`–`h4`) set `text-wrap: balance`; body paragraphs set `text-wrap: pretty`; every clock band, count, seed, penalty, and table number applies `font-variant-numeric: tabular-nums`.

---

## Layout

### Breakpoints & Containers
- **Public Shell (`.site-main`, `.site-header-inner`, `.site-footer-inner`):** Centered container, `max-width: 1280px`, `32px` horizontal padding on desktop (`16px` at `≤ 760px`).
- **Staff Workspace Shell (`.shell`):** `252px` sticky left sidebar (`220px` at `≤ 1024px`) + fluid main area (`max-width: 1440px`, `24px` desktop padding, `16px` mobile padding). Collapses to a slide-over drawer behind `Menu` at `≤ 820px`.
- **Primary Responsive Breakpoints:**
  - `1120px`: Asymmetric 2-column splits (`.workspace-split`, `.workbench-split`, `.portal-hero`, `.settings-layout`) stack to 1 column.
  - `1024px`: Sidebar narrows to `220px`.
  - `820px`: Staff sidebar becomes mobile slide-over drawer; Login split hides left aside.
  - `760px`: Public header switches to single-row `56px` mobile bar with collapsible menu drawer; Public timetable switches from desktop week grid to mobile day-by-day agenda; Staff topbar tightens.
  - `375px` (Minimum Phone Target): **Zero horizontal overflow (`scrollWidth <= clientWidth`)** on every public and staff route. Never apply inline `style={{ gridTemplateColumns: ... }}` overrides that defeat responsive CSS grids.

### Spacing Rhythm (Strict 4px / 8px Grid)
- Micro gaps (badge icon, tag row): `4px`–`6px`
- Tight group (label to input, form actions): `8px`–`12px`
- Card internal padding: `20px 24px` desktop, `16px` mobile
- Section vertical separation: `20px`–`24px` between workspace cards, `32px`–`48px` between major portal bands
- Heading rhythm: Always more vertical margin *above* a heading than below it.

### Print Layout (`@media print`)
- `@page { size: A4 landscape; margin: 10mm; }`
- Hides `.no-print` chrome (headers, sidebars, filter pickers, legends, edit controls).
- Forces `.public-desktop-grid` visible and `.public-mobile-agenda` hidden so students printing from mobile or desktop always receive the official BDU weekly matrix on crisp black-and-white lines.

---

## Elevation & Depth

ICMS relies on **tonal surface stepping and quiet hairlines** rather than heavy drop shadows.

- **Light Mode:** Canvas (`#f8f9fa`) → Card (`#ffffff`) with `1px solid rgba(19, 24, 32, 0.10)` hairline + whisper ambient shadow.
- **Dark Mode:** Canvas (`#131519`) → Card (`#181c23`) → Elevated (`#212630`) with `1px solid rgba(240, 242, 245, 0.10)` hairline and `inset 0 1px 0 rgba(255, 255, 255, 0.07)` top-edge catchlight.

### Shadow Vocabulary
- `--shadow-xs`: `0 1px 2px rgba(19, 24, 32, 0.05)` (light) / `none` (dark) — Cards, inputs, buttons.
- `--shadow-sm`: `0 2px 8px rgba(19, 24, 32, 0.07)` (light) / `0 2px 10px rgba(0, 0, 0, 0.36)` (dark) — Active cards, sticky bars, dropdowns.
- `--shadow-md`: `0 12px 32px rgba(19, 24, 32, 0.12)` (light) / `0 16px 40px rgba(0, 0, 0, 0.56)` (dark) — Modals, mobile drawers, floating drag HUD, spotlight tour bubbles.

---

## Shapes

- **Nested Corner Radius Scale:** `--radius-xs: 4px` (inline tags, kbd) · `--radius-sm: 6px` (badges, chips, inner tabs) · `--radius-md: 8px` (buttons, inputs, segmented tab track, tables) · `--radius-lg: 12px` (cards, alerts, agenda items, finder panel) · `--radius-xl: 16px` (modals, elevated portal panels).
- **Inner Radius Math:** When a control sits inside a padded track (e.g., `.tabs` with `8px` radius and `3px` padding), the inner `.tab-btn` uses `5px` radius so corners remain concentric.
- **Zero Nested Cards:** Never place a bordered `.card` or bordered box inside another bordered `.card`. Inside a card, separate subsections with `1px solid var(--border)` hairline dividers (`.card-divider`), subtle background bands (`.inset-band` without a heavy box shadow), or clean grid spacing.
- **Browser Surfaces:** `::selection` uses Nile Cobalt tint with legible ink; `caret-color` uses `--brand`; scrollbars use `scrollbar-width: thin` and themed thumb colors; `:focus-visible` renders a crisp `2px solid var(--focus-ring)` outline with `2px` offset.

---

## Components

Every class listed below is implemented in `web/src/styles/theme.css` and ready for Phase 3 page builders.

### 1. Public Header (`.site-header` — `PublicLayout.tsx`)
- **Desktop (`> 760px`):** Single `64px` sticky bar with `BrandMark`, `Bahir Dar University` title/subtitle, `Overview`, `Class Timetable`, `Exam Schedule`, optional `{headerActions}` (e.g. `Print`), theme toggle, and `Staff Sign In` / `Staff Portal`.
- **Mobile (`≤ 760px`):** Single `56px` sticky row (`flex-wrap: nowrap`) showing compact `BrandMark` + single-line `Bahir Dar University` and a `Menu` button (`data-testid="public-menu-btn"`). Tapping `Menu` expands the single `<nav id="public-site-nav">` as a clean dropdown drawer directly below the 56px bar—never wrapping into 3 sticky rows.

### 2. Direct Student Portal & Schedule Finder (`LandingPage.tsx`)
- **`.portal-hero`:** Asymmetric 2-column split (`minmax(0, 1.05fr) minmax(0, 1fr)` on desktop, 1 column ≤ 1120px). Left column: `h1.hero-title` (NO eyebrow kicker above it!), concise `.hero-lead`, and primary/secondary actions (`.hero-actions`). Right column: live interactive **`.finder-card`** letting students jump straight into Class Timetable or Exam Schedule by Faculty, Department, and Section.
- **`.finder-card`:** Elevated ledger panel with `.finder-header`, `.finder-tabs` (Class Timetable / Exam Schedule toggle), `.finder-fields` (Faculty / Department / Section selects), and full-width primary submit action (`Open Class Timetable` / `Open Exam Schedule`).
- **`.office-directory` & `.office-row`:** Clean hairline-ruled institutional directory below the hero listing active public & staff services (`Class Timetables`, `Exam Schedules`, `Timetable Officer Portal`) and upcoming campus modules (`Dormitory Allocation`, `Cafeteria Gate Check-In`) without boxed icon-grid SaaS cards or repeated "No login" banners.

### 3. Compact Collapsible Getting Started Strip (`GettingStartedGuide.tsx`)
- **`.guide-strip` (replaces heavy 180px/400px `.guide-panel`):** Full subtle `1px solid var(--border)` rounded card (`12px` radius, **zero** left-side accent bar!).
  - **`.guide-strip-bar`:** Compact single-row header (~48px) showing compass icon, title (`Getting started — Class Timetable`), progress pill (`data-testid="guide-progress-badge"`), compact inline next-step summary + action CTA (`data-testid="guide-action-btn"`), expand/collapse toggle (`Steps`), and `Hide` button (`data-testid="guide-hide-btn"`).
  - **`.guide-strip-drawer`:** Expandable checklist strip displaying the 6 `.guide-step` items and detailed instruction/recovery box (`data-testid="guide-next-box"`). Keeps `data-testid="getting-started-${flow}"` and all step `data-testid`s intact. When stuck (`state.isStuck`) or on first term (`completedCount === 0`), starts expanded; otherwise starts compact so the timetable grid and import workbench sit above the fold!

### 4. Inline Summary Ribbon (`.summary-ribbon` — `ExamSchedulePage.tsx` & Stats)
- Replaces oversized 110px `.stat-box` grids for single-digit metrics (`4 / 2 / 8 / 6`).
- **`.summary-ribbon`:** Single horizontal flex/grid strip (`padding: 12px 18px`, `border-radius: var(--radius-lg)`, `border: 1px solid var(--border)`, `background: var(--bg-surface)`) divided by `1px` hairlines between `.summary-ribbon-item` pairs (`.summary-ribbon-label` at `13px` muted + `.summary-ribbon-value` at `18px` semibold `tabular-nums`).

### 5. Responsive Toolbar & Control Grid (`.exam-generate-bar`, `.command-strip`)
- **`.exam-generate-bar`:** Responsive CSS grid (`grid-template-columns: minmax(180px, 240px) minmax(140px, 180px) auto`, collapsing cleanly to `1fr` on `≤ 720px`) — replaces the broken inline `style={{ gridTemplateColumns: ... }}` in `ExamSchedulePage.tsx` that caused 27px overflow at 375px!
- **`.public-filter-summary`:** Collapsible mobile filter summary pill bar for `/timetable` and `/exams` on `≤ 720px`, showing the currently selected `Dept · Section` with a `Change` toggle button so today's schedule starts immediately above the fold on 375px phones!

### 6. BDU 10-Period Class Grid & Mobile Day Agenda (`BduGrid.tsx`)
- **Desktop `.bdu-grid`:** Square ledger cells (`border-radius: 0`), `3px` left accent border for Lecture/Tutorial/Lab, `.cell-course` at `14px` weight `600`, `.cell-tags` with structured type pill + mono `.cell-room` (`12px` floor), `.cell-meta` at `13px` using hue-tinted/secondary foreground (never dim grey in dark mode).
- **Mobile `.agenda-card`:** Rounded `12px` card with **full** `1px` semantic border (`--lec-card-border` / `--tut-card-border` / `--lab-card-border` — **NO** one-sided left border!), subtle semantic surface tint, and `.agenda-card-header` showing Ethiopian time range (`13px` mono) on the left and a crisp session-type pill (`Lec` / `Tut` / `Lab`) on the right.

### 7. Public & Staff Exam Table (`.exam-schedule-table`)
- Wide `Time` column (`min-width: 170px`, `white-space: nowrap`) so `Morning (2:30-5:30 EC)` never wraps across 3 jagged lines.
- Hide empty `Day` column when no rows carry a weekday value.
- Mobile stacked exam list uses hairline-divided rows (`.exam-mobile-row`) inside a single container instead of nested bordered cards.

### 8. Settings Workspace & Sticky Save Bar (`TimetableSettingsPage.tsx`)
- **`.settings-layout`:** Balanced 2-column desktop card grid (`repeat(2, minmax(0, 1fr))` on `> 1120px`, full width for wide sections via `.settings-card-wide`) eliminating the 35% dead right whitespace.
- **`.sticky-save-bar`:** Fixed/sticky bottom action bar (`position: sticky; bottom: 16px; z-index: 40`) appearing when settings have unsaved changes, displaying dirty count, `Discard changes`, and `Save Settings` primary CTA so officers never hunt 1,800px down the page.

### 9. Staff Login Split Studio (`LoginPage.tsx`)
- Left `.auth-aside`: Architectural Nile-slate panel (`#0f1924` light / `#0b0e13` dark) with framed `BrandMark`, `Source Serif 4` headline, and hairline-ruled institutional capability rows (`.auth-pillars`) using semantic labels (`Workbook Import`, `Constraint Check`, `Official Release`) — **zero** decorative `01 / 02 / 03` numbering.
- Right `.auth-main`: Clean sign-in form with `16px` inputs (`height: 42px`), explicit placeholders, and accessible error banner.

### 10. Error Pages (`.error-shell`, `.error-card`, `.error-code` — `ErrorPages.tsx`)
- Centered ledger card with `Source Serif 4` display status code (`401`, `403`, `404`), clear role/recovery explanation, and direct return actions.

---

## Do's and Don'ts

### Do:
- **Do** keep `html { font-size: 100%; }` (`1rem = 16px`), body copy at `16px`, controls at `15px`, grid course titles at `14px`, metadata at `13px`, and never render any visible text below `12px` (`0.75rem`).
- **Do** bundle all font weights (`Source Serif 4` 500/600/700, `Source Sans 3` 400/500/600/700, `IBM Plex Mono` 400/500/600) offline via `@fontsource/*` in `web/src/main.tsx`.
- **Do** preserve every existing route, business rule, `data-testid`, `aria-label`, and role-permission contract tested by Vitest and Playwright.
- **Do** sync `/timetable` and `/exams` faculty/department/section filters to URL query parameters (`?faculty=...&dept=...&section=...`) so students can bookmark or share their schedule link.
- **Do** use full subtle borders + tinted headers/badges on rounded cards (`.agenda-card`, `.guide-strip`, `.finder-card`) and reserve `3px` left accent borders strictly for square-cornered `.bdu-grid td` table cells.
- **Do** use responsive CSS classes (`.exam-generate-bar`, `.form-grid`, `.settings-layout`) and verify zero horizontal overflow at `375px` mobile width.
- **Do** use `.summary-ribbon` for compact counts and `.sticky-save-bar` when forms have unsaved changes.
- **Do** tint secondary metadata on colored Light/Dark timetable cells from `--lec-text` / `--tut-text` / `--lab-text` or `--text-secondary` so dark-mode cells remain crisp and ≥ 4.5:1.

### Don't:
- **Don't** place an eyebrow or kicker label above any `h1` or section heading (banned by craft-floor; `.landing-kicker` is permanently deleted).
- **Don't** put a one-sided accent border (`border-left: 3px solid ...`) on any rounded card (`border-radius > 0`).
- **Don't** nest bordered cards inside bordered cards; use hairline dividers (`.card-divider`) or flat `.inset-band` rows instead.
- **Don't** use decorative `01 / 02 / 03` numbering on non-sequential lists (e.g., Login aside rows).
- **Don't** render oversized `.stat-box` metric tiles for trivial single-digit counts on `ExamSchedulePage`.
- **Don't** write inline `style={{ gridTemplateColumns: ... }}` on form toolbars that break 375px mobile layouts.
- **Don't** invent fake student numbers, marketing claims, or hardcoded dummy schedules on `/` when live public schedule APIs exist.
- **Don't** use `transition: all` or remove `:focus-visible` outlines.
