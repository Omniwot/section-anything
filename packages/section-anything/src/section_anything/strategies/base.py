from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from section_anything.config import Settings
from section_anything.extract import Extraction
from section_anything.llm import Usage
from section_anything.structure import Toc, toc_of


@dataclass
class RawSection:
    """What a strategy proposes; the pipeline resolves and validates it."""

    title: str
    level: int
    number: str = ""
    start_marker: str = ""
    end_marker: str = ""
    start_line: int | None = None  # global line index hint
    title_from_text: bool = True
    flags: list[str] = field(default_factory=list)  # passed on to the resolved section
    # The title as the result writes it, when it differs from `title` (a run-in heading cut before its paragraph, a
    # wrapped title completed: `rules._finish_title`). The pipeline's checks read `title`; the result shows this.
    shown_title: str | None = None


@dataclass
class Context:
    model: str
    usage: Usage
    cost_cap_usd: float
    progress: Callable[[float, str], None] = field(default=lambda _f, _m: None)
    settings: Settings | None = None  # None: Settings() from the environment
    # Free's sections of the document in their internal form (`pipeline.free_sections(..., internal=True)`),
    # computed at most once per run: Standard's windows read at the same time take PREVIOUS SECTIONS from them,
    # and keep_strong reuses the same list. None outside `pipeline.run`.
    free: Callable[[], Awaitable[list[dict]]] | None = None


@dataclass
class Estimate:
    input_tokens: int
    output_tokens: int
    calls: int


class Strategy:
    id: str = ""
    label: str = ""
    description: str = ""
    uses_llm: bool = False
    effort: str | None = "low"

    async def run(self, ext: Extraction, ctx: Context) -> list[RawSection]:
        raise NotImplementedError

    def contents(self, ext: Extraction) -> Toc:
        """Contents lines whose copies of a heading are never section starts, for the pipeline's resolve."""
        return toc_of(ext)

    def estimate(self, ext: Extraction, model: str = "", settings: Settings | None = None) -> Estimate:
        """Expected calls and tokens for `ext` on `model` (token counts depend on the model's provider;
        no model: OpenAI's)."""
        return Estimate(0, 0, 0)
