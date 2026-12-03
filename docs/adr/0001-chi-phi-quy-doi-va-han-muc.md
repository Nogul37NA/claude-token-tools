# 0001 — Chi phí là giá API quy đổi; ngân sách thật là % hạn mức

Trạng thái: đang áp dụng (GĐ2, 11–12/11/2026)

## Bối cảnh

- Đối chiếu token: app desktop báo context 380.862 token, đúng bằng `input + cache_read + cache_write` của request tương ứng trong transcript — lệch 0%.
- Đối chiếu $: cùng khoảng từ đầu phiên, Claude Code tự báo $31,59, `ctt` tính $54,27 theo bảng giá API. Giả thuyết gần nhất: Claude Code tính đọc cache $0,10 và ghi cache 1 giờ theo giá 5 phút. Chưa xác nhận được.
- Máy dùng gói thuê bao (Team): thứ bị giới hạn là % hạn mức 5 giờ / tuần, không phải $.

## Quyết định

- `ctt` tính $ theo bảng giá API (`defaults/prices.toml`) và gọi đó là *chi phí quy đổi*. Giá chưa kiểm được ghi `assumed = true`.
- Không chỉnh bảng giá cho khớp số Claude Code tự báo khi chưa biết nó tính thế nào. Phòng điều hành hiện cả hai số, ghi rõ nguồn.
- Ngân sách của gói thuê bao đo bằng % hạn mức: `ctt limits` ghi cặp (% app hiển thị, $ quy đổi cùng cửa sổ) để quy đổi $ ↔ %.

## Hệ quả

- $ trong báo cáo dùng để so sánh giữa phiên, agent, model — không phải số tiền bị trừ.
- Mỗi mốc `$ / 1%` là cận dưới (claude.ai và máy khác cũng tính vào hạn mức); cần ≥ 5 mốc ở các thời điểm khác nhau mới dùng để ước lượng.
- Model có bậc giá theo độ dài prompt phải khai riêng (`long_above`, `long_input`, `long_output`).
