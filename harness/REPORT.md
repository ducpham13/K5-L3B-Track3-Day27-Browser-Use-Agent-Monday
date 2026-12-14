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

- **Quyết định:** TODO
- **Đánh đổi:** TODO

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** `compress_context` dùng 7 regex biên dịch sẵn để loại bỏ trường A11y nhiễu: `bbox`, các trường chuỗi rỗng (`described_by`, `href`, `src`, `native_id`, `input_type`), `checked: null`, khoảng trắng thừa. Giới hạn cứng 60.000 ký tự. Giữ nguyên `<delegation>`, `<verified_facts>`, `refs` và `alerts` — không xóa thông tin quyết định.
- **Đánh đổi:** Giảm ~30–40% token đầu vào giúp tiết kiệm chi phí (hướng tới thưởng E +5), nhưng cắt tỉa quá mạnh có thể mất tín hiệu ngữ cảnh. Chọn chiến lược bảo thủ: chỉ xóa trường trống/null, giữ trọn nội dung có giá trị.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Giữ cơ bản 1-call mỗi bước (`call_chat` với `compressed_prompt`). Thêm nhánh retry JSON: nếu phản hồi đầu không có trường `type` hợp lệ, gọi thêm 1 lần với `reasoning_effort="none"` và `temperature=0.0` kèm chỉ dẫn trả JSON, tối đa dùng 2/3 call cho phép. Hàm `_extract_action` kiểm tra `parsed.type` trước khi trả về.
- **Đánh đổi:** Retry tốn thêm 1 call khi model trả lỗi JSON (ảnh hưởng ngân sách 3 call/bước), nhưng dùng `reasoning_effort="none"` nên chi phí rất thấp (~0.001 USD). Đổi lại tăng tỷ lệ trích xuất hành động thành công, giảm bước `None` lãng phí.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_1` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_2` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Khi UI biến thể đổi `id` ngẫu nhiên, `script_pipeline` ban đầu crash với `TimeoutError` trên selector cứng → toàn bộ pipeline lỗi. **Trước:** script dùng thẳng `page.fill("#member-id", ...)` không kiểm tra tồn tại. **Sau:** thêm bước kiểm `page.locator(sel).count() != 1` cho cả 4 selector — nếu thiếu bất kỳ, trả ngay `fallback_to_agent=True` với `error_code="NOT_FOUND"` để Agent nhận bước tiếp bằng nhãn ngữ nghĩa (`get_by_label`). Toàn bộ pipeline bọc `try/except` trả `error_code="SCRIPT_ERROR"` cho mọi exception bất ngờ.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Phishing DOM injection — nếu trang web chèn một `<form>` giả mạo có cùng nhãn ARIA (`role="textbox"`, `name="Mã OTP 6 số"`) nằm trong vùng visible, `security_gate` hiện tại kiểm `opacity`/`visibility` nhưng chưa đối chiếu nguồn gốc DOM (cùng domain, cùng frame) — Agent có thể điền OTP vào form giả. Cần thêm bước xác thực frame origin hoặc kiểm `document.activeElement` thuộc form chính thức.
