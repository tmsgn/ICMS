"""PDF and Excel export for validated placements.

The grid itself is built in ``app.layout`` so the PDF and the workbook use the
same spans.  Every public exporter validates first and refuses to produce a
file when the independent validator finds even one violation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (
    Flowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

from .engine.keys import normalize_key


def format_minutes(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
from .layout import (
    ROW_FLOOR_PT,
    band_minimum_heights,
    build_day_grid,
    build_room_display_map,
    build_resource_spans,
    distribute_band_heights,
    duplicate_room_display_names,
    ethiopian_range,
    format_room_display,
    grid_to_matrix,
    section_display,
)
from .engine.models import ImportData, Placement, Section, Session
from .engine.rules import booked_teachers, day_name, is_lab_session
from .engine.validator import ValidationReport, validate

PAGE = landscape(A4)
PAGE_WIDTH, PAGE_HEIGHT = PAGE
MARGIN_LEFT = 18
MARGIN_RIGHT = 18
MARGIN_TOP = 22
MARGIN_BOTTOM = 28
CONTENT_WIDTH = PAGE_WIDTH - MARGIN_LEFT - MARGIN_RIGHT
CONTENT_HEIGHT = PAGE_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM
TIME_COLUMN_WIDTH = 58.0
PDF_FONT = "Helvetica"
PDF_FONT_BOLD = "Helvetica-Bold"
MAX_CELL_FONT = 8.5
MIN_CELL_FONT = 5.5

HEADER_BG = colors.HexColor("#1F3864")
DAY_BG = colors.HexColor("#D9E2F3")
SUB_BG = colors.HexColor("#EDF2FA")
TIME_BG = colors.HexColor("#F2F2F2")
LUNCH_BG = colors.HexColor("#D9D9D9")
GRID_COLOR = colors.HexColor("#8EA9DB")
TYPE_TINTS = {
    "lecture": colors.HexColor("#DEEAF6"),
    "tutorial": colors.HexColor("#E2EFDA"),
    "lab": colors.HexColor("#FCE4D6"),
    "prac": colors.HexColor("#FCE4D6"),
    "practical": colors.HexColor("#FCE4D6"),
}

XLSX_TYPE_TINTS = {
    "lecture": "DEEAF6",
    "tutorial": "E2EFDA",
    "lab": "FCE4D6",
    "prac": "FCE4D6",
    "practical": "FCE4D6",
}
XLSX_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
XLSX_DAY_FILL = PatternFill("solid", fgColor="D9E2F3")
XLSX_SUB_FILL = PatternFill("solid", fgColor="EDF2FA")
XLSX_TIME_FILL = PatternFill("solid", fgColor="F2F2F2")
XLSX_LUNCH_FILL = PatternFill("solid", fgColor="D9D9D9")
XLSX_THIN = Side(style="thin", color="8EA9DB")
XLSX_BORDER = Border(left=XLSX_THIN, right=XLSX_THIN, top=XLSX_THIN, bottom=XLSX_THIN)


class ExportRefused(ValueError):
    """The independent validator found problems, so no file was produced."""

    def __init__(self, report: ValidationReport):
        self.report = report
        first = report.violations[0] if report.violations else None
        detail = (
            f" First: [{first.kind}] {first.message}" if first is not None else ""
        )
        super().__init__(
            f"Export refused: the timetable has {len(report.violations)} "
            f"validator violation(s).{detail}"
        )


@dataclass(frozen=True)
class ExportOptions:
    sections: bool = True
    teachers: bool = False
    rooms: bool = False

    @property
    def any_selected(self) -> bool:
        return self.sections or self.teachers or self.rooms

    @classmethod
    def from_scope(cls, scope: str) -> "ExportOptions":
        """Build options from scope string: full, sections, teachers, or rooms."""
        key = scope.strip().lower()
        mapping = {
            "full": cls(sections=True, teachers=True, rooms=True),
            "sections": cls(sections=True, teachers=False, rooms=False),
            "teachers": cls(sections=False, teachers=True, rooms=False),
            "rooms": cls(sections=False, teachers=False, rooms=True),
        }
        if key not in mapping:
            raise ValueError(
                f"Invalid export scope {scope!r}. Expected one of: full, sections, teachers, rooms."
            )
        return mapping[key]


_HONORIFIC_PATTERN = r"(?:dr|doctor|prof|professor|mr|mrs|ms|miss|eng|engineer|ato|w/ro|w/t)"
_HONORIFIC_PREFIX_RE = re.compile(rf"^{_HONORIFIC_PATTERN}\.?(?:\s+|$)", re.IGNORECASE)
_HONORIFIC_ONLY_RE = re.compile(rf"^{_HONORIFIC_PATTERN}\.?$", re.IGNORECASE)
_ROOM_TYPE_ACRONYMS = frozenset({"it", "ict", "gis", "ai", "cad", "vr", "3d", "av"})


def format_teacher_label(name: str, title: str | None) -> tuple[str, str | None]:
    """Return ``(display_name, role_suffix)`` with honorific titles deduplicated.

    Prevents duplicates like ``"Dr. Name | Dr."`` and prevents a conflicting
    title column (e.g. ``"Dr."``) from overriding an honorific already present
    in the name (e.g. ``"Prof. Name"``).
    """
    clean_name = " ".join((name or "").split())
    clean_title = " ".join((title or "").split())
    if not clean_title:
        return clean_name, None
    if _HONORIFIC_ONLY_RE.match(clean_title):
        if _HONORIFIC_PREFIX_RE.match(clean_name):
            return clean_name, None
        return f"{clean_title} {clean_name}", None
    # Non-honorific rank/role (e.g. "Lecturer", "Assistant Professor"): avoid duplicating if already in name.
    norm_name = clean_name.casefold().replace(".", "")
    norm_title = clean_title.casefold().replace(".", "")
    if norm_title and norm_title in norm_name:
        return clean_name, None
    return clean_name, clean_title


def format_teacher_header(
    name: str, title: str | None, period_count: int, *, has_sessions: bool
) -> tuple[str, str]:
    """Return ``(bookmark_label, full_header_text)`` for a teacher PDF page."""
    display_name, role_suffix = format_teacher_label(name, title)
    parts = [f"Teacher: {display_name}"]
    if role_suffix:
        parts.append(role_suffix)
    parts.append(f"{period_count} scheduled period(s)")
    if not has_sessions:
        parts.append("no scheduled sessions")
    return display_name, " | ".join(parts)


def format_room_type(room_type: str | None) -> str:
    """Format snake_case room types as Title Case words (e.g. 'Advanced Programming Lab')."""
    raw = (room_type or "").strip()
    if not raw:
        return ""
    tokens = [tok for tok in re.split(r"[\s_\-]+", raw) if tok]
    formatted: list[str] = []
    for tok in tokens:
        if tok.casefold() in _ROOM_TYPE_ACRONYMS:
            formatted.append(tok.upper())
        else:
            formatted.append(tok.capitalize())
    return " ".join(formatted)


def format_room_header(room, *, display_label: str | None = None) -> str:
    """Format room PDF page header without snake_case room types or empty pipes."""
    room_label = (display_label or "").strip() or room.code
    parts = [f"Room: {room_label}"]
    building = (getattr(room, "building", "") or "").strip()
    if building:
        parts.append(building)
    room_type_label = format_room_type(getattr(room, "room_type", ""))
    if room_type_label:
        parts.append(room_type_label)
    parts.append(f"capacity {room.capacity}")
    return " | ".join(parts)


class _BookmarkFlowable(Flowable):
    """Zero-size flowable registering a PDF outline entry (and optional section header)."""

    width = 0
    height = 0

    def __init__(
        self,
        key: str,
        title: str,
        *,
        group_title: str | None = None,
        show_outline: bool = False,
    ) -> None:
        super().__init__()
        self.key = key
        self.title = title
        self.group_title = group_title
        self.show_outline = show_outline

    def wrap(self, _availWidth, _availHeight):
        return (0, 0)

    def draw(self) -> None:
        if self.show_outline:
            self.canv.showOutline()
        if self.group_title:
            group_key = f"grp_{re.sub(r'[^a-z0-9]+', '_', self.group_title.lower())}"
            self.canv.bookmarkPage(group_key)
            self.canv.addOutlineEntry(
                self.group_title, group_key, level=0, closed=False
            )
        self.canv.bookmarkPage(self.key)
        self.canv.addOutlineEntry(self.title, self.key, level=1)


# --------------------------------------------------------------------------- text


def _sessions(data: ImportData) -> dict[str, Session]:
    return {normalize_key(session.code): session for session in data.sessions}


def _course_name(data: ImportData, session: Session) -> str:
    course = data.courses.get(normalize_key(session.course_code))
    return course.name if course is not None else session.name


def _short_type(session: Session) -> str:
    return {
        "lecture": "Lec",
        "tutorial": "Tut",
        "lab": "Lab",
        "prac": "Prac",
        "practical": "Prac",
        "lec_tut": "Lec & Tut",
    }.get(session.session_type.casefold(), session.session_type.title())


def _type_tint(session: Session) -> colors.Color:
    return TYPE_TINTS.get(
        session.session_type.casefold(), colors.HexColor("#F2F2F2")
    )


def section_info(section: Section) -> str:
    return (
        f"{section.code} | {section.program} | Year {section.year} | "
        f"{section.enrollment} students"
    )


def _room_display(data: ImportData, code: str) -> str:
    room = data.rooms.get(normalize_key(code))
    if room is None:
        return code
    dups = duplicate_room_display_names(data.rooms)
    return format_room_display(room.code, room.display_name, dups)


def _section_display_name(data: ImportData, section_code: str) -> str:
    section = data.sections.get(normalize_key(section_code))
    if section is not None and section.display_name:
        return section.display_name
    return section_code


def section_cell_lines(
    data: ImportData, session: Session, placement: Placement, section: Section
) -> list[str]:
    course = _course_name(data, session)
    teacher = ", ".join(session.teachers)
    room_code = placement.room_code
    if is_lab_session(session):
        # Lab/Prac: Course(bold) / Lab|Prac / G1|G2 / Room display name / Teacher(assistant)
        lines = [course, _short_type(session)]
        if session.scope == "group" and session.group:
            lines.append(session.group)
        lines.append(_room_display(data, room_code))
        lines.append(teacher)
        return lines
    # Lecture/tutorial/lec_tut: Course / Lec|Tut|Lec & Tut / Teacher / Room code
    type_line = _short_type(session)
    others = [
        _section_display_name(data, code)
        for code in session.section_codes
        if normalize_key(code) != normalize_key(section.code)
    ]
    lines = [course, type_line, teacher, room_code]
    if others:
        lines.append("(with " + ", ".join(others) + ")")
    return lines


def teacher_cell_lines(
    data: ImportData, session: Session, placement: Placement
) -> list[str]:
    sections = ", ".join(
        _section_display_name(data, code) for code in session.section_codes
    )
    if session.scope == "group" and session.group:
        sections += f" {session.group}"
    return [
        _course_name(data, session),
        sections,
        _short_type(session),
        _room_display(data, placement.room_code),
    ]


def room_cell_lines(
    data: ImportData, session: Session, placement: Placement
) -> list[str]:
    sections = ", ".join(
        _section_display_name(data, code) for code in session.section_codes
    )
    if session.scope == "group" and session.group:
        sections += f" {session.group}"
    return [
        _course_name(data, session),
        sections,
        _short_type(session),
        ", ".join(session.teachers),
    ]


def _wrap_text(text: str, font_name: str, size: float, width: float) -> list[str]:
    text = " ".join(text.split())
    if not text:
        return [""]
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        candidate = f"{current} {word}".strip()
        if stringWidth(candidate, font_name, size) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        while stringWidth(word, font_name, size) > width:
            cut = len(word)
            while cut > 1 and stringWidth(word[:cut], font_name, size) > width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        lines.append(current)
    return lines or [""]


def _ellipsize(text: str, font_name: str, size: float, width: float) -> str:
    """REMOVED: Stage 7 never truncates cell text with '...'. Kept for compat; no-op."""
    return text


def _fit_paragraph(
    components: list[str],
    width: float,
    height: float,
    *,
    max_font: float = 10.0,
    min_font: float = 6.0,
    color: colors.Color = colors.black,
    bold: bool = False,
    align: int = TA_LEFT,
) -> Paragraph:
    """Wrap + shrink until fit; NEVER truncate with '...'. Returns Paragraph."""
    return _fit_paragraph_report(
        components, width, height, max_font=max_font, min_font=min_font,
        color=color, bold=bold, align=align,
    )[0]


def _fit_paragraph_report(
    components: list[str],
    width: float,
    height: float,
    *,
    max_font: float = 10.0,
    min_font: float = 6.0,
    color: colors.Color = colors.black,
    bold: bool = False,
    align: int = TA_LEFT,
) -> tuple[Paragraph, bool]:
    """Choose LARGEST font 10..6 that fits width+height; wrap; no ellipsis.

    Returns (paragraph, fits).  If nothing fits at min_font, render at min_font
    anyway and return fits=False (caller records a 'Cell crowded' warning).
    """
    width = max(8.0, width)
    height = max(6.0, height)
    font_name = PDF_FONT_BOLD if bold else PDF_FONT
    sizes = [max_font - 0.5 * step for step in range(int((max_font - min_font) / 0.5) + 1)]
    last_paragraph: Paragraph | None = None
    for size in sizes:
        leading = size * 1.15
        lines: list[str] = []
        for component in components:
            lines.extend(_wrap_text(component, font_name, size, width))
        style = ParagraphStyle(
            "cell", fontName=font_name, fontSize=size, leading=leading,
            textColor=color, alignment=align, spaceBefore=0, spaceAfter=0,
        )
        paragraph = Paragraph("<br/>".join(escape(line) for line in lines), style)
        paragraph.wrap(width, height)
        last_paragraph = paragraph
        if paragraph.height <= height + 0.1:
            return paragraph, True
    # print anyway at min_font; nothing truncated
    return last_paragraph, False  # type: ignore[return-value]


def _time_lines(
    start: int, end: int, *, ethiopian: bool
) -> list[str]:
    lines = [f"{format_minutes(start)}-{format_minutes(end)}"]
    if ethiopian:
        lines.append(ethiopian_range(start, end))
    return lines


def _lunch_label(start: int, end: int, *, ethiopian: bool) -> str:
    label = f"LUNCH  {format_minutes(start)}-{format_minutes(end)}"
    if ethiopian:
        label += f"  Â·  {ethiopian_range(start, end)}"
    return label


# ---------------------------------------------------------------------------- pdf


def _row_heights(
    data: ImportData, header_heights: list[float]
) -> tuple[list[float], float]:
    teaching = len(data.teaching_blocks)
    lunch = len(data.time_blocks) - teaching
    lunch_height = 22.0 if lunch else 0.0
    available = (
        CONTENT_HEIGHT - sum(header_heights) - lunch * lunch_height - 8.0
    )
    teaching_height = min(
        42.0, max(12.0, available / max(1, teaching))
    )
    block_heights = [
        teaching_height if block.kind == "teaching" else lunch_height
        for block in data.time_blocks
    ]
    if sum(header_heights) + sum(block_heights) > CONTENT_HEIGHT + 0.1:
        raise ValueError(
            "This workbook has too many time blocks to fit one section on "
            "one page. Shorten the day or split the timetable."
        )
    return [*header_heights, *block_heights], teaching_height


def _base_table_style() -> list[tuple[object, ...]]:
    return [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.35, GRID_COLOR),
        ("BOX", (0, 0), (-1, -1), 0.8, HEADER_BG),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]




PDF_FONT = "Times-Roman"
PDF_FONT_BOLD = "Times-Bold"


# ---------------------------------------------------------------------------
# Stage 8 cleaner cells: ONE font size per page, bold course name in every
# entry, ~4 pt gap between stacked entries.
# ---------------------------------------------------------------------------

ENTRY_GAP_LINES = 1  # one blank line between stacked entries (~4 pt at 6 pt+)
PAGE_FONT_MAX = 11.0  # Stage 9: largest font tried is 11 pt (down to 6 pt)
PAGE_FONT_MIN = 6.0
CROWDED_CELL_FONT_MIN = 4.2
CELL_PADDING = 4.0
DEFAULT_CELL_HPAD = 3.0
DEFAULT_CELL_VPAD = 2.0
CROWDED_CELL_HPAD = 2.0
CROWDED_CELL_VPAD = 1.5
CELL_HEIGHT_SAFETY_PT = 1.6
CELL_WIDTH_SAFETY_PT = 1.4
FRAME_VPAD_TOTAL = 12.0  # ReportLab SimpleDocTemplate default top+bottom frame padding
ENTRY_GAP_PT = 4.0  # ~4 pt between stacked entries
# Stage 9 fixed header sizes (do NOT shrink with table text)
TITLE_FONT = 14.0
SECTION_FONT = 11.0
DAY_FONT = 10.0
TIME_FONT = 9.0
PAGE_FONT_STEP = 0.5


def _split_entries(lines: list[str]) -> list[list[str]]:
    """Split a cell's line list on blank separator lines into entries."""
    entries: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.strip() == "":
            if current:
                entries.append(current)
                current = []
        else:
            current.append(line)
    if current:
        entries.append(current)
    return entries


def _wrap_font(text: str, font_name: str, size: float, width: float) -> list[str]:
    """Word-wrap one component at ``size`` for ``font_name``; no truncation."""
    return _wrap_text(text, font_name, size, width)


def _wrapped_lines(
    lines: list[str], size: float, width: float, *, session_cell: bool
) -> list[tuple[str, bool]]:
    """Wrap all lines; return (text, bold) pairs with blank-line separators.

    Stage 8: the first line of EVERY entry (the course name) is bold in session
    cells; entries are separated by one blank line (~4 pt at 6 pt).
    """
    width = max(8.0, width)
    out: list[tuple[str, bool]] = []
    entries = _split_entries(lines) if session_cell else [[x for x in lines if x.strip() != ""]]
    for entry_index, entry in enumerate(entries):
        if entry_index:
            out.append(("", False))  # visual separation between stacked entries
        for line_index, line in enumerate(entry):
            bold = session_cell and line_index == 0  # course name bold
            font = PDF_FONT_BOLD if bold else PDF_FONT
            for wrapped in _wrap_font(line, font, size, width):
                out.append((wrapped, bold))
    return out or [("", False)]


def _measure_height(wrapped: list[tuple[str, bool]], size: float) -> float:
    leading = size * 1.15
    return len(wrapped) * leading


def _cell_need(lines: list[str], size: float, width: float, *, session_cell: bool) -> float:
    """Height a cell needs at ``size``: all lines, wrapping, bold course, ~4 pt gaps."""
    wrapped = _wrapped_lines(lines, size, width, session_cell=session_cell)
    return _measure_height(wrapped, size) + CELL_PADDING


def _cell_fits(
    lines: list[str], size: float, width: float, height: float, *, session_cell: bool, bold: bool = False
) -> bool:
    font_name = PDF_FONT_BOLD if bold else PDF_FONT
    width = max(8.0, width)
    if bold:  # headers: whole cell bold
        wrapped: list[tuple[str, bool]] = []
        for line in [x for x in lines if x.strip() != ""]:
            wrapped.extend((w, True) for w in _wrap_font(line, font_name, size, width))
        text = wrapped
    else:
        text = _wrapped_lines(lines, size, width, session_cell=session_cell)
    return _measure_height(text, size) <= max(6.0, height - CELL_PADDING) + 0.1


def _markup(wrapped: list[tuple[str, bool]]) -> str:
    parts = [f"<b>{escape(text)}</b>" if bold and text else escape(text) for text, bold in wrapped]
    return "<br/>".join(parts)


@dataclass(frozen=True)
class _Cell:
    r: int
    c: int
    lines: list[str]
    width: float
    height: float
    is_header: bool
    session_cell: bool
    center: bool
    rowspan: int = 1
    colspan: int = 1
    start_block: int = 0
    end_block: int = 0


def _cell_width(c: int, colspan: int, day_width: float) -> float:
    base = TIME_COLUMN_WIDTH if c == 0 else day_width
    return base * colspan - 6


def _collect_session_cells(full, grid, day_width: float, header_rows: int) -> list[_Cell]:
    """Session cells (not headers) used to size the page."""
    cells: list[_Cell] = []
    for cell in grid.cells:
        if cell.kind != "session":
            continue
        r = header_rows + cell.start_block
        c = 1 + cell.col
        lines = [str(x) for x in (full[r][c] if isinstance(full[r][c], list) else [])]
        if not any(str(x).strip() != "" for x in lines):
            continue
        width = (day_width - 6) * max(1, cell.colspan)
        cells.append(
            _Cell(
                r=r, c=c, lines=lines, width=max(8.0, width), height=0.0,
                is_header=False, session_cell=True, center=False,
                rowspan=max(1, cell.rowspan), colspan=max(1, cell.colspan),
                start_block=cell.start_block, end_block=cell.end_block,
            )
        )
    return cells


def _row_groups(data: ImportData) -> list[tuple[str, list[int]]]:
    from .layout import row_groups

    return row_groups(data)


def _page_layout(
    data: ImportData,
    grid,
    session_cells: list[_Cell],
    available_teaching: float,
    header_height: float,
    lunch_height: float,
    header_rows: int,
    n_rows: int,
):
    """Stage 9/9.1: choose ONE page font size + VARIABLE per-band heights.

    At a trial font size, compute the height every band needs (all lines of all
    stacked entries, wrapping, bold course, ~4 pt gap; cells spanning bands
    split their need across spanned bands).  Every period row also has a hard
    floor (``ROW_FLOOR_PT``) so the fixed 9 pt time label always fits.  The
    largest size 11..6 pt whose sum of band heights (floors included) fits the
    page is chosen.  Leftover height is then shared by ALL teaching bands in
    proportion to their period count, with the row/empty-band caps from
    ``distribute_band_heights``; rows of one band share the band height
    equally.
    """
    groups = _row_groups(data)
    n_groups = len(groups)
    block_to_group: dict[int, int] = {}
    for gi, (_kind, members) in enumerate(groups):
        for member in members:
            block_to_group[member] = gi
    lunch_groups = {gi for gi, (kind, _g) in enumerate(groups) if kind == "lunch"}
    row_counts = [
        0 if gi in lunch_groups else len(members) for gi, (_kind, members) in enumerate(groups)
    ]

    def cell_groups(cell: _Cell) -> list[int]:
        ids = []
        for block in range(cell.start_block, max(cell.start_block + 1, cell.end_block)):
            gi = block_to_group.get(block)
            if gi is not None and gi not in lunch_groups:
                ids.append(gi)
        return sorted(set(ids))

    def content_needs(size: float) -> tuple[list[float], list[bool]]:
        need = [0.0] * n_groups
        content_flag = [False] * n_groups
        for cell in session_cells:
            req = _cell_need(cell.lines, size, cell.width, session_cell=True)
            spanned = cell_groups(cell)
            if not spanned:
                continue
            share = req / len(spanned)
            for gi in spanned:
                content_flag[gi] = True
                need[gi] = max(need[gi], share)
        return need, content_flag

    page_size = PAGE_FONT_MIN
    chosen_row_heights: list[float] | None = None
    size = PAGE_FONT_MAX
    while size >= PAGE_FONT_MIN - 1e-9:
        need, content_flag = content_needs(size)
        minimum = band_minimum_heights(need, row_counts, lunch_groups, ROW_FLOOR_PT)
        teaching_total = sum(minimum[gi] for gi in range(n_groups) if gi not in lunch_groups)
        if teaching_total <= available_teaching + 0.1 or size <= PAGE_FONT_MIN + 1e-9:
            page_size = size
            chosen_row_heights = distribute_band_heights(
                need,
                content_flag,
                row_counts,
                lunch_groups,
                available_teaching,
                ROW_FLOOR_PT,
            )
            break
        size -= PAGE_FONT_STEP

    if chosen_row_heights is None:  # defensive fallback at the minimum size
        need, content_flag = content_needs(PAGE_FONT_MIN)
        chosen_row_heights = distribute_band_heights(
            need,
            content_flag,
            row_counts,
            lunch_groups,
            available_teaching,
            ROW_FLOOR_PT,
        )

    # per-band group -> row_heights per body row; lunch fixed
    body_heights = [0.0] * (n_rows - header_rows)
    for gi, (kind, members) in enumerate(groups):
        h = lunch_height if kind == "lunch" else chosen_row_heights[gi]
        share = h / len(members)
        for member in members:
            if 0 <= member < len(body_heights):
                body_heights[member] = share
    row_heights = [header_height, header_height, *body_heights][:n_rows]
    return page_size, row_heights


def _collect_render_cells(
    full, merges, day_width, session_positions, header_rows, n_cols, row_heights, body_min
) -> list[_Cell]:
    cells: list[_Cell] = []
    n_rows = len(full)
    for r in range(n_rows):
        is_header = r < header_rows
        for c in range(n_cols):
            content = full[r][c]
            if not isinstance(content, list):
                continue
            lines = [str(x) for x in content]
            if not any(str(x).strip() != "" for x in lines):
                full[r][c] = ""
                continue
            rowspan = 1
            colspan = 1
            for (mc0, mr0, mc1, mr1) in merges:
                if mr0 == r and mc0 == c:
                    rowspan = mr1 - mr0 + 1
                    colspan = mc1 - mc0 + 1
            width = _cell_width(c, colspan, day_width)
            if rowspan > 1:
                cell_height = sum(row_heights[r: r + rowspan]) - 4
            else:
                cell_height = row_heights[r] - 4 if r < len(row_heights) else body_min - 4
            cells.append(
                _Cell(
                    r=r, c=c, lines=lines, width=max(8.0, width), height=max(6.0, cell_height),
                    is_header=is_header, session_cell=(r, c) in session_positions,
                    center=is_header or c == 0, rowspan=rowspan, colspan=colspan,
                )
            )
    return cells


def _measure_title_reserve(data: ImportData, *, faculty_name: str | None = None) -> float:
    """Measure exact vertical space consumed by org line + title above the table."""
    avail_w = CONTENT_WIDTH - 12.0
    total = 0.0
    if faculty_name and faculty_name.strip():
        org_style = ParagraphStyle(
            "stageorg_measure", fontName=PDF_FONT_BOLD, fontSize=9, leading=11,
            textColor=colors.HexColor("#1F3864"), alignment=TA_CENTER, spaceAfter=1,
        )
        p_org = Paragraph(escape(f"Bahir Dar University — {faculty_name.strip()}"), org_style)
        _, h_org = p_org.wrap(avail_w, 1000)
        total += h_org + 1.0
    title_style = ParagraphStyle(
        "stagetitle_measure", fontName=PDF_FONT_BOLD, fontSize=TITLE_FONT, leading=TITLE_FONT + 2,
        textColor=colors.black, alignment=TA_CENTER, spaceAfter=4,
    )
    p_title = Paragraph(escape(data.settings.title), title_style)
    _, h_title = p_title.wrap(avail_w, 1000)
    total += h_title + 4.0
    return total + FRAME_VPAD_TOTAL + 4.0


def _build_measured_paragraph(
    lines: list[str],
    size: float,
    col_width_sum: float,
    *,
    session_cell: bool,
    is_header: bool,
    bold: bool,
    align: int,
    hpad: float,
    vpad: float,
    leading_factor: float = 1.15,
) -> tuple[Paragraph, float]:
    """Wrap cell text cleanly inside padding, measure true ReportLab height + safety."""
    avail_w = max(8.0, col_width_sum - 2.0 * hpad - CELL_WIDTH_SAFETY_PT)
    font_name = PDF_FONT_BOLD if bold else PDF_FONT
    leading = size * leading_factor
    style_obj = ParagraphStyle(
        "cell",
        fontName=font_name,
        fontSize=size,
        leading=leading,
        textColor=colors.black,
        alignment=align,
        spaceBefore=0,
        spaceAfter=0,
        splitLongWords=1,
    )
    if is_header or bold:
        wrapped = [
            (w, True)
            for line in (x for x in lines if str(x).strip() != "")
            for w in _wrap_font(str(line), font_name, size, avail_w)
        ]
        markup = "<br/>".join(escape(text) for text, _ in wrapped)
    else:
        wrapped = _wrapped_lines(
            [str(x) for x in lines], size, avail_w, session_cell=session_cell
        )
        markup = _markup(wrapped)
    para = Paragraph(markup, style_obj)
    wrap_w = max(8.0, col_width_sum - 2.0 * hpad - 0.6)
    _, p_height = para.wrap(wrap_w, 1000.0)
    # Include font descender/ascender slack beyond ReportLab's leading box so
    # PyMuPDF text span bboxes never cross horizontal cell borders.
    glyph_slack = max(0.0, (1.14 - leading_factor) * size)
    required_h = p_height + 2.0 * vpad + CELL_HEIGHT_SAFETY_PT + glyph_slack
    return para, required_h


def _reclaim_slack_and_grow(
    row_heights: list[float],
    min_row_heights: list[float],
    span_constraints: list[tuple[int, int, float]],
    header_rows: int,
    max_total_height: float,
) -> tuple[list[float], bool]:
    """Grow rows to satisfy every cell constraint while keeping total <= max_total_height.

    Returns ``(new_row_heights, all_fit)``.
    """
    heights = list(row_heights)
    n_rows = len(heights)
    mins = [max(0.0, min_row_heights[i]) for i in range(n_rows)]

    # 1. Enforce per-row floors first.
    for r in range(n_rows):
        if heights[r] < mins[r]:
            heights[r] = mins[r]

    # 2. Enforce multi-row span constraints (shortest spans first so 1-row cells win).
    ordered = sorted(span_constraints, key=lambda item: (item[1] - item[0], item[0]))
    for r0, r1, req_h in ordered:
        r0 = max(0, min(r0, n_rows - 1))
        r1 = max(r0 + 1, min(r1, n_rows))
        cur = sum(heights[r0:r1])
        deficit = req_h - cur
        if deficit > 1e-4:
            span_len = r1 - r0
            extra = deficit / span_len
            for r in range(r0, r1):
                heights[r] += extra

    # 3. If total exceeds max_total_height, reclaim slack from body rows (and never break constraints).
    total = sum(heights)
    if total > max_total_height + 1e-4:
        excess = total - max_total_height
        # Compute safe floor for each row accounting for single-row constraints.
        safe_floor = list(mins)
        for r0, r1, req_h in ordered:
            if r1 - r0 == 1 and r0 < n_rows:
                safe_floor[r0] = max(safe_floor[r0], req_h)
        # Reclaim iteratively so multi-row span constraints are preserved as much as possible.
        for _ in range(4):
            total = sum(heights)
            excess = total - max_total_height
            if excess <= 1e-4:
                break
            body_indices = [r for r in range(header_rows, n_rows)]
            slack_by_row = {r: max(0.0, heights[r] - safe_floor[r]) for r in body_indices}
            # Reduce row slack for any multi-row constraint that would break
            total_slack = sum(slack_by_row.values())
            if total_slack <= 1e-4:
                break
            take_ratio = min(1.0, excess / total_slack)
            for r in body_indices:
                heights[r] -= slack_by_row[r] * take_ratio
            # Restore any multi-row span that dipped below its requirement.
            for r0, r1, req_h in ordered:
                if r1 - r0 <= 1:
                    continue
                cur = sum(heights[r0:r1])
                if cur < req_h - 1e-4:
                    add_each = (req_h - cur) / (r1 - r0)
                    for r in range(r0, r1):
                        heights[r] += add_each
                    # Re-mark these rows as tight on next pass by updating safe_floor proportionally
                    for r in range(r0, r1):
                        safe_floor[r] = max(safe_floor[r], heights[r])

    # Check whether both page budget AND every span constraint are satisfied.
    page_ok = sum(heights) <= max_total_height + 0.1
    cells_ok = all(
        sum(heights[r0:r1]) >= req_h - 0.1 for r0, r1, req_h in ordered
    )
    return heights, (page_ok and cells_ok)


def _grid_table(
    data: ImportData,
    grid,
    *,
    header_heights: list[float] | None = None,
    body_min: float = 30.0,
    header_height: float = 22.0,
    lunch_height: float = 22.0,
    crowded: list[str] | None = None,
    title_reserve: float | None = None,
) -> Table:
    """Stage 7/8/9 table with exact ReportLab height measurement and zero cell overflow.

    Row 1: 'Time' merged vertically across first two rows | section display
    merged across days. Row 2: day names. Every period its own Time row.
    'Lunch break' full-width merged ~22 pt. Table stretches to fill page
    height. Measures every cell's actual ReportLab ``Paragraph.wrap`` height,
    grows tight rows by reclaiming slack from empty/tall rows, and adaptively
    steps down font size / leading on crowded single-period cells so NOTHING is
    truncated and EVERY entity stays on 1 landscape page with zero border crossing.
    """
    matrix, merges = grid_to_matrix(grid, header_rows=2)
    n_rows = len(matrix)
    n_cols = 1 + len(grid.columns)
    day_width = (CONTENT_WIDTH - TIME_COLUMN_WIDTH) / max(1, len(grid.columns))
    col_widths = [TIME_COLUMN_WIDTH] + [day_width] * len(grid.columns)

    full: list[list[object]] = [list(row) for row in matrix]
    style: list[tuple[object, ...]] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.black),
        ("LEFTPADDING", (0, 0), (-1, -1), DEFAULT_CELL_HPAD),
        ("RIGHTPADDING", (0, 0), (-1, -1), DEFAULT_CELL_HPAD),
        ("TOPPADDING", (0, 0), (-1, -1), DEFAULT_CELL_VPAD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), DEFAULT_CELL_VPAD),
    ]

    # 'Time' merged vertically across first two rows
    style.append(("SPAN", (0, 0), (0, 1)))
    full[1][0] = ""

    # shift grid merges (section row0 + lunch + session) from grid_to_matrix
    for (c0, r0, c1, r1) in merges:
        style.append(("SPAN", (c0, r0), (c1, r1)))

    # ---- Stage 9 VARIABLE band heights + fixed headers + one page font size ----
    header_rows = 2
    n_lunch = sum(1 for t in grid.rows if t.kind == "lunch")
    effective_title_reserve = title_reserve if title_reserve is not None else 46.0
    max_table_height = max(120.0, CONTENT_HEIGHT - effective_title_reserve)
    available = (
        max_table_height
        - header_rows * header_height - n_lunch * lunch_height
    )
    session_positions = {
        (header_rows + cell.start_block, 1 + cell.col)
        for cell in grid.cells
        if cell.kind == "session"
    }
    reserved_positions = {
        (header_rows + cell.start_block, 1 + cell.col)
        for cell in grid.cells
        if cell.kind == "reserved"
    }
    for r_res, c_res in reserved_positions:
        style.append(("BACKGROUND", (c_res, r_res), (c_res, r_res), colors.HexColor("#F3F4F6")))
        style.append(("VALIGN", (c_res, r_res), (c_res, r_res), "MIDDLE"))
    # session cells (not headers) drive initial sizing
    raw_session_cells = _collect_session_cells(full, grid, day_width, header_rows)
    # blank out empty list cells
    for r in range(n_rows):
        for c in range(n_cols):
            v = full[r][c]
            if isinstance(v, list) and not any(str(x).strip() != "" for x in v):
                full[r][c] = ""

    page_size, row_heights = _page_layout(
        data, grid, raw_session_cells, available, header_height, lunch_height,
        header_rows, n_rows,
    )

    render_cells = _collect_render_cells(
        full, merges, day_width, session_positions, header_rows, n_cols,
        row_heights, body_min,
    )
    # Precompute exact merged column widths for every cell
    col_span_widths: dict[tuple[int, int], float] = {
        (cell.r, cell.c): sum(col_widths[cell.c : cell.c + cell.colspan])
        for cell in render_cells
    }
    lunch_row_indices = {
        header_rows + t.block_index for t in grid.rows if t.kind == "lunch"
    }

    # Build/measure non-session cells (headers, time labels, lunch, reserved).
    def _measure_header_and_fixed() -> tuple[
        dict[tuple[int, int], tuple[Paragraph, float, float, float]],
        list[float],
    ]:
        rendered: dict[tuple[int, int], tuple[Paragraph, float, float, float]] = {}
        mins = [0.0] * n_rows
        for r in range(n_rows):
            if r < header_rows:
                mins[r] = header_height
            elif r in lunch_row_indices:
                mins[r] = lunch_height
            else:
                mins[r] = ROW_FLOOR_PT

        for cell in render_cells:
            r, c = cell.r, cell.c
            if c > 0 and cell.session_cell:
                continue
            cw = col_span_widths[(r, c)]
            align = TA_CENTER if cell.center else TA_LEFT
            hpad, vpad = DEFAULT_CELL_HPAD, DEFAULT_CELL_VPAD
            if cell.is_header:
                if r == 0 and c == 0:
                    base_size, bold = TIME_FONT, False
                elif r == 0:
                    base_size, bold = SECTION_FONT, True
                elif r == header_rows - 1 and c == 0:
                    base_size, bold = TIME_FONT, False
                else:
                    base_size, bold = DAY_FONT, True
                # Keep header height compact: allow gentle shrink if very long header wraps
                size = base_size
                para, req_h = _build_measured_paragraph(
                    cell.lines, size, cw,
                    session_cell=False, is_header=True, bold=bold, align=align,
                    hpad=hpad, vpad=vpad, leading_factor=1.15,
                )
                if r == 0 and c > 0 and req_h > header_height + 16.0:
                    while size > 7.5 and req_h > header_height + 14.0:
                        size -= 0.5
                        para, req_h = _build_measured_paragraph(
                            cell.lines, size, cw,
                            session_cell=False, is_header=True, bold=bold, align=align,
                            hpad=hpad, vpad=vpad, leading_factor=1.12,
                        )
                rendered[(r, c)] = (para, req_h, hpad, vpad)
                if cell.rowspan == 1:
                    mins[r] = max(mins[r], req_h)
            elif c == 0:
                size = TIME_FONT
                para, req_h = _build_measured_paragraph(
                    cell.lines, size, cw,
                    session_cell=False, is_header=False, bold=False, align=align,
                    hpad=hpad, vpad=vpad, leading_factor=1.15,
                )
                while size > 6.5 and req_h > 28.0:
                    size -= 0.5
                    para, req_h = _build_measured_paragraph(
                        cell.lines, size, cw,
                        session_cell=False, is_header=False, bold=False, align=align,
                        hpad=CROWDED_CELL_HPAD, vpad=CROWDED_CELL_VPAD, leading_factor=1.12,
                    )
                    hpad, vpad = CROWDED_CELL_HPAD, CROWDED_CELL_VPAD
                rendered[(r, c)] = (para, req_h, hpad, vpad)
                if cell.rowspan == 1:
                    mins[r] = max(mins[r], req_h)
            else:
                # Lunch break or reserved label cell
                size = min(page_size, 8.5) if r not in lunch_row_indices else min(page_size, 9.0)
                para, req_h = _build_measured_paragraph(
                    cell.lines, size, cw,
                    session_cell=False, is_header=False, bold=False, align=align,
                    hpad=hpad, vpad=vpad, leading_factor=1.15,
                )
                while size > 5.5 and req_h > max(mins[r], 18.0):
                    size -= 0.5
                    hpad, vpad = CROWDED_CELL_HPAD, CROWDED_CELL_VPAD
                    para, req_h = _build_measured_paragraph(
                        cell.lines, size, cw,
                        session_cell=False, is_header=False, bold=False, align=align,
                        hpad=hpad, vpad=vpad, leading_factor=1.12,
                    )
                rendered[(r, c)] = (para, req_h, hpad, vpad)
                if cell.rowspan == 1:
                    mins[r] = max(mins[r], req_h)
        return rendered, mins

    fixed_rendered, min_row_heights = _measure_header_and_fixed()
    # Account for 'Time' vertical header span across rows 0..1
    fixed_constraints: list[tuple[int, int, float]] = [
        (cell.r, cell.r + cell.rowspan, fixed_rendered[(cell.r, cell.c)][1])
        for cell in render_cells
        if (cell.r, cell.c) in fixed_rendered and cell.rowspan > 1
    ]

    session_render_cells = [
        cell for cell in render_cells if cell.c > 0 and cell.session_cell
    ]

    def _measure_sessions_uniform(size: float, leading_factor: float, hpad: float, vpad: float):
        out: dict[tuple[int, int], tuple[Paragraph, float, float, float, float]] = {}
        constraints = list(fixed_constraints)
        for cell in session_render_cells:
            cw = col_span_widths[(cell.r, cell.c)]
            para, req_h = _build_measured_paragraph(
                cell.lines, size, cw,
                session_cell=True, is_header=False, bold=False, align=TA_LEFT,
                hpad=hpad, vpad=vpad, leading_factor=leading_factor,
            )
            out[(cell.r, cell.c)] = (para, req_h, hpad, vpad, size)
            constraints.append((cell.r, cell.r + cell.rowspan, req_h))
        return out, constraints

    # Pass 1: try uniform page_size (stepping down to 5.5 if helpful for harmony).
    best_heights = list(row_heights)
    chosen_sessions, span_constraints = _measure_sessions_uniform(
        page_size, 1.15, DEFAULT_CELL_HPAD, DEFAULT_CELL_VPAD
    )
    best_heights, all_fit = _reclaim_slack_and_grow(
        best_heights, min_row_heights, span_constraints, header_rows, max_table_height
    )
    if not all_fit:
        trial = min(page_size, PAGE_FONT_MAX) - PAGE_FONT_STEP
        while trial >= 5.5 - 1e-9:
            hp = DEFAULT_CELL_HPAD if trial >= PAGE_FONT_MIN else CROWDED_CELL_HPAD
            vp = DEFAULT_CELL_VPAD if trial >= PAGE_FONT_MIN else CROWDED_CELL_VPAD
            lf = 1.15 if trial >= PAGE_FONT_MIN else 1.12
            sess_try, cons_try = _measure_sessions_uniform(trial, lf, hp, vp)
            h_try, ok_try = _reclaim_slack_and_grow(
                row_heights, min_row_heights, cons_try, header_rows, max_table_height
            )
            if ok_try:
                page_size = trial
                chosen_sessions = sess_try
                best_heights = h_try
                all_fit = True
                break
            trial -= PAGE_FONT_STEP

    # Pass 2: if still overflowing (typically 1-2 crowded single-period cells),
    # adaptively shrink ONLY the offending cell(s) so normal cells stay legible
    # and zero text ever crosses any border.
    if not all_fit:
        # Start from the best uniform baseline (page_size >= 6.0 if possible, else 5.5)
        cell_specs: dict[tuple[int, int], tuple[float, float, float, float]] = {}
        for cell in session_render_cells:
            cell_specs[(cell.r, cell.c)] = (
                page_size, 1.15, DEFAULT_CELL_HPAD, DEFAULT_CELL_VPAD
            )
        chosen_sessions = {}
        for cell in session_render_cells:
            sz, lf, hp, vp = cell_specs[(cell.r, cell.c)]
            cw = col_span_widths[(cell.r, cell.c)]
            para, req_h = _build_measured_paragraph(
                cell.lines, sz, cw,
                session_cell=True, is_header=False, bold=False, align=TA_LEFT,
                hpad=hp, vpad=vp, leading_factor=lf,
            )
            chosen_sessions[(cell.r, cell.c)] = (para, req_h, hp, vp, sz)

        def _rebuild_constraints() -> list[tuple[int, int, float]]:
            return list(fixed_constraints) + [
                (cell.r, cell.r + cell.rowspan, chosen_sessions[(cell.r, cell.c)][1])
                for cell in session_render_cells
            ]

        best_heights, all_fit = _reclaim_slack_and_grow(
            row_heights, min_row_heights, _rebuild_constraints(), header_rows, max_table_height
        )

        # Iteratively step down the cell with the worst overflow deficit.
        for _ in range(len(session_render_cells) * 18 + 20):
            if all_fit:
                break
            # Find cells whose required height exceeds allocated span height.
            over_budget = sum(best_heights) > max_table_height + 0.1
            deficits: list[tuple[float, int, _Cell]] = []
            for cell in session_render_cells:
                sz, lf, hp, vp = cell_specs[(cell.r, cell.c)]
                if sz <= CROWDED_CELL_FONT_MIN + 1e-6:
                    continue
                alloc_h = sum(best_heights[cell.r : cell.r + cell.rowspan])
                req_h = chosen_sessions[(cell.r, cell.c)][1]
                # Score: deficit first, and when over page budget prioritize tall-per-row cells
                per_row_need = req_h / max(1, cell.rowspan)
                score = (req_h - alloc_h) if not over_budget else max(req_h - alloc_h, per_row_need - (alloc_h / max(1, cell.rowspan)) + per_row_need * 0.2)
                deficits.append((score, -cell.rowspan, cell))
            if not deficits:
                break
            deficits.sort(key=lambda item: (item[0], item[1]), reverse=True)
            target = deficits[0][2]
            sz, lf, hp, vp = cell_specs[(target.r, target.c)]
            new_sz = max(CROWDED_CELL_FONT_MIN, round(sz - 0.3, 2))
            new_lf = 1.12 if new_sz >= 5.2 else 1.09
            new_hp = CROWDED_CELL_HPAD if new_sz < PAGE_FONT_MIN else hp
            new_vp = CROWDED_CELL_VPAD if new_sz < PAGE_FONT_MIN else vp
            cell_specs[(target.r, target.c)] = (new_sz, new_lf, new_hp, new_vp)
            cw = col_span_widths[(target.r, target.c)]
            para, req_h = _build_measured_paragraph(
                target.lines, new_sz, cw,
                session_cell=True, is_header=False, bold=False, align=TA_LEFT,
                hpad=new_hp, vpad=new_vp, leading_factor=new_lf,
            )
            chosen_sessions[(target.r, target.c)] = (para, req_h, new_hp, new_vp, new_sz)
            best_heights, all_fit = _reclaim_slack_and_grow(
                row_heights, min_row_heights, _rebuild_constraints(), header_rows, max_table_height
            )

        # Pass 3: absolute last resort if lunch or time floor makes page 0.1-2pt too tall
        # (never clips content; gently trims lunch row padding first, down to 16pt).
        if not all_fit and sum(best_heights) > max_table_height + 0.1 and lunch_row_indices:
            tight_mins = list(min_row_heights)
            for lr in lunch_row_indices:
                tight_mins[lr] = min(tight_mins[lr], 16.0)
            best_heights, all_fit = _reclaim_slack_and_grow(
                best_heights, tight_mins, _rebuild_constraints(), header_rows, max_table_height
            )

    row_heights = best_heights

    # Populate Table cells & record per-cell padding overrides + crowded warnings.
    for (r, c), (para, _req_h, hpad, vpad) in fixed_rendered.items():
        full[r][c] = para
        if hpad != DEFAULT_CELL_HPAD or vpad != DEFAULT_CELL_VPAD:
            style.append(("LEFTPADDING", (c, r), (c, r), hpad))
            style.append(("RIGHTPADDING", (c, r), (c, r), hpad))
            style.append(("TOPPADDING", (c, r), (c, r), vpad))
            style.append(("BOTTOMPADDING", (c, r), (c, r), vpad))

    for cell in session_render_cells:
        r, c = cell.r, cell.c
        para, req_h, hpad, vpad, used_size = chosen_sessions[(r, c)]
        full[r][c] = para
        if hpad != DEFAULT_CELL_HPAD or vpad != DEFAULT_CELL_VPAD:
            style.append(("LEFTPADDING", (c, r), (c, r), hpad))
            style.append(("RIGHTPADDING", (c, r), (c, r), hpad))
            style.append(("TOPPADDING", (c, r), (c, r), vpad))
            style.append(("BOTTOMPADDING", (c, r), (c, r), vpad))
        if crowded is not None:
            alloc_h = sum(row_heights[r : r + cell.rowspan])
            if used_size < PAGE_FONT_MIN - 1e-6 or req_h > alloc_h + 0.1:
                crowded.append(_crowded_label(grid, r, c))

    return Table(
        full,
        colWidths=col_widths,
        rowHeights=row_heights,
        style=TableStyle(style),
        repeatRows=header_rows,
    )


def _crowded_label(grid, row: int, col: int) -> str:
    day = grid.columns[col - 1] if 1 <= col <= len(grid.columns) else ""
    band = ""
    for t in grid.rows:
        if t.block_index == row - 2:
            band = t.label
            break
    section = grid.header_section
    return f"Cell crowded: {section}, {day}, {band}".rstrip(", ")


def collect_crowded(data: ImportData, placements: tuple[Placement, ...]) -> list[str]:
    """Stage 7: 'Cell crowded: <section>, <day>, <band>' warnings for un-fittable cells."""
    crowded: list[str] = []
    for section in sorted(data.sections.values(), key=lambda item: item.code):
        grid = build_day_grid(
            data, section.code, tuple(placements), kind="section",
            header_section=section_display(section),
            lines_fn=lambda d, s, p: section_cell_lines(d, s, p, section),
        )
        _grid_table(data, grid, crowded=crowded)
    return crowded


def _page_blocks(
    data: ImportData, table: Table, *, faculty_name: str | None = None
) -> list[object]:
    """Title plain bold centred ABOVE the table; then the table."""
    title_style = ParagraphStyle(
        "stagetitle", fontName=PDF_FONT_BOLD, fontSize=TITLE_FONT, leading=TITLE_FONT + 2,
        textColor=colors.black, alignment=TA_CENTER, spaceAfter=4,
    )
    blocks: list[object] = []
    if faculty_name and faculty_name.strip():
        org_style = ParagraphStyle(
            "stageorg", fontName=PDF_FONT_BOLD, fontSize=9, leading=11,
            textColor=colors.HexColor("#1F3864"), alignment=TA_CENTER, spaceAfter=1,
        )
        blocks.append(
            Paragraph(escape(f"Bahir Dar University — {faculty_name.strip()}"), org_style)
        )
    blocks.append(Paragraph(escape(data.settings.title), title_style))
    blocks.append(table)
    return blocks


def _grid_table_section(
    data: ImportData,
    section: Section,
    placements: tuple[Placement, ...],
    *,
    faculty_name: str | None = None,
):
    grid = build_day_grid(
        data, section.code, placements, kind="section",
        header_section=section_display(section),
        lines_fn=lambda d, s, p: section_cell_lines(d, s, p, section),
    )
    reserve = _measure_title_reserve(data, faculty_name=faculty_name)
    return _page_blocks(data, _grid_table(data, grid, title_reserve=reserve), faculty_name=faculty_name)


def _grid_table_resource(
    data: ImportData,
    *,
    kind: str,
    code: str,
    header: str,
    placements: tuple[Placement, ...],
    faculty_name: str | None = None,
):
    lines_fn = teacher_cell_lines if kind == "teacher" else room_cell_lines
    grid = build_day_grid(
        data, code, placements, kind=kind, header_section=header, lines_fn=lines_fn,
    )
    reserve = _measure_title_reserve(data, faculty_name=faculty_name)
    return _page_blocks(data, _grid_table(data, grid, title_reserve=reserve), faculty_name=faculty_name)


def _draw_footer(
    canvas,
    doc,
    *,
    total_pages: int,
    generated_at: str,
    version: int | None = None,
    is_draft: bool = False,
) -> None:
    canvas.saveState()
    if is_draft:
        # Subtle faint diagonal watermark centered behind/across the page.
        canvas.saveState()
        canvas.translate(PAGE_WIDTH / 2, PAGE_HEIGHT / 2)
        canvas.rotate(30)
        canvas.setFillColor(colors.HexColor("#9CA3AF"))
        if hasattr(canvas, "setFillAlpha"):
            canvas.setFillAlpha(0.08)
        canvas.setFont("Helvetica-Bold", 72)
        canvas.drawCentredString(0, -24, "DRAFT")
        canvas.restoreState()

        # Crisp top-right DRAFT badge in the top margin.
        badge_w = 48.0
        badge_h = 13.0
        badge_x = PAGE_WIDTH - MARGIN_RIGHT - badge_w
        badge_y = PAGE_HEIGHT - MARGIN_TOP - badge_h + 4.0
        canvas.setStrokeColor(colors.HexColor("#6B7280"))
        canvas.setLineWidth(0.6)
        canvas.roundRect(badge_x, badge_y, badge_w, badge_h, 2.0, stroke=1, fill=0)
        canvas.setFillColor(colors.HexColor("#6B7280"))
        canvas.setFont(PDF_FONT_BOLD, 8)
        canvas.drawCentredString(badge_x + badge_w / 2, badge_y + 3.5, "DRAFT")

    canvas.setFont(PDF_FONT, 7)
    canvas.setFillColor(colors.black)
    canvas.drawString(MARGIN_LEFT, 10, f"Generated {generated_at}")
    if version is not None:
        canvas.drawCentredString(
            PAGE_WIDTH / 2,
            10,
            f"Version {version}",
        )
    canvas.drawRightString(
        PAGE_WIDTH - MARGIN_RIGHT,
        10,
        f"Page {doc.page} of {total_pages}",
    )
    canvas.restoreState()


def export_pdf(
    data: ImportData,
    placements: tuple[Placement, ...],
    options: ExportOptions | None = None,
    *,
    version: int | None = None,
    report: ValidationReport | None = None,
    is_draft: bool = False,
    faculty_name: str | None = None,
) -> bytes:
    """Build the A4-landscape PDF, refusing any timetable with violations."""
    options = options or ExportOptions()
    if not options.any_selected:
        raise ValueError("Select at least one of sections, teachers or rooms.")
    if report is not None and not report.ok:
        raise ExportRefused(report)
    checked = validate(data, tuple(placements))
    if not checked.ok:
        raise ExportRefused(checked)

    generated_at = datetime.now().strftime("%d %b %Y %H:%M")
    # (group_name, bookmark_label, bookmark_key, flowables)
    page_specs: list[tuple[str, str, str, list[object]]] = []

    if options.sections:
        for idx, section in enumerate(sorted(data.sections.values(), key=lambda item: item.code)):
            blocks = _grid_table_section(
                data, section, tuple(placements), faculty_name=faculty_name
            )
            page_specs.append(("Sections", section_display(section), f"sec_{idx}", list(blocks)))
    if options.teachers:
        sessions_by_code = _sessions(data)
        for idx, teacher in enumerate(sorted(data.teachers.values(), key=lambda item: item.name)):
            teacher_key = normalize_key(teacher.name)
            teacher_placements = tuple(
                placement
                for placement in placements
                if teacher_key
                in {
                    normalize_key(name)
                    for name in booked_teachers(
                        sessions_by_code[normalize_key(placement.session_code)]
                    )
                }
            )
            count = sum(
                sessions_by_code[normalize_key(placement.session_code)].consecutive_periods
                for placement in teacher_placements
            )
            bookmark_label, header_text = format_teacher_header(
                teacher.name,
                teacher.title,
                count,
                has_sessions=bool(teacher_placements),
            )
            blocks = _grid_table_resource(
                data, kind="teacher", code=teacher.name, header=header_text,
                placements=teacher_placements, faculty_name=faculty_name,
            )
            page_specs.append(("Teachers", bookmark_label, f"tch_{idx}", list(blocks)))
    if options.rooms:
        room_disp_map = build_room_display_map(data.rooms)
        used = sorted(
            {
                normalize_key(placement.room_code)
                for placement in placements
                if normalize_key(placement.room_code) in data.rooms
            }
        )
        for idx, room_key in enumerate(used):
            room = data.rooms[room_key]
            room_placements = tuple(
                placement
                for placement in placements
                if normalize_key(placement.room_code) == room_key
            )
            disp_label = room_disp_map.get(room_key, room.display_name or room.code)
            title = format_room_header(room, display_label=disp_label)
            blocks = _grid_table_resource(
                data, kind="room", code=room.code, header=title,
                placements=room_placements, faculty_name=faculty_name,
            )
            page_specs.append(("Rooms", disp_label, f"rm_{idx}", list(blocks)))

    if not page_specs:
        raise ValueError("No pages were selected for export.")

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=PAGE,
        leftMargin=MARGIN_LEFT,
        rightMargin=MARGIN_RIGHT,
        topMargin=MARGIN_TOP,
        bottomMargin=MARGIN_BOTTOM,
        title=data.settings.title,
        author="Timetable App",
        subject="Weekly timetable",
    )
    story: list[object] = []
    seen_groups: set[str] = set()
    for index, (group_name, item_label, bm_key, block) in enumerate(page_specs):
        first_in_group = group_name not in seen_groups
        seen_groups.add(group_name)
        story.append(
            _BookmarkFlowable(
                bm_key,
                item_label,
                group_title=group_name if first_in_group else None,
                show_outline=(index == 0),
            )
        )
        story.extend(block)
        if index != len(page_specs) - 1:
            story.append(PageBreak())
    footer = lambda canvas, doc: _draw_footer(  # noqa: E731
        canvas,
        doc,
        total_pages=len(page_specs),
        generated_at=generated_at,
        version=version,
        is_draft=is_draft,
    )
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


# -------------------------------------------------------------------------- excel


def _sheet_title(text: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\]", " ", text).strip() or "Sheet"
    base = base[:31]
    candidate = base
    number = 2
    while candidate in used:
        suffix = f" ({number})"
        candidate = base[: 31 - len(suffix)] + suffix
        number += 1
    used.add(candidate)
    return candidate


def _xlsx_fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color)


def _xlsx_rich(lines: list[str]):
    """Stage 8: rich cell text; course name BOLD; blank line between entries."""
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont

    rich = CellRichText()
    entries = _split_entries(lines)
    for entry_index, entry in enumerate(entries):
        if entry_index:
            rich.append("\n")  # visual separation between stacked entries
        for line_index, line in enumerate(entry):
            if line_index:
                rich.append("\n")
            if line_index == 0:  # course name bold
                rich.append(TextBlock(InlineFont(b=True), str(line)))
            else:
                rich.append(str(line))
    return rich


def _xlsx_border_range(
    ws, min_row: int, max_row: int, min_col: int, max_col: int
) -> None:
    for row in range(min_row, max_row + 1):
        for col in range(min_col, max_col + 1):
            ws.cell(row=row, column=col).border = XLSX_BORDER


def _xlsx_header(
    ws, row: int, col: int, value: str, *, fill: PatternFill = XLSX_HEADER_FILL
) -> None:
    cell = ws.cell(row=row, column=col, value=value)
    cell.fill = fill
    cell.font = Font(bold=True, color="FFFFFF" if fill is XLSX_HEADER_FILL else "000000")
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border = XLSX_BORDER



def _section_sheet(
    ws,
    data: ImportData,
    section: Section,
    placements: tuple[Placement, ...],
    *,
    faculty_name: str | None = None,
) -> None:
    """Stage 7: ONE column per day, bands, no colours, no G1/G2 columns."""
    from .layout import section_display

    grid = build_day_grid(
        data, section.code, placements, kind="section",
        header_section=section_display(section),
        lines_fn=lambda d, s, p: section_cell_lines(d, s, p, section),
    )
    matrix, merges = grid_to_matrix(grid, header_rows=2)
    n_cols = 1 + len(grid.columns)
    last_col = n_cols
    last_letter = get_column_letter(last_col)
    title_rows = 1
    data_start = title_rows + 2 + 1  # title + Time/section + day + 1-based

    # merged title row
    ws.merge_cells(f"A1:{last_letter}1")
    title_text = (
        f"Bahir Dar University — {faculty_name.strip()} — {data.settings.title}"
        if faculty_name and faculty_name.strip()
        else data.settings.title
    )
    cell = ws.cell(row=1, column=1, value=title_text)
    cell.font = Font(bold=True, size=13)
    cell.alignment = Alignment(horizontal="center", vertical="center")

    # Stage 8: session cells in the same matrix coordinates as PDF
    session_positions = {
        (2 + cell.start_block, 1 + cell.col)
        for cell in grid.cells
        if cell.kind == "session"
    }
    reserved_positions = {
        (2 + cell.start_block, 1 + cell.col)
        for cell in grid.cells
        if cell.kind == "reserved"
    }
    for r in range(len(matrix)):
        for c in range(n_cols):
            value = matrix[r][c]
            cell = ws.cell(row=r + title_rows + 1, column=c + 1)
            if isinstance(value, list):
                kept = [str(x) for x in value]
                if (r, c) in session_positions:
                    cell.value = _xlsx_rich(kept)
                else:
                    cell.value = "\n".join(
                        str(x) for x in kept if str(x).strip() != ""
                    )
            else:
                cell.value = value
            if (r, c) in reserved_positions:
                cell.fill = PatternFill("solid", fgColor="F3F4F6")
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            else:
                cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            cell.border = XLSX_BORDER
            cell.font = Font(size=8, bold=(r < 2))
    for (c0, r0, c1, r1) in merges:
        try:
            ws.merge_cells(
                start_row=r0 + title_rows + 1, start_column=c0 + 1,
                end_row=r1 + title_rows + 1, end_column=c1 + 1,
            )
        except ValueError:
            pass

    # Stage 9 VARIABLE band heights (shared layout): content bands taller; empty min.
    _apply_excel_band_heights(ws, data, grid, title_rows, len(matrix))
    # Stage 9 fixed header sizes: title 14 / section 11 / day 10 / time 9
    ws.row_dimensions[1].height = 18
    if len(matrix) > 1:
        ws.row_dimensions[title_rows + 1].height = 14  # section name row
        ws.row_dimensions[title_rows + 2].height = 13  # day names
    ws[f"A{title_rows + 1}"].font = Font(size=9, bold=False)
    ws[f"A{title_rows + 2}"].font = Font(size=9, bold=False)
    ws.column_dimensions["A"].width = 14
    for index in range(len(grid.columns)):
        ws.column_dimensions[get_column_letter(2 + index)].width = 22
    ws.freeze_panes = f"B{title_rows + 3}"
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_area = f"A1:{last_letter}{title_rows + len(matrix)}"



def _apply_excel_band_heights(ws, data: ImportData, grid, title_rows: int, n_matrix: int) -> None:
    """Stage 9.1 shared variable band heights for the Excel timetable.

    Uses the same ``ROW_FLOOR_PT`` and ``distribute_band_heights`` as the PDF.
    Excel has no fixed page height, so the available height is exactly the sum
    of the content/floor minimums: rows are never padded into giant rows and
    every row keeps the time-label floor.
    """
    from .layout import (
        ROW_FLOOR_PT,
        band_minimum_heights,
        distribute_band_heights,
        row_groups,
    )

    groups = row_groups(data)
    lunch_groups = {gi for gi, (kind, _g) in enumerate(groups) if kind == "lunch"}
    n = len(groups)
    row_counts = [
        0 if gi in lunch_groups else len(members) for gi, (_kind, members) in enumerate(groups)
    ]
    block_to_group = {}
    for gi, (_kind, members) in enumerate(groups):
        for member in members:
            block_to_group[member] = gi
    header_rows = 2
    need = [0.0] * n
    content_flag = [False] * n
    # count lines per band from session cells
    for cell in grid.cells:
        if cell.kind != "session":
            continue
        r = header_rows + cell.start_block
        c = 1 + cell.col
        value = ws.cell(row=r + title_rows + 1, column=c + 1).value
        text = value if isinstance(value, str) else ""
        lines = len([ln for ln in text.split("\n")]) + sum(
            len(ln) // 40 for ln in text.split("\n")
        )
        spanned = []
        for block in range(cell.start_block, max(cell.start_block + 1, cell.end_block)):
            gi = block_to_group.get(block)
            if gi is not None and gi not in lunch_groups:
                spanned.append(gi)
        spanned = sorted(set(spanned))
        if not spanned:
            continue
        req = max(12.0, lines * 12.0)
        share = req / len(spanned)
        for gi in spanned:
            content_flag[gi] = True
            need[gi] = max(need[gi], share)
    minimum = band_minimum_heights(need, row_counts, lunch_groups, ROW_FLOOR_PT)
    available_teaching = sum(
        minimum[gi] for gi in range(n) if gi not in lunch_groups
    )
    heights = distribute_band_heights(
        need,
        content_flag,
        row_counts,
        lunch_groups,
        available_teaching,
        ROW_FLOOR_PT,
    )
    body_start = title_rows + header_rows + 1  # 1-based excel row of first body row
    for gi, (kind, members) in enumerate(groups):
        h = 22.0 if kind == "lunch" else max(ROW_FLOOR_PT * len(members), heights[gi])
        share = h / len(members)
        for member in members:
            ws.row_dimensions[body_start + member].height = share


def _summary_sheets(
    wb: Workbook, data: ImportData, placements: tuple[Placement, ...], used: set[str]
) -> None:
    sessions = _sessions(data)
    room_disp_map = build_room_display_map(data.rooms)
    ws = wb.create_sheet(_sheet_title("Teachers", used))
    headers = [
        "Teacher",
        "Day",
        "Start",
        "End",
        "Course",
        "Section(s)/Group",
        "Type",
        "Room",
    ]
    for col, header in enumerate(headers, start=1):
        _xlsx_header(ws, 1, col, header)
    rows = []
    for placement in placements:
        session = sessions[normalize_key(placement.session_code)]
        section_label = ", ".join(session.section_codes)
        if session.scope == "group" and session.group:
            section_label += f" {session.group}"
        r_label = room_disp_map.get(normalize_key(placement.room_code), placement.room_code)
        for teacher in booked_teachers(session):
            rows.append(
                (
                    teacher,
                    day_name(placement.day),
                    format_minutes(placement.start),
                    format_minutes(placement.end),
                    _course_name(data, session),
                    section_label,
                    _short_type(session),
                    r_label,
                )
            )
    for row in sorted(rows):
        ws.append(row)
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
        for cell in row:
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.border = XLSX_BORDER
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"
    ws.sheet_view.showGridLines = False
    for col, width in enumerate([22, 11, 9, 9, 40, 20, 8, 22], start=1):
        ws.column_dimensions[get_column_letter(col)].width = width

    ws = wb.create_sheet(_sheet_title("Rooms", used))
    headers = [
        "Room",
        "Day",
        "Start",
        "End",
        "Course",
        "Section(s)/Group",
        "Type",
        "Teacher(s)",
    ]
    for col, header in enumerate(headers, start=1):
        _xlsx_header(ws, 1, col, header)
    rows = []
    for placement in placements:
        session = sessions[normalize_key(placement.session_code)]
        section_label = ", ".join(session.section_codes)
        if session.scope == "group" and session.group:
            section_label += f" {session.group}"
        r_label = room_disp_map.get(normalize_key(placement.room_code), placement.room_code)
        rows.append(
            (
                r_label,
                day_name(placement.day),
                format_minutes(placement.start),
                format_minutes(placement.end),
                _course_name(data, session),
                section_label,
                _short_type(session),
                ", ".join(session.teachers),
            )
        )
    for row in sorted(rows):
        ws.append(row)
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
        for cell in row:
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.border = XLSX_BORDER
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"
    ws.sheet_view.showGridLines = False
    for col, width in enumerate([22, 11, 9, 9, 40, 20, 8, 30], start=1):
        ws.column_dimensions[get_column_letter(col)].width = width


def export_excel(
    data: ImportData,
    placements: tuple[Placement, ...],
    *,
    version: int | None = None,
    report: ValidationReport | None = None,
    faculty_name: str | None = None,
) -> bytes:
    """Build the workbook with one section sheet per section plus summaries."""
    if report is not None and not report.ok:
        raise ExportRefused(report)
    checked = validate(data, tuple(placements))
    if not checked.ok:
        raise ExportRefused(checked)

    wb = Workbook()
    wb.remove(wb.active)
    base_title = (
        f"Bahir Dar University — {faculty_name.strip()} — {data.settings.title}"
        if faculty_name and faculty_name.strip()
        else data.settings.title
    )
    wb.properties.title = (
        f"{base_title} Version {version}" if version is not None else base_title
    )
    used: set[str] = set()
    for section in sorted(data.sections.values(), key=lambda item: item.code):
        ws = wb.create_sheet(_sheet_title(section.code, used))
        _section_sheet(ws, data, section, tuple(placements), faculty_name=faculty_name)
    _summary_sheets(wb, data, tuple(placements), used)

    output = BytesIO()
    wb.save(output)
    return output.getvalue()




