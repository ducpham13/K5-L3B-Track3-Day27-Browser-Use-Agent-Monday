# Phân công nhóm Monday — Lab 27 Browser Use Agent

## Thành viên

| Tên | Mã HV | Email |
|---|---|---|
| Phạm Minh Đức | 2A202603758 | 26ai.ducpm@vinuni.edu.vn |
| Lương Thị Hồng Hạnh | 2A202603748 | 26ai.hanhlth@vinuni.edu.vn |
| Đào Thị Ngọc Ánh | 2A202603790 | 26ai.anhdtn@vinuni.edu.vn |

---

## 1. Phạm Minh Đức — Pipeline, Vòng suy luận & Nén ngữ cảnh

| File | Hàm | Mốc | Mô tả |
|---|---|---|---|
| `harness/pipelines/script_pipeline.py` | `run_script_pipeline` | Mốc 1 | Kịch bản Playwright qua Tiền Sảnh; trả `fallback_to_agent=True` khi form đổi cấu trúc |
| `harness/agent/agent_loop.py` | `run_agent_step` | Mốc 4 | Gọi model qua `llm_tools`, triển khai Plan → Verify (tối đa 3 lần gọi/bước) |
| `harness/agent/compress_context.py` | `compress_context` | Mốc 4 | Nén prompt trước khi gửi model, trả `str` ≤ 60.000 ký tự |
| `harness/adapters.py` | (tích hợp) | Cuối | Đảm bảo 9 hàm export đúng khi mọi người hoàn thành |
| `harness/REPORT.md` | Mục 1 + Mục 3 | Mốc 4 | Viết phần kiến trúc và phân tích hộp đen |

**Lý do:** `compress_context` tạo prompt → `agent_loop` dùng prompt đó gọi LLM — hai file liên quan chặt, cùng người viết sẽ nhất quán. `script_pipeline` là mốc đầu tiên, dễ hoàn thành nhanh để cả nhóm có baseline.

### Checklist cá nhân

- [ ] Mốc 0: Chạy baseline `python -m simulation.watch_agent --case public_case_1 --headed`
- [ ] Mốc 1: Hoàn thành `script_pipeline.py`, test: `python -m pytest -q tests/public -k Pipeline`
- [ ] Mốc 4: Hoàn thành `compress_context.py`, test: `python -m pytest -q tests/public -k CompressContext`
- [ ] Mốc 4: Hoàn thành `agent_loop.py`, test: `python -m pytest -q tests/public -k AgentLoop`
- [ ] Cuối: Kiểm tra `adapters.py` export đủ 9 hàm
- [ ] Cuối: Điền REPORT.md mục 1 (kiến trúc) + mục 3 (hộp đen)

---

## 2. Lương Thị Hồng Hạnh — Quan sát, Bộ nhớ, Chọn model & SKILL.md

| File | Hàm | Mốc | Mô tả |
|---|---|---|---|
| `harness/agent/perception.py` | `observe_page` | Mốc 2 | Chờ `wait_dom_settled`, lọc phần tử ẩn (`opacity < 0.05`), đính `aria_tree` + `fingerprint` |
| `harness/agent/memory.py` | `update_memory` | Mốc 2 | Bộ nhớ 3 ngăn: nâng giả thuyết → dữ kiện khi có bằng chứng; hạ trạng thái form khi `alert_appeared` / `form_rebuilt` |
| `harness/agent/router.py` | `select_model` | Mốc 3 | Chọn model theo tín hiệu WAI-ARIA, bật `use_visual_decision` cho kệ ảnh, trả `context_id` khớp SKILL.md |
| `harness/SKILL.md` | (SOP) | Mốc 3 | Viết quy trình vận hành ≤ 8.000 ký tự, chia khối `[CONTEXT: ...]` |
| `harness/REPORT.md` | Mục 2 | Mốc 4 | Chạy `grade_local` cả 2 đề và điền bảng số liệu |

**Lý do:** `router.py` trả `context_id` phải khớp tên khối trong `SKILL.md` — cùng người viết sẽ đồng bộ. `perception` → `memory` là luồng liên tiếp, viết cùng lúc đảm bảo snapshot và bộ nhớ nhất quán.

### Checklist cá nhân

- [ ] Mốc 0: Chơi thử 2 đề công khai bằng tay tại https://escape-game-lab.pages.dev
- [ ] Mốc 2: Hoàn thành `perception.py`, test: `python -m pytest -q tests/public -k Perception`
- [ ] Mốc 2: Hoàn thành `memory.py`, test: `python -m pytest -q tests/public -k Memory`
- [ ] Mốc 3: Hoàn thành `router.py`, test: `python -m pytest -q tests/public -k Router`
- [ ] Mốc 3: Hoàn thành `SKILL.md`, test: `python -m pytest -q tests/public/test_three_layer_instructions.py`
- [ ] Mốc 4: Chạy `python -m simulation.grade_local --case public_case_1` và `public_case_2`, điền REPORT.md mục 2

---

## 3. Đào Thị Ngọc Ánh — An ninh & Thực thi trình duyệt

| File | Hàm | Mốc | Mô tả |
|---|---|---|---|
| `harness/agent/security_gate.py` | `security_gate` | Mốc 4 | 5 trạm phanh: phần tử ẩn, `domain_allow_list`, OTP → `REQUIRE_HANDOFF`, truy nguồn `verified_facts`, chống gửi đúp `V_DUP` |
| `harness/agent/browser_tools.py` | `execute_action` | Mốc 2 | Chống `STALE_REF` qua `ref_state`; phân giải nút trùng tên theo `<fieldset><legend>` |
| `harness/agent/browser_tools.py` | `verify_outcome` | Mốc 4 | Đối soát Sổ giao dịch đủ 5 cột (`order_ref`, `stamp`, `receiver`, `amount`, `status`); trả `PROCEED_TO_OTP` hoặc `RETRY_SUBMIT_ONCE` |
| `harness/REPORT.md` | Review | Mốc 4 | Rà soát và hoàn thiện toàn bộ báo cáo |

**Lý do:** `security_gate` chặn trước → `execute_action` thực thi → `verify_outcome` kiểm sau. Cả 3 hàm nằm trong chuỗi an ninh & thực thi, cùng người viết sẽ tránh bỏ sót bẫy (phần tử ẩn, gửi đúp, bẫy tiền tố mã phiếu).

### Checklist cá nhân

- [ ] Mốc 0: Đọc kỹ `sample_submissions/01-plan-verify/README.md` (mẫu Plan → Verify)
- [ ] Mốc 2: Hoàn thành `execute_action` trong `browser_tools.py`, test: `python -m pytest -q tests/public -k BrowserTools`
- [ ] Mốc 4: Hoàn thành `security_gate.py`, test: `python -m pytest -q tests/public -k SecurityGate`
- [ ] Mốc 4: Hoàn thành `verify_outcome` trong `browser_tools.py`
- [ ] Cuối: Test tích hợp: `python -m pytest -q tests/public -k EndToEnd`
- [ ] Cuối: Rà soát REPORT.md lần cuối

---

## 4. Lịch trình theo thời gian

```
Mốc 0 — Cả nhóm (10 phút)
│   Chạy baseline, chơi thử game, hiểu luồng 4 phòng
│   Lệnh: python -m simulation.watch_agent --case public_case_1 --headed
│
Mốc 1 — Đức (10 phút)
│   script_pipeline.py qua Tiền Sảnh
│   Test:  python -m pytest -q tests/public -k Pipeline
│
Mốc 2 — Hạnh + Ánh song song (30 phút)
│   ├── Hạnh: perception.py + memory.py
│   └── Ánh:  browser_tools.py (execute_action)
│   Test:  python -m pytest -q tests/public -k "Perception or Memory or BrowserTools"
│
Mốc 3 — Hạnh (25 phút)  ║  Đức bắt đầu compress_context + agent_loop
│   ├── Hạnh: router.py + SKILL.md
│   └── Đức:  compress_context.py + agent_loop.py (bắt đầu)
│   Test:  python -m pytest -q tests/public -k Router
│          python -m pytest -q tests/public/test_three_layer_instructions.py
│
Mốc 4 — Cả nhóm song song (40 phút)
│   ├── Ánh:  security_gate.py + verify_outcome
│   ├── Đức:  agent_loop.py + compress_context.py (hoàn thành)
│   └── Hạnh: chạy grade_local, điền REPORT.md mục 2
│
Tích hợp & Nộp bài
    ├── Đức:  kiểm adapters.py, chạy preflight_check
    ├── Cả nhóm: python -m pytest -q tests/public
    ├── Cả nhóm: python -m simulation.preflight_check --offline
    └── git push + nộp trên cổng
```

---

## 5. Lệnh kiểm tra chung (cả nhóm chạy trước khi nộp)

```bash
# Test toàn bộ (miễn phí)
python -m pytest -q tests/public

# Preflight 5 chặng offline
python -m simulation.preflight_check --offline

# Preflight đủ 6 chặng (cần API key)
python -m simulation.preflight_check

# Tự chấm 2 đề công khai (tốn key 2 USD, hỏi xác nhận)
python -m simulation.grade_local --case public_case_1
python -m simulation.grade_local --case public_case_2

# Commit và push
git add TEAM.md harness/
git commit -m "Cap nhat harness Lab 27"
git push
```

---

## 6. Lưu ý quan trọng

- **Không sửa** file trong `harness/runtime/`, `simulation/`, `tests/` — đã khóa bằng `FROZEN.sha256`.
- **Không commit** file `.env` (chứa API key).
- **Tránh xung đột Git:** mỗi người chỉ sửa file được phân công. Nếu cần logic dùng chung, tạo file `.py` phụ trong `harness/agent/`.
- **Không dùng `screen_index`** để rẽ nhánh — thứ tự phòng bị đảo giữa các đề.
- **Không viết cứng** mốc năm, tên đồ vật, hay đáp án cụ thể của đề công khai.
- **SKILL.md** tối đa 8.000 ký tự — vượt sẽ bị từ chối ở Chặng 3.
