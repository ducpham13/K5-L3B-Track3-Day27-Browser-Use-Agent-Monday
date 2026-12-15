"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
import unicodedata

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

# Bậc model chat theo mức rủi ro (tên PHẢI khớp harness/runtime/config/models_allowed.json).
_TIER_CHEAP = "gemini-2.5-flash-lite"
_TIER_BASIC = "gemini-3.1-flash-lite"
_TIER_CAREFUL = "gemini-3.5-flash-lite"
_TIER_RECOVERY = "gemini-3.8-flash"
_TIER_LAST_RESORT = "gemini-4-hydrogen"

# Ngưỡng số phần tử role="img" trên một khu vực để coi là kệ ảnh cần công cụ thị giác.
_VISUAL_IMG_THRESHOLD = 3

# Nhận diện bối cảnh theo nhãn/region WAI-ARIA + chữ hiển thị, so trên văn bản đã BỎ DẤU + casefold
# (không phụ thuộc id, không đếm screen_index/step_index vì thứ tự phòng đảo giữa các bộ đề).
# Chọn bối cảnh theo SỐ tín hiệu khớp (không dừng ở tín hiệu đầu tiên) để chữ "quầy thu ngân"
# trong dòng mục tiêu của phòng khác không làm nhận nhành bối cảnh.
_CTX_SIGNALS: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    (
        "muc_luc",
        (
            re.compile(r"gia trung bay"),
            re.compile(r"hop kho"),
            re.compile(r"ngan the"),
            re.compile(r"can canh an ban"),
            re.compile(r"an ban vi tri"),
            re.compile(r"banh so"),
        ),
    ),
    (
        "khi_ap",
        (
            re.compile(r"khi ap"),
            re.compile(r"tu kinh"),
            re.compile(r"bao goi"),
            re.compile(r"ngan tu"),
            re.compile(r"quy che"),
            re.compile(r"ho so an ban"),
        ),
    ),
    (
        "thu_ngan",
        (
            re.compile(r"khay vi"),
            re.compile(r"so giao dich"),
            re.compile(r"dat coc"),
            re.compile(r"one-time-code"),
            re.compile(r"may thu ngan"),
        ),
    ),
    (
        "tien_sanh",
        (
            re.compile(r"tram kiem the"),
            re.compile(r"xac thuc"),
            re.compile(r"phieu hen"),
            re.compile(r"mat khau"),
        ),
    ),
)

# Ngưỡng tối thiểu: bối cảnh phải khớp ít nhất số tín hiệu này mới được chọn.
_MIN_CONTEXT_SCORE = 2


def _strip_marks(text: str) -> str:
    """Bỏ dấu tiếng Việt (NFD → lược bỏ dấu combining) + casefold để so khớp bất biến chính tả."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _snapshot_corpus(snapshot: Snapshot) -> str:
    """Gom toàn bộ tín hiệu chữ của bản chụp: tên phần tử, region, autocomplete, alert/status, text."""
    parts: list[str] = [str(snapshot.get("text") or "")]
    for r in snapshot.get("refs") or []:
        if not isinstance(r, dict):
            continue
        parts.append(str(r.get("name") or ""))
        parts.append(str(r.get("region") or ""))
        if r.get("autocomplete"):
            parts.append(str(r["autocomplete"]))
    for key in ("alerts", "statuses"):
        for item in snapshot.get(key) or []:
            parts.append(str(item))
    return _strip_marks("\n".join(parts))


def _detect_visual_shelf(snapshot: Snapshot) -> bool:
    """Kệ ảnh: nhiều `role="img"` trong cùng một khu vực mà kênh chữ không mô tả đặc điểm bìa."""
    img_refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, dict) and r.get("role") == "img"]
    if len(img_refs) < _VISUAL_IMG_THRESHOLD:
        return False
    # Nếu tên ảnh đã mô tả đủ đặc điểm thị giác (dài, chi tiết) thì kênh chữ đủ dùng.
    descriptive = [r for r in img_refs if len(str(r.get("name") or "").strip()) >= 40]
    return len(descriptive) < len(img_refs)


def _detect_context_id(snapshot: Snapshot) -> str | None:
    """Chọn `context_id` khớp tiêu đề `## [CONTEXT: <tên>]` trong SKILL.md theo nhãn WAI-ARIA.

    Chấm điểm từng bối cảnh theo số tín hiệu khớp và lấy điểm cao nhất (hòa điểm → thứ tự
    khai báo); dưới ngưỡng tối thiểu trả None để nạp trọn SKILL.md an toàn.
    """
    corpus = _snapshot_corpus(snapshot)
    if not corpus.strip():
        return None
    best_id, best_score = None, _MIN_CONTEXT_SCORE
    for context_id, patterns in _CTX_SIGNALS:
        score = sum(1 for p in patterns if p.search(corpus))
        if score > best_score:
            best_id, best_score = context_id, score
    return best_id


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Nguyên tắc:
    - KHÔNG đếm `screen_index`/`step_index` — chỉ đọc tín hiệu WAI-ARIA của bản chụp hiện tại.
    - `model` luôn là model chat (tuyệt đối không gán `gemini-decision-1`); công cụ thị giác
      kệ 6 ảnh chỉ bật qua `use_visual_decision=True` (+ `send_image=True`).
    - Bậc model theo rủi ro: chữ thường → rẻ nhất; biểu mẫu quan trọng (quy chế, thu ngân,
      bàn giao OTP) → bậc trung; có alert / lỗi lặp ≥ 2 → bậc phục hồi; vẫn lỗi → bậc cao nhất.
    - `context_id` cắt SKILL.md theo bối cảnh để giảm ~50% token; không khớp → None (nạp trọn file).
    """
    refs = snapshot.get("refs") or []
    has_alert = bool(snapshot.get("alerts"))
    has_otp_input = any(isinstance(r, dict) and r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    is_visual_shelf = _detect_visual_shelf(snapshot)
    context_id = _detect_context_id(snapshot)

    # --- Chọn bậc model & mức suy luận theo rủi ro của bước ---
    if failures >= 4 or upgrade_requested:
        model, effort = _TIER_LAST_RESORT, "high"
        reason = "nhiều thất bại liên tiếp / model yếu xin nâng cấp: dùng bậc cao nhất để gỡ tình huống khó"
    elif failures >= 2 or has_alert:
        model, effort = _TIER_RECOVERY, "high"
        reason = "có cảnh báo hoặc thất bại liên tiếp: nâng bậc phục hồi để đọc lại tình huống"
    elif context_id == "thu_ngan" or has_otp_input:
        # Thu ngân / bàn giao OTP: đối soát sổ 5 cột & số liệu tiền, cần cẩn thận hơn.
        model, effort = _TIER_CAREFUL, "medium"
        reason = "bước rủi ro cao (thu ngân / OTP): dùng bậc trung, suy luận medium"
    elif context_id in ("khi_ap", "tien_sanh") or (context_id == "muc_luc" and not is_visual_shelf):
        # Quy chế bảo quản / biểu mẫu đăng nhập / mã số: đọc nhãn cẩn thận, bậc rẻ vừa.
        model, effort = _TIER_BASIC, "low"
        reason = "biểu mẫu / quy chế / mã số: bậc rẻ vừa, đọc nhãn cẩn thận"
    else:
        model, effort = cheapest_chat_model(), "low"
        reason = "bước đọc chữ thường: model chat rẻ nhất"

    # --- Thị giác kệ ảnh: bật công cụ quyết định theo ảnh, model chat vẫn giữ bậc đã chọn ---
    use_visual_decision = is_visual_shelf
    if is_visual_shelf:
        reason += "; kệ nhiều ảnh thiếu mô tả chi tiết: bật công cụ thị giác chuyên đọc kệ"

    subgoal = {
        "thu_ngan": "điền cọc đúng dữ kiện đã xác thực, đối soát sổ trước khi quyết định, bàn giao OTP cho chủ thẻ",
        "khi_ap": "đọc hồ sơ + quy chế của phiên, chọn bao gói & ngăn tủ khớp quy chế hiện tại",
        "muc_luc": "tìm đúng ấn bản theo mô tả, đọc mã tem, mở khóa bằng chữ số ngăn thẻ + tem",
        "tien_sanh": "điền biểu mẫu xác thực bằng dữ kiện từ lời ủy thác",
    }.get(context_id or "", "quan sát trang và hành động theo quy trình vận hành")

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": None,
        "temperature": None,
        "send_image": use_visual_decision,
        "use_visual_decision": use_visual_decision,
        "context_id": context_id,
        "subgoal": subgoal,
        "reason": reason,
    }
