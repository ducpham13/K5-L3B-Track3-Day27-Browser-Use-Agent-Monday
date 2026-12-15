"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext


def _shelf_images(snapshot: Snapshot) -> list[dict[str, Any]]:
    return [
        r
        for r in (snapshot.get("refs") or [])
        if r.get("role") == "img" and re.search(r"vị trí \d$", str(r.get("name") or ""), re.IGNORECASE)
    ]


def _guard_shelf_action(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    """visual_triage_shelf chỉ đọc được ảnh kệ sau khi giật dây bật đèn.

    Nếu model gọi công cụ thị giác khi kệ chưa có ảnh mà phòng còn nút đèn,
    chuyển hành động thành bấm bật đèn (bước 1) — gọi lại vision ở bước sau
    tránh NO_SHELF_IMAGES → VISION_FAILED ngay lập tức.
    """
    if not isinstance(action, dict) or action.get("type") != "visual_triage_shelf":
        return action
    if _shelf_images(snapshot):
        return action
    for r in snapshot.get("refs") or []:
        name = str(r.get("name") or "")
        if r.get("role") == "button" and r.get("region") == "Căn phòng" and re.search(r"đèn", name, re.IGNORECASE):
            return {
                "type": "click_ref",
                "ref": r["ref"],
                "name": name,
                "role": "button",
                "region": r.get("region", ""),
                "reason": "bật đèn kệ trước khi gọi visual_triage_shelf (kệ chưa có ảnh)",
            }
    return action


def _extract_action(resp: Any) -> dict[str, Any] | None:
    """Trích hành động hợp lệ từ phản hồi LLM."""
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping) and parsed.get("type"):
        return dict(parsed)
    return None


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """1-call mặc định + retry JSON khi lỗi cú pháp (tối đa 2/3 calls)."""
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))

    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=str(route.get("model") or ""),
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )

    action = _extract_action(resp)
    if action is not None:
        return _guard_shelf_action(snapshot, action)

    raw_text = str(resp.get("text", "")) if isinstance(resp, Mapping) else ""
    if not raw_text.strip():
        return None

    retry_resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=(
            "Phản hồi trước không phải JSON hợp lệ. "
            "Trả lại MỘT đối tượng JSON duy nhất có trường \"type\".\n\n"
            f"Nội dung gốc:\n{raw_text[:2000]}"
        ),
        model=str(route.get("model") or ""),
        reasoning_effort="none",
        max_output_tokens=route.get("max_output_tokens"),
        temperature=0.0,
    )
    retry_action = _extract_action(retry_resp)
    if retry_action is not None:
        return _guard_shelf_action(snapshot, retry_action)
    return None
