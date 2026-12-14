"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MULTI_BLANK = re.compile(r"\n{3,}")
_TRAILING_WS = re.compile(r"[ \t]+$", re.MULTILINE)
_BBOX = re.compile(r',?\s*"bbox"\s*:\s*\{[^}]*?\}')
_EMPTY_FIELDS = re.compile(
    r',?\s*"(?:described_by|href|src|native_id|input_type)"\s*:\s*""'
)
_NULL_CHECKED = re.compile(r',?\s*"checked"\s*:\s*null')
_DANGLING_COMMA_OBJ = re.compile(r",(\s*[}\]])")
_LEADING_COMMA = re.compile(r"([\[{])\s*,")


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn default_prompt: cắt whitespace thừa, bbox, trường rỗng; giữ nguyên delegation/verified_facts/refs/alerts."""
    if not default_prompt:
        return default_prompt

    _ = (snapshot, route, ctx)
    result = default_prompt

    result = _MULTI_BLANK.sub("\n\n", result)
    result = _TRAILING_WS.sub("", result)

    result = _BBOX.sub("", result)
    result = _EMPTY_FIELDS.sub("", result)
    result = _NULL_CHECKED.sub("", result)

    result = _DANGLING_COMMA_OBJ.sub(r"\1", result)
    result = _LEADING_COMMA.sub(r"\1", result)

    if len(result) > 60_000:
        result = result[:60_000]

    return result
