"""Untrusted text inside a prompt: make our data tags and chat-template markers harmless.

Prompts wrap data (memory, code, summaries, plans) in tags such as `<source>`. Text inside the
data that looks like one of those tags, or like a chat-template boundary, could end the block
early or fake a new turn. `defang` escapes just those markers; the rest of the text is unchanged.
Shared by the conversations, projects and workflow modules. No I/O.
"""

import re
from collections.abc import Sequence
from typing import Protocol

# Every tag any prompt wraps data in (open and close, also the bare word "retrieved"). One list
# for all prompts: data can end up next to any section, so it must not open or close any of them.
PROMPT_TAGS = (
    "project", "project_profile", "project_memory", "stage", "requirement", "plan",
    "pinned_items", "conversation_summary", "previous_summary", "new_messages",
    "retrieved_context", "retrieved", "source",
)  # fmt: skip

_MARKERS = re.compile(
    rf"</?\s*({'|'.join(PROMPT_TAGS)})\b"
    r"|<\||\|>"
    r"|\[/?INST\]"
    r"|<</?SYS>>",
    re.IGNORECASE,
)


def _escape(match: re.Match[str]) -> str:
    return match.group(0).replace("<", "&lt;").replace(">", "&gt;").replace("[", "&#91;")


def defang(text: str) -> str:
    """`</source>` becomes `&lt;/source>`, `<|im_start|>` becomes `&lt;|im_start|&gt;`,
    `[INST]` becomes `&#91;INST]`. The text stays readable; it just can't open or close a
    block whose tag is in PROMPT_TAGS."""
    return _MARKERS.sub(_escape, text)


def defang_attr(value: str) -> str:
    """A repo-derived string (path, symbol, language) for a quoted tag attribute: defanged,
    then `&`, `"` and newlines escaped, so it can't end the attribute or the tag."""
    return defang(value).replace("&", "&amp;").replace('"', "&quot;").replace("\n", " ")


class Source(Protocol):
    """A piece of project code for a prompt (rag's RetrievedBlock)."""

    path: str
    start_line: int
    end_line: int
    symbol: str | None
    language: str | None
    text: str


def retrieved_text(blocks: Sequence[Source]) -> str:
    """Code as `<source>` data inside one `<retrieved_context>`, or nothing."""
    if not blocks:
        return ""
    parts = []
    for b in blocks:
        attrs = f'path="{defang_attr(b.path)}" lines="{b.start_line}-{b.end_line}"'
        if b.symbol:
            attrs += f' symbol="{defang_attr(b.symbol)}"'
        if b.language:
            attrs += f' language="{defang_attr(b.language)}"'
        parts.append(f"<source {attrs}>\n{defang(b.text)}\n</source>")
    return "<retrieved_context>\n" + "\n".join(parts) + "\n</retrieved_context>"
