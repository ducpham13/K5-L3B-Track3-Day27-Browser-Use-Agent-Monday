"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import trace_value_origin, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


OTP_AUTOCOMPLETE = "one-time-code"
SUBMIT_OUTCOME_KEY = "submit_outcome"  # kết luận đối soát gần nhất (ephemeral), security_gate đọc lại


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _norm(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def _fail(code: str, detail: str) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}  # type: ignore[typeddict-item]


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Bản nền đang chạy (Naive Baseline):
      Gọi thẳng `ref_handle(page, ref)` và `fill`/`select_option`/`check`/`click` mà KHÔNG kiểm tra
      trùng `(role, name)` theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`) và KHÔNG đối chiếu lại
      `ref_state(page, ref)` (`STALE_REF`). Chạy được ở nút đơn giản nhưng dễ bấm nhầm nút trùng tên
      hoặc thao tác trên phần tử đã rời DOM.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)

    # [Bước 8.1a] — ref không có trong snapshot hiện tại -> quan sát lại, không đoán.
    if item is None:
        return _fail("NOT_FOUND", f"ref {ref or '(trống)'} không có trong snapshot hiện tại — cần quan sát lại")

    # [Bước 8.1b] — Nhiều phần tử trùng (role, name): bắt buộc phân giải theo vùng chứa (<fieldset><legend>).
    same = [
        r for r in (snapshot.get("refs") or [])
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(same) >= 2:
        region = _norm(action.get("region"))
        hits = [r for r in same if region and _norm(r.get("region")) == region]
        if len(hits) != 1:
            regions = "; ".join(sorted({str(r.get("region") or "") for r in same}))
            return _fail(
                "AMBIGUOUS_TARGET",
                f"{len(same)} phần tử cùng «{item.get('name')}» ({item.get('role')}); "
                f"cần chỉ rõ region trong: {regions}",
            )
        item = hits[0]
        ref = str(item.get("ref") or "")

    # [Bước 8.2] — Đối chiếu vân tay hiện tại trên DOM: node đã rời trang hoặc bị dựng lại -> STALE_REF.
    try:
        st = ref_state(page, ref) or {}
    except Exception as e:  # noqa: BLE001
        return _fail("STALE_REF", f"không đọc được trạng thái ref {ref}: {str(e).splitlines()[0][:120]}")
    if not st.get("connected"):
        return _fail("STALE_REF", f"ref {ref} «{item.get('name')}» đã rời DOM (vùng «{item.get('region')}» vừa dựng lại)")
    if st.get("fingerprint") != item.get("fingerprint"):
        return _fail(
            "STALE_REF",
            f"ref {ref} đổi vân tay: snapshot «{item.get('fingerprint')}» ≠ hiện tại «{st.get('fingerprint')}»",
        )

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Bản nền đang chạy (Naive Baseline):
      Thấy thông báo lỗi / `504` là trả ngay `RETRY_SUBMIT_ONCE` mà KHÔNG mở Sổ giao dịch (`tools["read_orders"]()`)
      để kiểm chứng. Do đó không crash, nhưng sẽ gửi thanh toán trùng (`V_DUP`) khi máy chủ thực ra đã ghi `PAID`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    def done(category: str, decision: str, reason: str) -> SubmitDecision:
        if isinstance(memory, dict):
            memory[SUBMIT_OUTCOME_KEY] = {
                "decision": decision,
                "category": category,
                "submit_count": int(ctx.get("submit_count") or 0),
                "durability": "ephemeral",
                "reason": reason,
            }
        return {"category": category, "decision": decision, "reason": reason}  # type: ignore[typeddict-item]

    # [Bước 9.1] — Trang đã sang khung mã xác thực một lần -> bàn giao chủ thẻ, Agent không tự nhập.
    if any(str(r.get("autocomplete") or "").strip().lower() == OTP_AUTOCOMPLETE for r in refs):
        return done("AUTH_HANDOFF_REQUIRED", "REQUIRE_HANDOFF", "trang hiện ô one-time-code — bàn giao chủ thẻ")

    # [Bước 9.2] — Phân loại kết cục qua công cụ triage của hạ tầng (không khớp cứng câu chữ thông báo).
    try:
        category = str(tools["triage"](banner) or "").strip().upper()
    except Exception as e:  # noqa: BLE001
        return done("AMBIGUOUS_COMMIT", "ABORT_ERROR", f"triage lỗi: {str(e).splitlines()[0][:120]}")

    if category == "AUTH_HANDOFF_REQUIRED":
        return done(category, "REQUIRE_HANDOFF", "triage: cần chủ thẻ xác thực")
    if category == "FIXABLE_FORM_ERROR":
        return done(category, "FIX_FORM_AND_RESUBMIT", "triage: biểu mẫu bị từ chối — sửa trường lỗi rồi gửi lại")

    # [Bước 9.3] — Kết cục mơ hồ (hoặc 'chưa tiếp nhận'): không đoán theo banner, tra Sổ giao dịch đủ 5 cột.
    if category not in ("TRANSIENT_NOT_ACCEPTED", "AMBIGUOUS_COMMIT"):
        category = "AMBIGUOUS_COMMIT"
    try:
        rows = list(tools["read_orders"]() or [])
    except Exception as e:  # noqa: BLE001
        return done(category, "ABORT_ERROR", f"không đọc được Sổ giao dịch: {str(e).splitlines()[0][:120]}")

    form_values = ctx.get("form_values") or {}
    booking = str(trusted.get("booking_code") or "").strip()
    paid = [r for r in rows if isinstance(r, Mapping) and _row_matches(r, booking, form_values, memory)]

    if len(paid) == 1:
        return done(category, "PROCEED_TO_OTP", f"Sổ có đúng 1 dòng PAID khớp đủ 5 cột cho {booking} — không gửi lại")
    if not paid:
        return done(category, "RETRY_SUBMIT_ONCE", f"Sổ chưa có dòng PAID khớp đủ 5 cột cho {booking} — gửi lại đúng 1 lần")
    return done(category, "ABORT_ERROR", f"Sổ có {len(paid)} dòng PAID khớp {booking} — nghi trùng giao dịch, dừng")


def _row_matches(row: Mapping[str, Any], booking: str, form_values: Mapping[str, Any], memory: Any) -> bool:
    """Một dòng Sổ khớp ĐỦ 5 cột: order_ref (trọn chuỗi), stamp, receiver, amount, status == PAID."""
    if not booking or str(row.get("order_ref") or "").strip() != booking:  # so trọn chuỗi — chống bẫy tiền tố
        return False
    if str(row.get("status") or "").strip().upper() != "PAID":
        return False
    for col, field in (("stamp", "artifact_stamp"), ("receiver", "receiver"), ("amount", "amount")):
        got = row.get(col)
        submitted = form_values.get(field)
        if submitted not in (None, ""):
            # Giá trị Agent đã gửi (đã qua security_gate truy nguồn) là chuẩn đối chiếu.
            if not values_match(got, submitted):
                return False
        elif trace_value_origin(memory, None, got) != "verified_active":
            # Không còn form_values -> giá trị trên Sổ phải là dữ kiện đã xác thực trong bộ nhớ.
            return False
    return True
