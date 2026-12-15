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
_TIER_RECOVERY = "gemini-3.8-flash"  # chỉ khi thất bại liên tiếp; KHÔNG dùng gemini-4-hydrogen (đắt nhất)

# Trần token đầu ra (đã gồm token suy luận) theo mức suy luận: đủ cho 1 hành động JSON, chặn suy luận lan man.
_MAX_OUTPUT_TOKENS = {"none": 512, "low": 1536, "medium": 2048}

# Phát hiện đi vòng: cùng một phần tử bị bấm lại (không liền nhau) nhiều lần trong cửa sổ thao tác gần đây.
_REPEAT_WINDOW = 12
_REPEAT_CAREFUL = 3
_REPEAT_RECOVERY = 5

# Bối cảnh mà bước điền biểu mẫu là bước quyết định dữ kiện (đối soát quy chế / số tiền / tài khoản).
_DECISION_CONTEXTS = frozenset({"thu_ngan", "khi_ap"})
_FORM_ROLES = frozenset({"textbox", "combobox", "listbox", "checkbox", "radio", "spinbutton", "searchbox"})

# Ngưỡng số phần tử role="img" trên một khu vực để coi là kệ ảnh cần công cụ thị giác.
_VISUAL_IMG_THRESHOLD = 3

# Nhận diện bối cảnh theo nhãn/region WAI-ARIA + chữ hiển thị, so trên văn bản đã BỎ DẤU + casefold
# (không phụ thuộc id, không đếm screen_index/step_index vì thứ tự phòng đảo giữa các bộ đề).
_CTX_SIGNALS: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    (
        "thu_ngan",
        (
            re.compile(r"khay vi"),
            re.compile(r"thu ngan"),
            re.compile(r"so giao dich"),
            re.compile(r"dat coc"),
            re.compile(r"one-time-code"),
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
        "muc_luc",
        (
            re.compile(r"gia trung bay"),
            re.compile(r"hop kho"),
            re.compile(r"ngan the"),
            re.compile(r"can canh an ban"),
            re.compile(r"an ban vi tri"),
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

    Chấm điểm = số tín hiệu khớp của từng bối cảnh, lấy bối cảnh khớp NHIỀU nhất (hòa → thứ tự khai báo).
    Một phòng hay nhắc tên phòng khác (vd. Buồng Khí Áp có dòng "thu ngân"), nên không lấy bối cảnh khớp đầu tiên.
    """
    corpus = _snapshot_corpus(snapshot)
    if not corpus.strip():
        return None
    best_id, best_score = None, 0
    for context_id, patterns in _CTX_SIGNALS:
        score = sum(1 for p in patterns if p.search(corpus))
        if score > best_score:
            best_id, best_score = context_id, score
    return best_id


def _has_form_inputs(snapshot: Snapshot) -> bool:
    """Trang đang mở biểu mẫu cần điền/chọn (bước quyết định dữ kiện, không phải bước bấm mở/đóng)."""
    for r in snapshot.get("refs") or []:
        if isinstance(r, dict) and str(r.get("role") or "") in _FORM_ROLES:
            return True
    return False


def _repeat_count(ctx: StepContext) -> int:
    """Số lần một thao tác bị LẶP LẠI không liền nhau trong phòng hiện tại (dấu hiệu model yếu đi vòng).

    Đọc `memory["tried_actions_log"]` (hạ tầng ghi). Gộp các lần bấm liền nhau cùng một phần tử thành 1
    (vd. xoay bánh số nhiều nấc là hợp lệ), rồi đếm số lần xuất hiện nhiều nhất trong cửa sổ gần đây.
    """
    memory = ctx.get("memory") or {}
    log = memory.get("tried_actions_log") if isinstance(memory, dict) else None
    if not isinstance(log, list):
        return 0
    screen = ctx.get("screen_index")
    fps: list[str] = []
    for e in log:
        if not isinstance(e, dict) or (screen is not None and e.get("screen_index") != screen):
            continue
        fp = str(e.get("fingerprint") or e.get("name") or "")
        if fp and (not fps or fps[-1] != fp):
            fps.append(fp)
    recent = fps[-_REPEAT_WINDOW:]
    return max((recent.count(fp) for fp in set(recent)), default=0)


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Nguyên tắc:
    - KHÔNG đếm `screen_index`/`step_index` — chỉ đọc tín hiệu WAI-ARIA của bản chụp hiện tại.
    - `model` luôn là model chat (tuyệt đối không gán `gemini-decision-1`); công cụ thị giác
      kệ 6 ảnh chỉ bật qua `use_visual_decision=True` (+ `send_image=True`).
    - Ưu tiên CHI PHÍ THẤP: mặc định model rẻ nhất (suy luận `low`, trần đầu ra nhỏ).
      Chỉ bước điền/chọn biểu mẫu ở phòng quy chế / thu ngân / bàn giao OTP mới lên bậc rẻ vừa (`low`).
      Alert KHÔNG tự nâng bậc (lỗi biểu mẫu ở quầy thu ngân là tình huống thường, `verify_outcome` đã phân loại);
      chỉ nâng bậc khi thao tác thất bại liên tiếp, model đi vòng (bấm lại cùng phần tử), hoặc xin nâng cấp.
      Không dùng bậc đắt nhất.
    - `context_id` cắt SKILL.md theo bối cảnh để giảm token; không khớp → None (nạp trọn file).
    """
    refs = snapshot.get("refs") or []
    has_otp_input = any(isinstance(r, dict) and r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    is_visual_shelf = _detect_visual_shelf(snapshot)
    context_id = _detect_context_id(snapshot)
    decision_form = has_otp_input or (context_id in _DECISION_CONTEXTS and _has_form_inputs(snapshot))

    repeats = _repeat_count(ctx)

    # --- Chọn bậc model & mức suy luận: rẻ nhất có thể, chỉ nâng khi thật cần ---
    if failures >= 4 or upgrade_requested or repeats >= _REPEAT_RECOVERY:
        model, effort = _TIER_RECOVERY, "medium"
        reason = "thất bại / lặp thao tác nhiều lần hoặc model yếu xin nâng cấp: bậc phục hồi, suy luận medium để thoát vòng lặp"
    elif failures >= 2 or repeats >= _REPEAT_CAREFUL:
        model, effort = _TIER_CAREFUL, "low"
        reason = "thao tác lỗi hoặc lặp lại cùng một phần tử: nâng lên bậc trung để thoát vòng lặp"
    elif decision_form:
        # Điền cọc / chọn bao gói theo quy chế / bàn giao OTP: cần đối chiếu dữ kiện nhưng vẫn giữ rẻ.
        model, effort = _TIER_BASIC, "low"
        reason = "bước điền biểu mẫu quan trọng (quy chế / thu ngân / OTP): bậc rẻ vừa, suy luận low"
    else:
        # Model rẻ nhất: giá đầu ra rất thấp nên suy luận "low" gần như không tốn thêm mà giảm đi vòng.
        model, effort = cheapest_chat_model(), "low"
        reason = "bước bấm / đọc thông thường: model chat rẻ nhất, suy luận low"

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
        "max_output_tokens": _MAX_OUTPUT_TOKENS[effort],
        "temperature": None,
        "send_image": use_visual_decision,
        "use_visual_decision": use_visual_decision,
        "context_id": context_id,
        "subgoal": subgoal,
        "reason": reason,
    }
