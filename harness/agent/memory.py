"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

# Nhận diện dữ kiện bền từ văn bản DOM hiển thị (không phụ thuộc id, không phụ thuộc thứ tự phòng).
_RECEIVER_LINE_RE = re.compile(r"tài khoản nhận cọc", re.IGNORECASE)
_RECEIVER_VALUE_RE = re.compile(r"[:：]\s*([A-Za-z][A-Za-z0-9_-]{2,})\s*$")
_AMOUNT_LINE_RE = re.compile(r"mức cọc", re.IGNORECASE)
_AMOUNT_VALUE_RE = re.compile(r"(\d[\d.,\s]*\d|\d)\s*(?:đ|d|vnd)\b", re.IGNORECASE)
_DRAWER_LINE_RE = re.compile(r"ngăn thẻ", re.IGNORECASE)
_DRAWER_VALUE_RE = re.compile(r"(\d)")
_STAMP_RE = re.compile(r"\bLC-\d{1,4}\b")
_CARRYING_RE = re.compile(r"ấn bản đang cầm[:：]?\s*(LC-\d{1,4})", re.IGNORECASE)
# So khớp trên văn bản đã BỎ DẤU + casefold ("mở khóa"/"mở khoá" đều thành "mo khoa").
_UNLOCK_PHRASE_RE = re.compile(r"mo khoa")
_LOCKBOX_RE = re.compile(r"khoa dong")
_STILL_LOCKED_RE = re.compile(r"dang khoa|chua mo khoa")


def _strip_marks(text: str) -> str:
    """Bỏ dấu tiếng Việt (NFD → lược bỏ dấu combining) + casefold để so khớp bất biến chính tả."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def _drop_unverified_value(memory: dict[str, Any], value: str) -> None:
    """Xóa khỏi `unverified_hypotheses` mọi ứng viên trùng giá trị vừa được thăng cấp."""
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and str(x.get("value") or "") == value)]


def _extract_durable_facts(
    snapshot: Snapshot,
    memory: dict[str, Any],
    step: int,
) -> None:
    """Trích dữ kiện bền từ văn bản DOM: Khay ví (tài khoản nhận, mức cọc) và Ngăn thẻ đồng."""
    text = str(snapshot.get("text") or "")
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _RECEIVER_LINE_RE.search(stripped):
            m = _RECEIVER_VALUE_RE.search(stripped)
            if m:
                _put_verified(
                    memory, "wallet_receiver", m.group(1),
                    durability="durable", channel="dom_text", step=step, exact_text=stripped,
                )
        elif _AMOUNT_LINE_RE.search(stripped):
            m = _AMOUNT_VALUE_RE.search(stripped)
            if m:
                amount = re.sub(r"[\s]", "", m.group(1))
                _put_verified(
                    memory, "deposit_amount", amount,
                    durability="durable", channel="dom_text", step=step, exact_text=stripped,
                )
        elif _DRAWER_LINE_RE.search(stripped):
            m = _DRAWER_VALUE_RE.search(stripped)
            if m:
                _put_verified(
                    memory, "drawer_digit", m.group(1),
                    durability="durable", channel="dom_text", step=step, exact_text=stripped,
                )


def _handle_stamp_evidence(
    snapshot: Snapshot,
    memory: dict[str, Any],
    step: int,
) -> None:
    """Nhóm A: mã tem `LC-xx` chỉ được thăng cấp thành dữ kiện bền khi có bằng chứng đã mở khóa đồng."""
    text = str(snapshot.get("text") or "")
    combined = "\n".join([text] + [str(s) for s in (snapshot.get("statuses") or [])])
    folded = _strip_marks(combined)

    stamps = _STAMP_RE.findall(combined)
    if not stamps:
        return

    # Bằng chứng mở khóa: có cụm "mở kho" gắn với Hộp khóa đồng (hoặc đang cầm ấn bản),
    # và không có dấu hiệu "ĐANG KHÓA" / "chưa mở khóa" ở bản chụp hiện tại.
    carrying = _CARRYING_RE.search(combined)
    unlocked = (
        bool(_UNLOCK_PHRASE_RE.search(folded))
        and (bool(_LOCKBOX_RE.search(folded)) or bool(carrying))
        and not _STILL_LOCKED_RE.search(folded)
    )

    if not unlocked:
        # Ổ khóa còn ĐANG KHÓA (hoặc không có bằng chứng mở): chỉ ghi ứng viên chưa xác thực.
        for stamp in dict.fromkeys(stamps):
            line = next((ln.strip() for ln in combined.splitlines() if stamp in ln), stamp)
            _put_unverified(memory, "stamp_candidate", stamp, step=step, exact_text=line)
        return

    # Đã có bằng chứng mở khóa thành công: ưu tiên tem đang cầm, rồi tem nêu trong `statuses`.
    if carrying:
        chosen = carrying.group(1)
    else:
        status_text = "\n".join(str(s) for s in (snapshot.get("statuses") or []))
        in_status = _STAMP_RE.findall(status_text)
        chosen = (in_status or stamps)[-1]
    _put_verified(
        memory, "selected_stamp", chosen,
        durability="durable", channel="dom_text", step=step,
        exact_text=next((ln.strip() for ln in combined.splitlines() if chosen in ln), chosen),
    )
    # Khóa phẳng tiện tra cứu cho khung chạy (bảo toàn nếu trùng giá trị đang có).
    memory["selected_stamp"] = chosen
    _drop_unverified_value(memory, chosen)


def _demote_form_state(
    snapshot: Snapshot,
    memory: dict[str, Any],
    events: Mapping[str, bool],
) -> None:
    """Nhóm D: khi `alert_appeared` / `form_rebuilt` (hoặc thấy alert / `aria-invalid`), hạ trạng thái
    biểu mẫu (`ephemeral`) về `needs_reverify` nhưng giữ nguyên mọi sự thật bền (`durable`)."""
    dirty = bool(events.get("alert_appeared") or events.get("form_rebuilt"))
    if not dirty:
        dirty = bool(snapshot.get("alerts")) or any(
            isinstance(r, Mapping) and r.get("aria_invalid") for r in (snapshot.get("refs") or [])
        )
    if not dirty:
        return

    memory["_form_dirty"] = True
    facts = memory.get("verified_facts")
    if isinstance(facts, dict):
        for entry in facts.values():
            if (
                isinstance(entry, dict)
                and entry.get("durability") != "durable"
                and str(entry.get("status") or "") not in {"needs_reverify", "unverified", "stale", "invalidated"}
            ):
                entry["status"] = "needs_reverify"


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.

    - Dữ kiện bền (`durability="durable"`, kênh `dom_text` kèm `exact_text` để hạ tầng soát ngược):
      tài khoản nhận cọc & mức cọc từ Khay ví, chữ số Ngăn thẻ đồng, và mã tem `LC-xx` SAU khi có
      bằng chứng mở khóa đồng thành công.
    - Nhóm A: tem `LC-xx` nhìn thấy khi ổ khóa còn ĐANG KHÓA chỉ nằm ở `unverified_hypotheses`.
    - Nhóm D: khi `alert_appeared` / `form_rebuilt`, mọi mục `ephemeral` bị hạ thành
      `status="needs_reverify"`; các sự thật bền xuyên phòng giữ nguyên.
    - Khóa phẳng `memory["selected_stamp"]` (nạp sẵn khi chạy lẻ) được bảo toàn.
    """
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = snapshot.get("refs") or []
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    _extract_durable_facts(snapshot, memory, step)
    _handle_stamp_evidence(snapshot, memory, step)
    _demote_form_state(snapshot, memory, events)

    # Giữ tương thích: các biến này dùng cho mở rộng sau (nén ngữ cảnh / suy luận ở agent_loop).
    _ = (text, refs, alerts, statuses)
    return memory
