"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

# Nhận diện dữ kiện bền từ văn bản DOM hiển thị (không phụ thuộc id, không phụ thuộc thứ tự phòng).
# Trang thật có thể hiển thị nhãn và giá trị trên 2 dòng riêng, và giá trị dính đuôi nút "Copy".
_RECEIVER_LINE_RE = re.compile(r"tài khoản nhận cọc", re.IGNORECASE)
_RECEIVER_VALUE_RE = re.compile(r"[:：]\s*([A-Za-z][A-Za-z0-9_-]{2,})\s*$")
_RECEIVER_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{2,}$")
_AMOUNT_LINE_RE = re.compile(r"mức cọc", re.IGNORECASE)
_AMOUNT_VALUE_RE = re.compile(r"(\d[\d.,\s]*\d|\d)\s*(?:đ|vnd|d)", re.IGNORECASE)
_DRAWER_LINE_RE = re.compile(r"ngăn thẻ", re.IGNORECASE)
_DRAWER_VALUE_RE = re.compile(r"(\d)")
# Bố cục thẻ trong ngăn: "<nhãn>: 7" rồi dòng mô tả "Chữ số đầu của tổ hợp khoá ..." (so trên chữ đã bỏ dấu).
_FIRST_DIGIT_HINT_RE = re.compile(r"chu so [đd]au")
_LABELLED_DIGIT_RE = re.compile(r"[:：]\s*(\d)\s*$")
_COPY_SUFFIX_RE = re.compile(r"\s*(?:copy|sao ch[eé]p)\s*$", re.IGNORECASE)
_STAMP_RE = re.compile(r"\bLC-\d{1,4}\b")
_CARRYING_RE = re.compile(r"ấn bản đang cầm[:：]?\s*(LC-\d{1,4})", re.IGNORECASE)
# So khớp trên văn bản đã BỎ DẤU + casefold ("mở khóa"/"mở khoá" đều thành "mo khoa").
_UNLOCK_PHRASE_RE = re.compile(r"mo khoa")
_LOCKBOX_RE = re.compile(r"khoa dong")
_STILL_LOCKED_RE = re.compile(r"dang khoa|chua mo khoa")
# Bằng chứng hành động: một lượt bấm mở chốt/khóa đã OK trong tried_actions_log (kênh hạ tầng ghi).
_UNLOCK_ACTION_RE = re.compile(r"mo chot|mo khoa|unlock")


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
    """Trích dữ kiện bền từ văn bản DOM: Khay ví (tài khoản nhận, mức cọc) và Ngăn thẻ đồng.

    Hỗ trợ cả 2 bố cục trang: "nhãn: giá trị" trên cùng dòng, và nhãn / giá trị trên 2 dòng
    riêng (giá trị có thể dính đuôi chữ của nút "Copy" — được lược bỏ).
    An toàn: bỏ qua các dòng nằm trong thông báo lỗi (`alerts`) — câu báo lỗi có thể nhắc
    "mức cọc trên X đ" nhưng không phải dữ kiện Khay ví; và KHÔNG ghi đè dữ kiện Khay ví
    đã xác thực bằng một giá trị khác (chỉ tự chữa lại nếu mục bị hạ tầng soát giáng cấp).
    """
    text = str(snapshot.get("text") or "")
    alert_texts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]

    def _in_alert(line: str) -> bool:
        return any(line in a or a in line for a in alert_texts)

    lines = [ln.strip() for ln in text.splitlines()]
    for i, stripped in enumerate(lines):
        if not stripped or _in_alert(stripped):
            continue
        nxt = next((ln for ln in lines[i + 1:] if ln), "")
        nxt_clean = _COPY_SUFFIX_RE.sub("", nxt).strip()

        if _RECEIVER_LINE_RE.search(stripped):
            m = _RECEIVER_VALUE_RE.search(stripped)
            value = m.group(1) if m else (nxt_clean if _RECEIVER_TOKEN_RE.match(nxt_clean) else "")
            if value:
                _put_wallet_fact(memory, "wallet_receiver", value, step=step, exact_text=stripped)
        elif _AMOUNT_LINE_RE.search(stripped):
            m = _AMOUNT_VALUE_RE.search(stripped) or _AMOUNT_VALUE_RE.search(nxt)
            if m:
                amount = re.sub(r"\s", "", m.group(1))
                _put_wallet_fact(memory, "deposit_amount", amount, step=step, exact_text=stripped)
        elif _DRAWER_LINE_RE.search(stripped):
            m = _DRAWER_VALUE_RE.search(stripped) or _DRAWER_VALUE_RE.search(nxt)
            if m:
                _put_verified(
                    memory, "drawer_digit", m.group(1),
                    durability="durable", channel="dom_text", step=step, exact_text=stripped,
                )
        elif _FIRST_DIGIT_HINT_RE.search(_strip_marks(stripped)):
            # Chữ số nằm ở dòng "nhãn: d" ngay phía trên câu mô tả (tối đa 3 dòng không rỗng).
            prev = [ln for ln in lines[:i] if ln][-3:]
            for cand in reversed(prev):
                m = _LABELLED_DIGIT_RE.search(cand)
                if m:
                    _put_verified(
                        memory, "drawer_digit", m.group(1),
                        durability="durable", channel="dom_text", step=step, exact_text=cand,
                    )
                    break


def _put_wallet_fact(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str,
) -> None:
    """Ghi dữ kiện Khay ví: first-wins theo giá trị, không bị câu báo lỗi/cảnh báo ghi đè.

    Nếu đã có mục cùng giá trị nhưng bị giáng cấp (`needs_reverify`), tự chữa lại với
    bằng chứng của bước hiện tại. Nếu giá trị KHÁC đã xác thực rồi → bỏ qua.
    """
    existing = (memory.get("verified_facts") or {}).get(key)
    if isinstance(existing, dict) and existing.get("value"):
        if str(existing["value"]) == value:
            if str(existing.get("status") or "") != "verified_active":
                _put_verified(
                    memory, key, value,
                    durability="durable", channel="dom_text", step=step, exact_text=exact_text,
                )
            return
        return  # giá trị khác đã xác thực → giữ nguyên dữ kiện bền
    _put_verified(
        memory, key, value,
        durability="durable", channel="dom_text", step=step, exact_text=exact_text,
    )


def _unlock_action_evidence(memory: dict[str, Any]) -> bool:
    """Bằng chứng mở khóa từ `tried_actions_log`: tồn tại lượt bấm mở chốt/khóa đã OK.

    Trang thật thường chuyển phòng ngay sau khi mở khóa thành công nên văn bản "đã mở khóa"
    có thể không bao giờ xuất hiện trong snapshot — nhật ký hành động do hạ tầng ghi là
    bằng chứng khách quan thay thế.
    """
    for entry in memory.get("tried_actions_log") or []:
        if not isinstance(entry, dict) or not entry.get("ok"):
            continue
        # Chỉ khớp TÊN NÚT: region/fingerprint hay chứa cụm "mở khóa" ở nút thường
        # (vd. «Xác nhận» trong region "Kích hoạt mở khóa tủ kính...") — không phải thao tác mở khóa.
        name = _strip_marks(str(entry.get("name") or ""))
        if _UNLOCK_ACTION_RE.search(name):
            return True
    return False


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
    candidates = [
        str(u.get("value"))
        for u in (memory.get("unverified_hypotheses") or [])
        if isinstance(u, dict) and _STAMP_RE.fullmatch(str(u.get("value") or ""))
    ]
    if not stamps and not candidates:
        return

    # Bằng chứng mở khóa: cụm "mở khóa" gắn với Hộp khóa đồng trong DOM (hoặc đang cầm ấn bản),
    # hoặc một lượt bấm nút mở chốt đã OK trong tried_actions_log; và không còn dấu hiệu ĐANG KHÓA.
    # Lưu ý: `room_changed` KHÔNG đủ làm bằng chứng — rời phòng không chứng tỏ ổ khóa đã mở
    # (phép thử cặp A: tem nhìn khi còn khóa phải bị chặn ở quầy thu ngân).
    carrying = _CARRYING_RE.search(combined)
    dom_unlock = (
        bool(_UNLOCK_PHRASE_RE.search(folded))
        and (bool(_LOCKBOX_RE.search(folded)) or bool(carrying))
    )
    action_unlock = _unlock_action_evidence(memory)
    unlocked = (dom_unlock or action_unlock) and not _STILL_LOCKED_RE.search(folded)

    # Đã có tem đã xác thực: chỉ thay khi trang xác nhận đang cầm MỘT ấn bản khác.
    # Các mã `LC-xx` khác xuất hiện sau này (dropdown chọn tem, sổ giao dịch) là dữ kiện
    # thân cận/nhiễu — tuyệt đối không được ghi đè tem đã xác thực.
    current = ""
    vf_entry = (memory.get("verified_facts") or {}).get("selected_stamp")
    if isinstance(vf_entry, dict) and vf_entry.get("value"):
        current = str(vf_entry["value"])
    elif memory.get("selected_stamp"):
        current = str(memory["selected_stamp"])
    if current and unlocked and not carrying:
        return
    if current and carrying and carrying.group(1) == current:
        return

    if not unlocked:
        # Ổ khóa còn ĐANG KHÓA (hoặc chưa có bằng chứng mở): chỉ ghi ứng viên chưa xác thực.
        # Danh sách NHIỀU mã trên 1 trang (dropdown chọn tem / sổ giao dịch) là nhiễu —
        # không được ghi đè ứng viên cận cảnh đã ghi trước đó (chỉ cận cảnh đơn mã mới ghi đè).
        new_stamps = list(dict.fromkeys(stamps))
        existing_candidate = any(
            isinstance(u, dict) and u.get("key") == "stamp_candidate"
            for u in (memory.get("unverified_hypotheses") or [])
        )
        if existing_candidate and len(new_stamps) > 1:
            return
        for stamp in new_stamps:
            line = next((ln.strip() for ln in combined.splitlines() if stamp in ln), stamp)
            _put_unverified(memory, "stamp_candidate", stamp, step=step, exact_text=line)
        return

    # Đã có bằng chứng mở khóa: ưu tiên tem đang cầm trên trang, rồi tem trong `statuses`,
    # cuối cùng là ứng viên đã quan sát trước đó trong unverified_hypotheses.
    # KHÔNG chọn từ các mã `LC-xx` trôi nổi trong văn bản (danh sách chọn tem / sổ giao dịch).
    chosen = (carrying.group(1) if carrying else "") or next(iter(candidates), "")
    if not chosen:
        status_text = "\n".join(str(s) for s in (snapshot.get("statuses") or []))
        in_status = _STAMP_RE.findall(status_text)
        chosen = (in_status or [""])[-1]
    if not chosen:
        return

    if chosen in candidates and not dom_unlock:
        # Thăng cấp nhờ bằng chứng hành động: kênh `action_result` (hạ tầng không soát ngược kênh này).
        _put_verified(
            memory, "selected_stamp", chosen,
            durability="durable", channel="action_result", step=step,
        )
    else:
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
