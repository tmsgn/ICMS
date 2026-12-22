"""Guardrail test enforcing a single linear Alembic migration head.

When two teammates add migrations in parallel, merging both creates two Alembic
heads and breaks ``alembic upgrade head``. Rebase the second migration's
``down_revision`` onto the latest head on ``main`` before merging.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
ALEMBIC_DIR = BACKEND_DIR / "alembic"


def _assert_single_head(alembic_dir: Path, alembic_ini: Path | None = None) -> tuple[str, str]:
    cfg = Config(str(alembic_ini)) if alembic_ini is not None else Config()
    cfg.set_main_option("script_location", str(alembic_dir))
    script = ScriptDirectory.from_config(cfg)

    heads = script.get_heads()
    bases = script.get_bases()

    assert len(heads) == 1, (
        f"Expected exactly 1 Alembic head, found {len(heads)}: {heads}. "
        "Rebase the newer migration's down_revision onto the current main head "
        "and confirm `python -m alembic heads` reports a single head."
    )
    assert len(bases) == 1, (
        f"Expected exactly 1 Alembic base revision, found {len(bases)}: {bases}."
    )
    return bases[0], heads[0]


def test_alembic_has_single_head() -> None:
    _base, _head = _assert_single_head(ALEMBIC_DIR, ALEMBIC_INI)


def test_single_head_helper_detects_branching_migrations(tmp_path: Path) -> None:
    versions_dir = tmp_path / "versions"
    versions_dir.mkdir(parents=True)

    (versions_dir / "0001_base.py").write_text(
        'revision = "0001_base"\ndown_revision = None\n'
        "def upgrade(): pass\ndef downgrade(): pass\n",
        encoding="utf-8",
    )
    (versions_dir / "0002_dorm.py").write_text(
        'revision = "0002_dorm"\ndown_revision = "0001_base"\n'
        "def upgrade(): pass\ndef downgrade(): pass\n",
        encoding="utf-8",
    )
    (versions_dir / "0002_cafeteria.py").write_text(
        'revision = "0002_cafeteria"\ndown_revision = "0001_base"\n'
        "def upgrade(): pass\ndef downgrade(): pass\n",
        encoding="utf-8",
    )

    with pytest.raises(AssertionError, match=r"Expected exactly 1 Alembic head, found 2"):
        _assert_single_head(tmp_path)
