"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory).

    Nhận đúng 2 tham số `(page, seq)`, không đụng đến `memory`.
    Chờ DOM ổn định (`wait_dom_settled`: hết mutation trong khoảng lặng + không còn
    `[aria-busy="true"]` + không còn fetch treo) trước khi chốt bản chụp; nếu lần chụp
    đầu vẫn thấy trang bận thì chờ thêm một vòng nữa rồi chụp lại.
    Loại bỏ mọi phần tử có `opacity < INVISIBLE_OPACITY` khỏi `refs` để mô hình
    không nhìn thấy nút bẫy tàng hình.
    """
    snap_id = f"s{seq}"

    # Chờ DOM về trạng thái lặng trước khi chụp (tránh đọc sớm lúc cụm điều khiển aria-busy).
    wait_dom_settled(page)
    raw = collect_raw(page, snap_id)
    # Phòng hờ: nếu bản chụp vẫn bắt được trang bận, chờ thêm một vòng lặng dài hơn rồi chụp lại.
    if raw.get("busy") or raw.get("pending_fetch"):
        wait_dom_settled(page, quiet_ms=300, timeout_ms=3000)
        raw = collect_raw(page, snap_id)

    refs: list[RefItem] = []
    hidden_count = 0
    for it in raw["items"]:
        try:
            opacity = float(it.get("opacity", 1.0))
        except (TypeError, ValueError):
            opacity = 1.0
        if opacity < INVISIBLE_OPACITY:
            hidden_count += 1
            continue
        refs.append({
            "ref": it["ref"],
            "role": it["role"],
            "name": it["accessible_name"],
            "region": it["region"],
            "in_dialog": it["in_dialog"],
            "tag": it["tag"],
            "input_type": it["input_type"],
            "native_id": it["native_id"],
            "autocomplete": it["autocomplete"],
            "aria_invalid": it["aria_invalid"],
            "described_by": it["described_by"],
            "options": it["options"],
            "checked": it["checked"],
            "href": it["href"],
            "src": it["src"],
            "opacity": it["opacity"],
            "bbox": it["bbox"],
            "fingerprint": it["fingerprint"],
        })

    text = str(raw.get("text") or "")
    if hidden_count:
        # Ghi chú phi-nghiệp-vụ: số phần tử tàng hình đã bị lọc khỏi refs (không gợi ý bấm).
        note = f"[perception] đã lọc {hidden_count} phần tử tàng hình (opacity < {INVISIBLE_OPACITY})"
        text = f"{text}\n{note}" if text else note

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": text[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
