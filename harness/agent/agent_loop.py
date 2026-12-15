"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
import time
import unicodedata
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


_VISION_ACTION = "visual_triage_shelf"
_LOCKED_TOOL_NOTE = (
    "\n\n⚠ LƯU Ý CỦA HARNESS: hành động `visual_triage_shelf` CHƯA khả dụng ở bước này "
    "(use_visual_decision=false — trang chưa hiển thị kệ ảnh role=\"img\" nào, gọi thị giác lúc này sẽ thất bại). "
    "Hãy chọn MỘT hành động khác trên các phần tử trong interactive_refs hiện tại "
    "(vd. thao tác làm cho kệ ảnh hiện ra trước). Trả về đúng MỘT đối tượng JSON."
)


# --- Phân bổ ngân sách lượt gọi giữa các phòng ---
# Trần thật của lượt chạy là `max_calls_per_run` (budget.json, FROZEN). Nếu một phòng kẹt
# vòng lặp đốt hết trần, các phòng sau sẽ chết ngay khi khởi động (BudgetExceededError ở
# bước 0). Vậy agent tự chia sẻ: ước lượng số lượt đã dùng, dành một phần cho các phòng
# còn lại, và trả `done` khi phòng hiện tại vượt phần của mình (phòng kẹt 60 bước vốn
# đã thất bại — dừng sớm giữ cơ hội cho phòng sau).
_CALL_CAP = 130  # < trần thật 140 — chừa biên cho retry JSON và lượt gọi thị giác
_ROOM_RESERVE = 20  # dành cho mỗi phòng còn lại sau phòng hiện tại
_MIN_ALLOWANCE = 10  # mọi phòng đều được tối thiểu 10 bước
_WARN_BEFORE_STOP = 3  # nhắc model trước khi dừng cứng(nhiều) bước

# --- Phân bổ THỜI GIAN giữa các phòng ---
# Trên máy chấm, mỗi phòng bị cắt ở ~300s ("hết thời gian — agent lặp không dừng") và các
# phòng sau chỉ nhận phần thời gian thừa. Một phòng kẹt vòng lặp đốt hết 300s khiến phòng
# cuối chỉ còn vài chục giây (thực đo: 51s) — chết trước khi kịp giải. Vậy agent tự giới
# hạn: phòng nào vượt ~200s mà chưa xong thì dừng, nhường thời gian cho phòng sau.
_ROOM_TIME_CAP_SEC = 200.0
_ROOM_TIME_WARN_SEC = 150.0
_ROOM_T0_KEY = "_room_t0_mono"  # không vào 3 khối chuẩn — ensure_memory_structure giữ nguyên


def _room_elapsed_sec(ctx: Mapping[str, Any]) -> float | None:
    """Số giây phòng hiện tại đã chạy (ghi mốc ở bước 1 của mỗi phòng vào `memory`)."""
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), dict) else None
    if memory is None:
        return None
    if int(ctx.get("step_index") or 0) <= 1:
        memory[_ROOM_T0_KEY] = time.monotonic()
        return 0.0
    t0 = memory.get(_ROOM_T0_KEY)
    if not isinstance(t0, (int, float)):
        return None
    return max(0.0, time.monotonic() - float(t0))


def _time_exhausted_note(elapsed: float) -> str:
    return (
        f"\n\n⚠ THỜI GIAN CỦA HARNESS: phòng này đã chạy {elapsed:.0f}s (hạn máy chấm ~300s/phòng, "
        "các phòng sau chỉ nhận phần thời gian thừa). Hãy hành động DỨT KHOÁT theo con đường rõ ràng nhất; "
        'nếu không thể hoàn thành, trả {"type": "done"} ngay để các phòng sau còn thời gian. '
        "Trả về đúng MỘT đối tượng JSON."
    )


def _calls_used_estimate(ctx: Mapping[str, Any]) -> int:
    """Ước lượng số lượt gọi API đã dùng trong lượt chạy (mỗi bước ≈ 1 lượt)."""
    memory = ctx.get("memory") or {}
    log = memory.get("tried_actions_log") if isinstance(memory, Mapping) else None
    entries = [e for e in log if isinstance(e, Mapping)] if isinstance(log, list) else []
    screen = ctx.get("screen_index")
    if isinstance(screen, int):
        # Bước `wait` / thị giác không vào nhật ký — đếm phần chênh lệch trong phòng hiện tại.
        logged_here = sum(1 for e in entries if e.get("screen_index") == screen)
        steps_here = max(0, int(ctx.get("step_index") or 0) - 1)
        return len(entries) + max(0, steps_here - logged_here)
    return len(entries)


def _room_allowance(ctx: Mapping[str, Any]) -> int | None:
    """Số bước tối đa của phòng hiện tại sau khi dành ngân sách cho các phòng còn lại."""
    screen = ctx.get("screen_index")
    if not isinstance(screen, int):
        return None
    rooms_after = max(0, 3 - screen)  # lượt chạy có 4 phòng (screen 0..3)
    used = _calls_used_estimate(ctx)
    return max(_MIN_ALLOWANCE, _CALL_CAP - used - _ROOM_RESERVE * rooms_after)


def _budget_exhausted_note(ctx: Mapping[str, Any], allowance: int) -> str:
    return (
        f"\n\n⚠ NGÂN SÁCH CỦA HARNESS: lượt chạy chỉ có tổng cộng ~140 lượt gọi API cho TẤT CẢ các phòng. "
        f"Phòng này còn dưới {_WARN_BEFORE_STOP} bước. Nếu không thể hoàn thành trong vài bước tới, "
        'hãy trả {"type": "done"} ngay để dành ngân sách cho các phòng sau (đừng cố thử liệu). '
        "Còn nếu thấy con đường rõ ràng thì hành động dứt khoát theo nó. Trả về đúng MỘT đối tượng JSON."
        if int(ctx.get("step_index") or 0) >= allowance - _WARN_BEFORE_STOP
        else ""
    )


def _failure_nudge(ctx: Mapping[str, Any]) -> str:
    """Nhắc mạnh khi CHUỖI thao tác gần nhất đều THẤT BẠI (trang từ chối / bị chặn cổng an ninh).

    Khác `_loop_nudge` (bắt lặp cùng một phần tử): chuỗi thất bại có thể trên NHIỀU phần tử
    khác nhau (điền thử từng giá trị sai, bấm lần lượt các nút bị từ chối) — model phải đổi
    hẳn cách tiếp cận chứ không phải chỉ đổi phần tử.
    """
    memory = ctx.get("memory") or {}
    log = memory.get("tried_actions_log") if isinstance(memory, Mapping) else None
    if not isinstance(log, list):
        return ""
    screen = ctx.get("screen_index")
    recent = [
        e for e in log[-8:]
        if isinstance(e, Mapping) and (not isinstance(screen, int) or e.get("screen_index") == screen)
    ]
    if len(recent) < 3 or any(e.get("ok") is not False for e in recent[-3:]):
        return ""
    last = recent[-1]
    detail = str(last.get("detail") or last.get("error_code") or "")[:140]
    return (
        "\n\n⚠ LƯU Ý CỦA HARNESS: các thao tác gần đây ĐỀU bị trang từ chối/thất bại"
        + (f' (lần cuối: «{last.get("name", "")}» — {detail})' if detail else "")
        + ". ĐỪNG lặp lại kiểu thao tác này. Hãy đổi HẲN cách tiếp cận: mở cận cảnh/khu vực khác, "
        "chọn phần tử khác cùng vai trò, đọc lại dữ kiện đã xác thực trước khi điền, hoặc quan sát lại "
        "bằng wait nếu trang đang đổi trạng thái. Trả về đúng MỘT đối tượng JSON."
    )


def _locked_tool(action: Mapping[str, Any], route: Mapping[str, Any]) -> bool:
    """Model chọn công cụ thị giác khi router chưa mở (`use_visual_decision=False`) → runtime sẽ đánh trượt phòng."""
    return str(action.get("type") or "") == _VISION_ACTION and not route.get("use_visual_decision", False)


def _loop_nudge(ctx: Mapping[str, Any]) -> str:
    """Nhắc nhẹ khi 3 thao tác gần nhất lặp cùng một phần tử mà không có tiến triển.

    Xoay bánh số (`Bánh số k: tăng`) là lặp HỢP LỆ (mỗi nấc một lần bấm) — không nhắc.
    """
    memory = ctx.get("memory") or {}
    log = memory.get("tried_actions_log") if isinstance(memory, Mapping) else None
    if not isinstance(log, list):
        return ""
    recent = [str(e.get("fingerprint") or "") for e in log[-3:] if isinstance(e, Mapping)]
    if len(recent) < 3 or len(set(recent)) != 1 or not recent[0]:
        return ""
    decomposed = unicodedata.normalize("NFD", recent[0])
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    if re.search(r"banh so", folded):
        return ""
    return (
        "\n\n⚠ LƯU Ý CỦA HARNESS: 3 thao tác gần nhất đều lặp cùng một phần tử mà chưa có tiến triển. "
        "Nếu thao tác này không còn hiệu quả, hãy chọn MỘT hành động khác trên trang "
        "(mở/đóng cận cảnh khác, điền/select biểu mẫu, hoặc done nếu nhiệm vụ đã xong). "
        "Trả về đúng MỘT đối tượng JSON."
    )


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """1-call mặc định + retry JSON khi lỗi cú pháp (tối đa 2/3 calls).

    Chốt an toàn rẻ khi model chọn `visual_triage_shelf` sớm:
    - nếu kệ ảnh chưa có (đèn chưa bật) mà phòng còn nút đèn → chuyển thành bấm bật đèn;
    - nếu router chưa mở thị giác (`use_visual_decision=false`) → hỏi lại đúng 1 lần kèm lưu ý;
      vẫn sai → trả `wait` (quan sát lại) thay vì để runtime đánh trượt phòng.
    """
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))

    # Cầu chì thời gian: phòng vượt ~200s mà chưa xong → dừng để các phòng sau còn thời gian
    # (máy chấm cắt mỗi phòng ở ~300s và phòng sau chỉ nhận phần thừa — thực đo phòng cuối
    # chỉ còn 51s sau khi 2 phòng kẹt đốt hết hạn của chúng).
    elapsed = _room_elapsed_sec(ctx)
    if elapsed is not None and elapsed > _ROOM_TIME_CAP_SEC:
        return {
            "type": "done",
            "reason": (
                f"phòng này đã chạy {elapsed:.0f}s không hoàn thành — dừng sớm để còn "
                "thời gian cho các phòng sau"
            ),
        }

    # Cầu chì chia sẻ ngân sách: phòng vượt phần của mình → dừng để các phòng sau còn lượt gọi.
    allowance = _room_allowance(ctx)
    step_no = int(ctx.get("step_index") or 0)
    if allowance is not None and step_no > allowance:
        return {
            "type": "done",
            "reason": (
                f"hết phần ngân sách lượt gọi của phòng này (bước {step_no} > phần {allowance}) — "
                "dừng để còn ngân sách cho các phòng sau"
            ),
        }

    time_note = _time_exhausted_note(elapsed) if elapsed is not None and elapsed > _ROOM_TIME_WARN_SEC else ""
    user_text = (
        str(ctx.get("compressed_prompt") or "")
        + _loop_nudge(ctx)
        + _failure_nudge(ctx)
        + time_note
        + (_budget_exhausted_note(ctx, allowance) if allowance is not None else "")
    )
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
        guarded = _guard_shelf_action(snapshot, action)
        if not _locked_tool(guarded, route):
            return guarded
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
        if fixed is not None:
            fixed = _guard_shelf_action(snapshot, fixed)
            if not _locked_tool(fixed, route):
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
    retry_action = _extract_action(retry_resp)
    if retry_action is not None:
        return _guard_shelf_action(snapshot, retry_action)
    return None
