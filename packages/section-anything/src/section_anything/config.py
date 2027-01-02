"""Library settings.

Values come from, in order of precedence: arguments passed in code, then environment variables
named ``SECTIONANY_<FIELD>`` (for example ``SECTIONANY_MAX_USD_PER_DOC``), then the shorter names in
`ENV_ALIASES`, then the defaults below. An environment variable set to a value that is not valid is refused
even when a `section()` argument or a command-line flag sets the same setting (they are applied to the
`Settings()` read from the environment); a `Settings(...)` argument does replace it. An empty shorter name
counts as unset. No ``.env`` file is read and nothing is ever written to ``os.environ``.

The provider follows the model: ``claude-*`` models go to Anthropic's own API (the optional
``anthropic`` extra), everything else to an OpenAI-compatible endpoint, unless ``provider`` names one.

API keys never cross providers. For OpenAI-compatible models the key falls back to
``OPENAI_API_KEY`` only while ``base_url`` is OpenAI's own endpoint; for Claude models it falls back
to ``ANTHROPIC_API_KEY`` only while the requests go to Anthropic's own endpoint.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Literal

from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from section_anything.errors import ConfigError

OPENAI_BASE_URL = "https://api.openai.com/v1"
ANTHROPIC_BASE_URL = "https://api.anthropic.com"
LOCAL_PREFIX = "ollama/"  # model ids for local models served by Ollama
BROWSER_PREFIX = "browser/"  # model ids answered through a BrowserBridge
CLAUDE_PREFIX = "claude-"  # model ids sent to Anthropic's own API unless `provider` says otherwise
ANTHROPIC_EXTRA = "Claude models need the anthropic extra: pip install 'section-anything[anthropic]'"

Provider = Literal["openai", "anthropic"]

logger = logging.getLogger(__name__)

# Shorter environment names for two settings, the same as their `section()` keyword and command-line flag
# (`max_usd` and ``--max-usd``; `extract_timeout` and ``--extract-timeout``). Each sets the field as its long name
# does; the long name, which keeps working, wins when both are set. They are read from the process environment
# only, never from an env file. A `Settings` subclass with another ``env_prefix`` reads them with its own prefix
# (``MYAPP_MAX_USD``), not as ``SECTIONANY_*``.
ENV_ALIASES = {
    "max_usd_per_doc": "SECTIONANY_MAX_USD",
    "extract_timeout_seconds": "SECTIONANY_EXTRACT_TIMEOUT",
}
_DEFAULT_PREFIX = "SECTIONANY_"


class _EnvAliases(PydanticBaseSettingsSource):
    """The `ENV_ALIASES` names, with the settings class's own ``env_prefix``, read from the process environment
    after the long names and, like them, in any case unless the class is ``case_sensitive``. An empty alias (only
    spaces, or nothing) counts as unset."""

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:  # not used: see __call__
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        config = self.settings_cls.model_config
        prefix = config.get("env_prefix") or ""
        exact = bool(config.get("case_sensitive"))
        env = dict(os.environ) if exact else {k.lower(): v for k, v in os.environ.items()}
        out: dict[str, Any] = {}
        for name, default_alias in ENV_ALIASES.items():
            alias = prefix + default_alias.removeprefix(_DEFAULT_PREFIX)
            long = prefix + (name if exact else name.upper())
            value = env.get(alias if exact else alias.lower())
            if value is None or not value.strip():
                continue
            full = env.get(long if exact else long.lower())
            if full is None:
                out[name] = value
            elif alias not in _ALIAS_WARNED and not _same_value(self.settings_cls, name, full, value):
                _ALIAS_WARNED.add(alias)  # once per process: Settings() is made for every document
                logger.warning("%s and %s are both set, to different values: %s is used", alias, long, long)
        return out


# The aliases whose "both set" warning was logged in this process.
_ALIAS_WARNED: set[str] = set()


def _same_value(settings_cls: type[BaseSettings], name: str, a: str, b: str) -> bool:
    """Whether two environment values give the field the same value ("1.0" and "1.00" do); text that does not
    parse is compared as text, without surrounding spaces."""
    adapter = TypeAdapter(settings_cls.model_fields[name].annotation)
    try:
        return bool(adapter.validate_python(a) == adapter.validate_python(b))
    except ValidationError:
        return a.strip() == b.strip()


class Price(BaseModel):
    """USD per 1M tokens.

    ``cached`` (cache reads) defaults to the input price. ``cache_write`` and ``cache_write_1h``
    (Anthropic's 5-minute and 1-hour prompt-cache writes) default to 1.25 and 2 times the input
    price. A request whose prompt (cache reads and writes included) is over ``long_prompt_tokens``
    tokens is priced at ``long_prompt`` instead, as Claude Haiku 5.5 is."""

    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cached: float | None = Field(default=None, ge=0)
    cache_write: float | None = Field(default=None, ge=0)
    cache_write_1h: float | None = Field(default=None, ge=0)
    long_prompt_tokens: int | None = Field(default=None, ge=0)
    long_prompt: Price | None = None

    @model_validator(mode="after")
    def _long_prompt_pair(self) -> Price:
        if (self.long_prompt_tokens is None) != (self.long_prompt is None):
            raise ValueError("long_prompt_tokens and long_prompt go together")
        return self

    def for_prompt(self, prompt_tokens: float) -> Price:
        """The prices that apply to a request with this many prompt tokens."""
        if self.long_prompt is not None and self.long_prompt_tokens is not None and prompt_tokens > self.long_prompt_tokens:
            return self.long_prompt
        return self

    def cost(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0, cache_write_tokens: int = 0,
             cache_write_1h_tokens: int = 0) -> float:
        """USD for one request. `input_tokens` counts the whole prompt, cache reads and writes included."""
        p = self.for_prompt(input_tokens)
        cached_price = p.input if p.cached is None else p.cached
        fresh = max(0, input_tokens - cached_tokens - cache_write_tokens - cache_write_1h_tokens)
        cost = fresh * p.input + cached_tokens * cached_price + output_tokens * p.output
        if cache_write_tokens or cache_write_1h_tokens:
            write = p.input * 1.25 if p.cache_write is None else p.cache_write
            write_1h = p.input * 2 if p.cache_write_1h is None else p.cache_write_1h
            cost += cache_write_tokens * write + cache_write_1h_tokens * write_1h
        return cost / 1e6

    def estimate(self, input_tokens: int, output_tokens: int, calls: int) -> float:
        """USD for `calls` requests sharing these totals; a long-prompt price is chosen per request."""
        if self.long_prompt is None or calls <= 1:
            return self.cost(input_tokens, output_tokens)
        return calls * self.cost(-(-input_tokens // calls), -(-output_tokens // calls))


Price.model_rebuild()

FREE = Price(input=0.0, output=0.0, cached=0.0)

# Built-in list prices (USD per 1M tokens, October 2026). Check your provider's current prices;
# add or override entries with SECTIONANY_PRICES or the `prices` argument.
DEFAULT_PRICES: dict[str, Price] = {
    "gpt-6.1-sol": Price(input=2.00, cached=0.10, output=10.00),
    "gpt-6-luna": Price(input=0.10, cached=0.01, output=0.50),
    "gpt-5.5": Price(input=5.00, cached=0.50, output=30.00),
    "gpt-5": Price(input=1.25, cached=0.125, output=10.00),
    # Anthropic list prices (platform.claude.com/docs/en/about-claude/pricing, checked 27 Oct 2026).
    # Claude Haiku 5.5 costs more per token for prompts over 100,000 tokens.
    "claude-haiku-5-5": Price(
        input=0.10, cached=0.01, cache_write=0.125, cache_write_1h=0.20, output=0.50,
        long_prompt_tokens=100_000,
        long_prompt=Price(input=0.50, cached=0.05, cache_write=0.625, cache_write_1h=1.00, output=2.50),
    ),
    "claude-sonnet-5-5": Price(input=2.00, cached=0.10, cache_write=2.50, cache_write_1h=4.00, output=10.00),
    "claude-opus-5-5": Price(input=4.00, cached=0.20, cache_write=5.00, cache_write_1h=8.00, output=20.00),
    "claude-fable-5-1": Price(input=10.00, cached=0.25, cache_write=12.50, cache_write_1h=20.00, output=50.00),
}


def _foreign_key(provider: Provider, base_url: str, key: str) -> bool:
    """True when a key that is plainly another provider's would go to this provider's own endpoint."""
    url = base_url.rstrip("/")
    if provider == "anthropic" and url == ANTHROPIC_BASE_URL:
        return key.startswith("sk-") and not key.startswith("sk-ant-")
    if provider == "openai" and url == OPENAI_BASE_URL:
        return key.startswith("sk-ant-")
    return False


class Settings(BaseSettings):
    """Settings for sectioning runs. Every field can be set as ``SECTIONANY_<NAME>``."""

    model_config = SettingsConfigDict(
        env_prefix="SECTIONANY_",
        env_file=None,
        extra="forbid",
        validate_default=True,
    )

    # Model provider: any OpenAI-compatible endpoint with JSON-schema outputs, or Anthropic's own API.
    # `provider` None: from the model id (claude-* -> anthropic, anything else -> openai).
    provider: Provider | None = None
    api_key: SecretStr | None = None
    # Used for whichever provider the model goes to. Left at OpenAI's endpoint, Claude models go to
    # Anthropic's (https://api.anthropic.com); set it to put a gateway or a local relay in front.
    base_url: str = OPENAI_BASE_URL
    # Both defaults are the model the published READoc scores and costs of quick and standard were
    # measured on. gpt-6.1-sol stays priced and can be chosen with SECTIONANY_STANDARD_MODEL or
    # `model=` (about 18x the cost; better on development READMEs only, not tested on held-out).
    quick_model: str = "gpt-6-luna"
    standard_model: str = "gpt-6-luna"
    local_model: str = ""  # Ollama model tag for mode "local"
    # Mode "auto": Free, then Quick check when Free found under three headings or their mean
    # confidence is below this. 0.72 was picked on development documents only.
    auto_threshold: float = Field(default=0.72, ge=0, le=1)
    ollama_base_url: str = "http://localhost:11434/v1"
    # Extra or overriding prices; merged over DEFAULT_PRICES. Env: JSON object.
    prices: dict[str, Price] = Field(default_factory=dict)

    # Cost caps.
    max_usd_per_doc: float = Field(default=0.50, ge=0)
    over_budget: Literal["downgrade", "fail"] = "downgrade"

    # Input caps, checked before full parsing.
    max_pages: int = Field(default=500, ge=1)
    max_chars: int = Field(default=5_000_000, ge=1)
    max_mb: float = Field(default=100.0, gt=0)

    # Extraction runs in a separate process with a time limit (and, on Linux, a memory limit).
    isolate_extraction: bool = True
    extract_timeout_seconds: float = Field(default=120.0, gt=0)
    extract_memory_mb: int = Field(default=4096, ge=0)  # 0: no limit
    # Pages of one PDF read by this many worker processes at once (1 to 4; default 1: one worker, as before).
    # Only with isolate_extraction on, and only for PDFs of `extract.PARALLEL_MIN_PAGES` pages or more. The
    # result is the same extraction one worker makes; each worker may use up to `extract_memory_mb`. In a
    # `section_many` batch, `extract_workers` times this is kept to at most 4 (`batch._page_workers_in_budget`).
    page_workers: int = Field(default=1, ge=1, le=4)

    # Outline check: in these modes, drop sections the PDF's bookmarks do not list when the
    # outline looks complete (`section_anything.outline_check`). "quick" also covers local mode.
    # Env: JSON list, e.g. SECTIONANY_DEMOTE_UNLISTED_HEADINGS='[]' to turn it off. On for "free" by
    # default: held-out READoc +3.5 TEDS on papers and +6.1 on READMEs; for
    # quick and standard the gain was nil or marginal.
    demote_unlisted_headings: list[Literal["free", "quick", "standard"]] = Field(
        default_factory=lambda: ["free"]
    )
    # Standard's coverage check: a window whose answer leaves many heading-like lines unlisted (the
    # model stopped early or skipped a run of headings) is read once more, and the answer that lists
    # more of them is kept. At most one extra call per window, and only while the per-document cap
    # still covers it and the windows after it.
    coverage_retry: bool = True
    # Quick and Standard (and local mode, which runs Quick's strategy): Free headings with evidence that
    # needs no model (bookmarks or printed contents list them, numbering that continues in a heading
    # style, a standard name) which the model's answer leaves out are put back ("restore"), or put back
    # when the outline lists them and otherwise shown to the model once more in one call per document,
    # to keep or reject with a reason ("ask"); "off" leaves the answer as it is.
    # Default "ask": on held-out READoc documents it raised Quick's heading-tree TEDS by 1.76 (CI +1.36
    # to +2.18, 980 documents) by a rule fixed before the run.
    keep_strong: Literal["off", "restore", "ask"] = "ask"
    # Off by default. Quick and Standard (also local mode, and auto when it goes on to Quick), after the model has
    # answered: a heading that the PDF's bookmarks name takes the bookmark's level, and one they do not name moves by
    # as many levels as the nearest named one before it, never above level 1. Only with usable bookmarks (most of them
    # found in the text), never from a printed contents page (`pipeline.levels_from_bookmarks`). Known to go wrong: a
    # chapter whose label and title the model lists as two headings, a heading without a bookmark after a deeper one
    # that has one, and an outline with one level.
    bookmark_levels: bool = False
    # On by default, in the same modes: the first heading counts as the document's title (flag "doc_title") also when
    # it is only as large as the largest other heading, if an Abstract is among the next five headings
    # (`pipeline.mark_title_on_tie`).
    title_on_tie: bool = True
    # Contents check (opt-in): in these modes, every entry of the PDF's bookmarks (else its printed
    # table of contents) and of contents lists without page numbers that no section covers is looked
    # for in the body near its page and, when found, added as a heading flagged "from_contents"
    # (`section_anything.contents_check`); entries not found are listed in `possible_misses`. Off by
    # default: on held-out documents it removed under 1% of Free's missed headings and cost a little
    # precision where bookmarks list far more than headings.
    # Env: JSON list, e.g. SECTIONANY_CONTENTS_CHECK='["quick","standard"]'. "quick" also covers local mode.
    contents_check: list[Literal["free", "quick", "standard"]] = Field(default_factory=list)
    # Optional collection tuning: guidance on what sections look like in one type of document (for
    # example a sheet `write_guidance` wrote from sample documents of that type), appended to
    # Standard's instructions. Quick check (modes quick, auto, local) ignores it and logs a warning: with
    # sheets it dropped real sections in tests. Empty: the instructions are unchanged.
    heading_guidance: str = ""

    # Model calls.
    llm_timeout_seconds: float = Field(default=300.0, gt=0)
    local_timeout_seconds: float = Field(default=600.0, gt=0)
    # Claude streams: end an attempt when no data at all (no event, no ping) has arrived for this many seconds,
    # then retry it. None (default): off, so only the per-read limit and the total deadline above apply. Off
    # because a healthy call can be quiet for long: with Claude's thinking display "omitted" (the default on
    # Haiku, Sonnet and Opus 5.5) no event arrives while the model thinks, and the documentation gives pings no
    # interval; healthy saved calls on long documents took up to 240 s. Set it only from measured quiet times
    # (`longest_quiet_ms` in Usage.attempt_stats). The quiet clock includes the upload and the wait for headers.
    llm_stall_seconds: float | None = Field(default=None, gt=0)
    store_prompts: bool = False  # keep full prompt text in call records handed to a sink
    langfuse: bool = False  # trace calls with Langfuse (needs the `langfuse` extra)

    _key_from_openai_env: bool = PrivateAttr(default=False)
    # The run's own model call (`section(model_call=...)`), set by `_with_model_call` on a copy. Not a field: a
    # function cannot come from an environment variable.
    _model_call: Any = PrivateAttr(default=None)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """pydantic-settings' own order, with the `ENV_ALIASES` names read right after the environment."""
        return init_settings, env_settings, _EnvAliases(settings_cls), dotenv_settings, file_secret_settings

    @field_validator("provider", mode="before")
    @classmethod
    def _provider_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower() or None
        return value

    @model_validator(mode="after")
    def _key_fallback(self) -> Settings:
        if self.api_key is not None and not self.api_key.get_secret_value():
            self.api_key = None
        if self.api_key is None and self.base_url.rstrip("/") == OPENAI_BASE_URL:
            key = os.environ.get("OPENAI_API_KEY", "")
            if key:
                self.api_key = SecretStr(key)
                self._key_from_openai_env = True
        return self

    def provider_for(self, model: str) -> Provider:
        """Which API a cloud model's requests go to: `provider` if set, else from the model id."""
        if self.provider is not None:
            return self.provider
        return "anthropic" if model.startswith(CLAUDE_PREFIX) else "openai"

    def base_url_for(self, model: str) -> str:
        """The endpoint for a cloud model. Claude models go to Anthropic's own endpoint unless
        `base_url` was changed from OpenAI's (a gateway or relay in front of Anthropic)."""
        if self.provider_for(model) == "anthropic" and self.base_url.rstrip("/") == OPENAI_BASE_URL:
            return ANTHROPIC_BASE_URL
        return self.base_url

    def api_key_for(self, model: str) -> SecretStr | None:
        """The key sent with a cloud model's requests, or None.

        In order: the `api_key` argument or ``SECTIONANY_API_KEY``, then the provider's own variable
        (``OPENAI_API_KEY`` or ``ANTHROPIC_API_KEY``), which is read only while requests go to that
        provider's own endpoint. A key that is plainly the other provider's ("sk-ant-..." for OpenAI,
        "sk-..." for Anthropic) is refused rather than sent. None for a run with the user's own function."""
        if self._model_call is not None:
            return None
        provider = self.provider_for(model)
        if provider == "anthropic":
            key = None if self._key_from_openai_env else self.api_key
            if key is None and self.base_url_for(model).rstrip("/") == ANTHROPIC_BASE_URL:
                env_key = os.environ.get("ANTHROPIC_API_KEY", "")
                key = SecretStr(env_key) if env_key else None
        else:
            key = self.api_key
        if key is not None and _foreign_key(provider, self.base_url_for(model), key.get_secret_value()):
            own, other = ("Anthropic", "OpenAI") if provider == "anthropic" else ("OpenAI", "Anthropic")
            raise ConfigError(
                f"the API key for {model!r} looks like an {other} key, so it was not sent to {own}. Pass the "
                f"{own} key with api_key=, or set {own.upper()}_API_KEY and leave SECTIONANY_API_KEY unset")
        return key

    def price_for(self, model: str) -> Price | None:
        """The model's price, $0 for local and browser models, or None when unknown."""
        if model.startswith((LOCAL_PREFIX, BROWSER_PREFIX)):
            return FREE
        return self.prices.get(model) or DEFAULT_PRICES.get(model)

    def all_prices(self) -> dict[str, Price]:
        return {**DEFAULT_PRICES, **self.prices}

    def with_overrides(self, **overrides: object) -> Settings:
        """A copy with the given fields replaced (None values are ignored). `prices` is merged."""
        changes = {k: v for k, v in overrides.items() if v is not None}
        if not changes:
            return self
        data = self.model_dump()
        if self._key_from_openai_env and "api_key" not in changes:
            data["api_key"] = None  # re-derived below, and only for OpenAI's own endpoint
        if "prices" in changes:
            changes["prices"] = {**data["prices"], **dict(changes["prices"])}  # type: ignore[arg-type]
        data.update(changes)
        out = type(self)(**data)
        return out if self._model_call is None else out._with_model_call(self._model_call)

    def _with_model_call(self, call: Any) -> Settings:
        """A copy whose model calls go to the user's function `call`. It has no provider, no base URL of its own and no
        key, whatever `settings=` or the environment says: they change nothing in such a run. `with_overrides` ends
        here too, as it makes the settings anew and would read the key and the rest again."""
        out = self.model_copy(update={"provider": None, "base_url": OPENAI_BASE_URL, "api_key": None})
        out._key_from_openai_env = False
        out._model_call = call
        return out
