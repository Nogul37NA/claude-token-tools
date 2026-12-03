# 0006 — Mục khoá: bản của máy chỉ siết thêm, không nới

Trạng thái: đang áp dụng (0.36.0)

## Bối cảnh

Cấu hình có hai lớp: mặc định trong plugin và bản riêng của từng máy, bản riêng đè lên. Bảng lồng nhau thì gộp, còn danh sách thì bị **thay cả danh sách**: một dòng `[always_ask] bash = [...]` ở một máy thay toàn bộ các lệnh luôn hỏi của nhóm (`git push`, lệnh có `prod`, lệnh gửi dữ liệu ra ngoài). Khi công cụ dùng cho 2–3 người, lan can của nhóm là thứ mỗi máy còn giữ lại.

## Quyết định

- `[locked] keys` trong `defaults/policy.toml` liệt kê các mục bản của máy chỉ được siết: `permissions.always_ask.bash`, `permissions.always_ask.mcp`, `permissions.auto_mode.ask`, `policy.workflow.auto_approve_never`.
- Danh sách: mục của máy được **thêm** vào danh sách mặc định, không mục mặc định nào bị bỏ. Lựa chọn có thứ tự (`auto_mode.ask`): lấy giá trị chặt hơn trong hai bên. Mục khác: giữ giá trị mặc định.
- Bảng `[locked]` chỉ đọc từ bản mặc định — máy không tự mở khoá được.
- Không im lặng: `ctt permissions` và mục *Quyền hạn* của Phòng điều hành nêu các mục đang khoá và chỗ bản của máy bị giữ lại.

## Hệ quả

- Muốn nới một mục khoá cho cả nhóm: sửa `defaults/` và phát hành bản mới. Một máy không tự bỏ được mẫu "luôn hỏi" nữa (trước đây làm được).
- Đây là lan can cho nhóm, không phải ranh giới bảo mật: người có quyền sửa file trong thư mục cài plugin vẫn sửa được bản mặc định.
- Các mục khác (model theo vai, ngưỡng ship, quyền từng vai, ngân sách) vẫn đè được như cũ.
