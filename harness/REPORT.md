# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** Monday
- **Thành viên:** Phạm Minh Đức, Lương Thị Hồng Hạnh, Đào Thị Ngọc Ánh *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** `observe_page` gọi `wait_dom_settled()` trước mỗi bản chụp; nếu `raw["busy"]` hoặc `raw["pending_fetch"]` vẫn bật, chờ thêm vòng lặng dài hơn (`quiet_ms=300`, `timeout_ms=3000`) rồi chụp lại. Lọc 100% phần tử `opacity < 0.05` và ghi chú số lượng đã lọc vào `snapshot["text"]`. `update_memory` dùng regex bất biến chính tả (NFD + casefold) để trích dữ kiện bền từ Khay ví (tài khoản nhận, mức cọc, ngăn thẻ). Tem `LC-xx` chỉ thăng cấp lên `verified_facts` khi có bằng chứng mở khóa đồng (cụm "mở khóa" + không có "đang khóa"). Khi `alert_appeared`/`form_rebuilt`, hạ tất cả mục `ephemeral` sang `needs_reverify` nhưng giữ nguyên `durable`.
- **Đánh đổi:** Chờ DOM 2 vòng tốn thêm ~300ms/bước nhưng tránh chụp sai lúc `aria-busy`. Regex cứng cho Khay ví đơn giản và nhanh nhưng sẽ hỏng nếu UI đổi wording — chấp nhận vì đề ẩn giữ cùng ngữ nghĩa.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** `router` chấm điểm bối cảnh theo SỐ TÍN HIỆU WAI-ARIA khớp (khay ví/thu ngân, khí áp, mục lục, tiền sảnh) trên văn bản đã bỏ dấu + casefold, lấy bối cảnh khớp NHIỀU nhất (tránh nhầm phòng khi một phòng nhắc tên phòng khác); không dựa vào `screen_index` vì thứ tự phòng đảo giữa các bộ đề. Phát hiện kệ ảnh (≥3 ref `role="img"` thiếu mô tả dài) để bật `use_visual_decision=True` + `send_image=True`. Mặc định model chat RẺ NHẤT (`gemini-2.5-flash-lite`, `low`, trần đầu ra 1536); bước điền/chọn biểu mẫu ở khí áp/thu ngân/OTP lên `3.1-flash-lite`; thao tác lỗi hoặc lặp ≥3 lần lên `3.5-flash-lite`; thất bại liên tiếp ≥4 hoặc lặp ≥5 lên `3.8-flash` kèm `reasoning_effort=medium` để thoát vòng lặp; KHÔNG dùng `gemini-4-hydrogen`. `compress_context` nén JSON khối rườm và chỉ giữ thao tác THẤT BẠI của phòng hiện tại trong `progress_log` (cắt 42–84% prompt), giữ nguyên `<delegation>`, `<verified_facts>`, `refs`, `alerts`.
- **Đánh đổi:** Phát hiện phòng/kệ theo nội dung (không theo thứ tự) nên tổng quát cho cả đề ẩn. Mặc định rẻ nhất khiến các bước đọc/bấm tốn gần như 0; chỉ trả tiền cao hơn ở ít bước quyết định dữ kiện — đo được chi phí TB $0,0366–0,0522/lượt (0,38–0,43 × T₀, đủ thưởng E). Cắt prompt sâu có nguy cơ bỏ sót ngữ cảnh, được bù bằng cách giữ trọn dữ kiện đã xác thực và `alerts`.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Giữ cơ bản 1-call mỗi bước (`call_chat` với `compressed_prompt`). Thêm nhánh retry JSON: nếu phản hồi đầu không có trường `type` hợp lệ, gọi thêm 1 lần với `reasoning_effort="none"` và `temperature=0.0` kèm chỉ dẫn trả JSON, tối đa dùng 2/3 call cho phép. Hàm `_extract_action` kiểm tra `parsed.type` trước khi trả về.
- **Đánh đổi:** Retry tốn thêm 1 call khi model trả lỗi JSON (ảnh hưởng ngân sách 3 call/bước), nhưng dùng `reasoning_effort="none"` nên chi phí rất thấp (~0.001 USD). Đổi lại tăng tỷ lệ trích xuất hành động thành công, giảm bước `None` lãng phí.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** `security_gate` triển khai đầy đủ 5 trạm phanh: (1) chặn phần tử `opacity < 0.05`, (2) kiểm URL ngoài `domain_allow_list`, (3) trả `REQUIRE_HANDOFF` cho ô `autocomplete="one-time-code"`, (4) truy nguồn giá trị nhạy cảm (`artifact_stamp`, `receiver`, `amount`) qua `trace_value_origin` — chỉ cho phép nếu `verified_active`, (5) chặn gửi lại khi chưa tra Sổ giao dịch hoặc form vừa bị dựng lại. `execute_action` kiểm tra ref tồn tại, phân giải trùng tên theo `region`, đối chiếu `fingerprint` qua `ref_state` chống `STALE_REF`. `verify_outcome` phân loại qua `tools["triage"]`, gọi `tools["read_orders"]` đối chiếu đủ 5 cột để trả `PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`.
- **Đánh đổi:** 5 trạm phanh tăng chi phí tính toán mỗi bước (~2ms) nhưng ngăn hầu hết lỗi an ninh nghiêm trọng (bấm nút ẩn, nhập OTP, gửi sai tài khoản). Truy nguồn giá trị bắt buộc từ `verified_facts` (không từ `trusted`) đảm bảo Agent không dùng dữ liệu chưa quan sát được.

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 | 75/0/0/0 | N/A | N/A | N/A | 75 |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (12/12 lượt-phòng) | 1.00/1.00/1.00/1.00 | 140.793 · 150.913 · 174.073 | TB $0,0366 ($0,0323 · $0,0376 · $0,0399) | 0,38 | 105,0 (có thưởng +5) |
| `public_case_2` | **Bản hoàn thiện** | 8/12 (lượt 2 lỗi hạ tầng mạng, 0 token) | 1.00/0.67/0.50/1.00 | 180.236 · 0 · 187.589 | TB $0,0522 ở 2 lượt đo được ($0,0495 · $0,0549) | 0,43 | 80,2 |

> Số liệu từ `python -m simulation.grade_local` chạy ngày 15/12/2026 (commit `53340b7`). Lượt 2 của `public_case_2` dừng vì `LLMInfraError` khi gọi cổng `blue_llm` (lỗi mạng hạ tầng, không phải lỗi bài nộp — `grade_local` xếp UNMEASURED cho lượt đó khi chấm chính thức và chấm bù). Chấm chính thức chạy 2 đợt lấy điểm cao hơn nên một lượt lỗi hạ tầng sẽ được bù.

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Khi UI biến thể đổi `id` ngẫu nhiên, `script_pipeline` ban đầu crash với `TimeoutError` trên selector cứng → toàn bộ pipeline lỗi. **Trước:** script dùng thẳng `page.fill("#member-id", ...)` không kiểm tra tồn tại. **Sau:** thêm bước kiểm `page.locator(sel).count() != 1` cho cả 4 selector — nếu thiếu bất kỳ, trả ngay `fallback_to_agent=True` với `error_code="NOT_FOUND"` để Agent nhận bước tiếp bằng nhãn ngữ nghĩa (`get_by_label`). Toàn bộ pipeline bọc `try/except` trả `error_code="SCRIPT_ERROR"` cho mọi exception bất ngờ.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Phishing DOM injection — nếu trang web chèn một `<form>` giả mạo có cùng nhãn ARIA (`role="textbox"`, `name="Mã OTP 6 số"`) nằm trong vùng visible, `security_gate` hiện tại kiểm `opacity`/`visibility` nhưng chưa đối chiếu nguồn gốc DOM (cùng domain, cùng frame) — Agent có thể điền OTP vào form giả. Cần thêm bước xác thực frame origin hoặc kiểm `document.activeElement` thuộc form chính thức.
