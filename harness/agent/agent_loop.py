"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext


def _extract_action(resp: Any) -> dict[str, Any] | None:
    """Trích hành động hợp lệ từ phản hồi LLM."""
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping) and parsed.get("type"):
        return dict(parsed)
    return None


_VISION_ACTION = "visual_triage_shelf"
_LOCKED_TOOL_NOTE = (
    "\n\n⚠ LƯU Ý CỦA HARNESS: hành động `visual_triage_shelf` CHƯA khả dụng ở bước này "
    "(use_visual_decision=false — trang chưa hiển thị kệ ảnh role=\"img\" nào, gọi thị giác lúc này sẽ thất bại). "
    "Hãy chọn MỘT hành động khác trên các phần tử trong interactive_refs hiện tại "
    "(vd. thao tác làm cho kệ ảnh hiện ra trước). Trả về đúng MỘT đối tượng JSON."
)


def _locked_tool(action: Mapping[str, Any], route: Mapping[str, Any]) -> bool:
    """Model chọn công cụ thị giác khi router chưa mở (`use_visual_decision=False`) → runtime sẽ đánh trượt phòng."""
    return str(action.get("type") or "") == _VISION_ACTION and not route.get("use_visual_decision", False)


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """1-call mặc định + retry JSON khi lỗi cú pháp (tối đa 2/3 calls).

    Chốt an toàn rẻ: nếu model chọn `visual_triage_shelf` khi router CHƯA bật thị giác (kệ ảnh chưa hiện),
    hỏi lại đúng 1 lần kèm lưu ý; vẫn sai → trả `wait` (quan sát lại) thay vì để runtime đánh trượt phòng.
    """
    _ = snapshot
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
        if not _locked_tool(action, route):
            return action
        fix_resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text + _LOCKED_TOOL_NOTE,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )
        fixed = _extract_action(fix_resp)
        if fixed is not None and not _locked_tool(fixed, route):
            return fixed
        return {"type": "wait", "reason": "công cụ thị giác chưa khả dụng (kệ ảnh chưa hiện) — quan sát lại trang"}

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
    return _extract_action(retry_resp)
