"""Read a finished run's report and render it as safe HTML."""

from __future__ import annotations

from pathlib import Path

from markdown_it import MarkdownIt

_md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")


def report_file(runs_dir: Path, report_dir: str | None) -> Path | None:
    """The run's complete_report.md, only if it lies inside runs_dir."""
    if not report_dir:
        return None
    base = runs_dir.resolve()
    path = (Path(report_dir) / "complete_report.md").resolve()
    if base not in path.parents or not path.is_file():
        return None
    return path


def render_markdown(text: str) -> str:
    # Raw HTML in model output is shown as text, never executed.
    return _md.render(text)


def summary_text(text: str, limit: int = 1200) -> str:
    """The first part of a report, for emails."""
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"
