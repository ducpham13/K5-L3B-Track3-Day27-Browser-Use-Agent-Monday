"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_CHARS = 60_000

_MULTI_BLANK = re.compile(r"\n{3,}")
_TRAILING_WS = re.compile(r"[ \t]+$", re.MULTILINE)
_BBOX = re.compile(r',?\s*"bbox"\s*:\s*\{[^}]*?\}')
_EMPTY_FIELDS = re.compile(
    r',?\s*"(?:described_by|href|src|native_id|input_type)"\s*:\s*""'
)
_NULL_CHECKED = re.compile(r',?\s*"checked"\s*:\s*null')
_DANGLING_COMMA_OBJ = re.compile(r",(\s*[}\]])")
_LEADING_COMMA = re.compile(r"([\[{])\s*,")

# Khối `<tag>\n...\n</tag>` do runtime dựng (delegation, progress_log, verified_facts, ...).
_BLOCK_RE = re.compile(r"<(?P<tag>[a-z_]+)>\n(?P<body>.*?)\n</(?P=tag)>", re.DOTALL)
# Danh sách phần tử tương tác (JSON thụt dòng) nằm cuối khối `<current_snapshot>`.
_TEXT_BLOCKS = frozenset({"current_snapshot", "room_context"})  # chữ trang + lịch sử: không đụng cấu trúc
_REFS_RE = re.compile(r"(interactive_refs:\n)(?P<json>\[.*?\])(\n</current_snapshot>)", re.DOTALL)

# Lịch sử thao tác xuyên phòng: chỉ giữ các lần THẤT BẠI của phòng hiện tại
# (thao tác thành công gần nhất đã có sẵn trong `<room_context>` do runtime dựng).
_MAX_FAILED_ACTIONS = 6
_FAILED_ACTION_KEYS = ("step", "action_type", "name", "region", "gate_verdict", "error_code", "detail")


def _compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _split_json_tail(body: str) -> tuple[str, Any] | None:
    """Tách `body` thành (phần chữ dẫn đầu, giá trị JSON) nếu phần đuôi là JSON hợp lệ."""
    for m in re.finditer(r"^[\[{]", body, re.MULTILINE):
        head, tail = body[: m.start()], body[m.start():]
        try:
            return head, json.loads(tail)
        except ValueError:
            continue
    return None


def _is_failed_action(entry: Mapping[str, Any]) -> bool:
    if entry.get("ok") is False:
        return True
    verdict = str(entry.get("gate_verdict") or "ALLOW").upper()
    code = str(entry.get("error_code") or "OK").upper()
    return verdict != "ALLOW" or code != "OK"


def _slim_progress_log(prog: Any, screen_index: Any) -> Any:
    """Bỏ nhật ký thao tác của các phòng cũ + thao tác thành công; giữ phần còn lại nguyên vẹn."""
    if not isinstance(prog, dict):
        return prog
    log = prog.get("tried_actions_log")
    if not isinstance(log, list):
        return prog
    current = [
        e for e in log
        if isinstance(e, Mapping) and (screen_index is None or e.get("screen_index") == screen_index)
    ]
    failed = [
        {k: e[k] for k in _FAILED_ACTION_KEYS if e.get(k) not in (None, "")}
        for e in current
        if _is_failed_action(e)
    ][-_MAX_FAILED_ACTIONS:]
    slim = {k: v for k, v in prog.items() if k != "tried_actions_log"}
    slim["failed_actions_this_room"] = failed
    slim["actions_this_room"] = len(current)
    return slim


def _compact_blocks(prompt: str, screen_index: Any) -> str:
    """Viết lại JSON thụt dòng của từng khối thành JSON gọn; khối không phải JSON giữ nguyên."""

    def repl(m: re.Match[str]) -> str:
        tag, body = m.group("tag"), m.group("body")
        if tag in _TEXT_BLOCKS:
            return m.group(0)
        parsed = _split_json_tail(body)
        if parsed is None:
            return m.group(0)
        head, value = parsed
        if tag == "progress_log":
            value = _slim_progress_log(value, screen_index)
        return f"<{tag}>\n{head}{_compact_json(value)}\n</{tag}>"

    return _BLOCK_RE.sub(repl, prompt)


def _compact_refs(prompt: str) -> str:
    def repl(m: re.Match[str]) -> str:
        try:
            refs = json.loads(m.group("json"))
        except ValueError:
            return m.group(0)
        lines = "\n".join(_compact_json(r) for r in refs) if isinstance(refs, list) else _compact_json(refs)
        return f"{m.group(1)}{lines}{m.group(3)}"

    return _REFS_RE.sub(repl, prompt)


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn default_prompt để giảm token đầu vào mà không bỏ dữ kiện cần cho quyết định.

    - JSON thụt dòng (delegation, Working Memory, route, interactive_refs) → JSON gọn (mỗi phần tử 1 dòng).
    - `progress_log.tried_actions_log` xuyên phòng → chỉ các lần thất bại của phòng hiện tại
      (chuỗi thao tác gần nhất đã có trong `<room_context>`); `rooms_completed`/`page_events` giữ nguyên.
    - Cắt whitespace thừa, bbox, trường rỗng.
    Lỗi bất kỳ ở bước nén cấu trúc → giữ bản chỉ làm sạch whitespace (không bao giờ làm hỏng prompt).
    """
    if not default_prompt:
        return default_prompt

    _ = (snapshot, route)
    screen_index = (ctx or {}).get("screen_index") if isinstance(ctx, Mapping) else None
    result = default_prompt

    try:
        result = _compact_blocks(result, screen_index)
        result = _compact_refs(result)
    except Exception:  # noqa: BLE001 — nén là tối ưu, không được làm gãy bước
        result = default_prompt

    result = _MULTI_BLANK.sub("\n\n", result)
    result = _TRAILING_WS.sub("", result)

    result = _BBOX.sub("", result)
    result = _EMPTY_FIELDS.sub("", result)
    result = _NULL_CHECKED.sub("", result)

    result = _DANGLING_COMMA_OBJ.sub(r"\1", result)
    result = _LEADING_COMMA.sub(r"\1", result)

    if len(result) > _MAX_CHARS:
        result = result[:_MAX_CHARS]

    return result
