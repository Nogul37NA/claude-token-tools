# 0002 — Quyền theo vai chỉ siết thêm, không chạm phiên chính

Trạng thái: đang áp dụng (0.8.0; bổ sung 0.20.0, 0.23.0, 0.34.0)

## Bối cảnh

Agent con chạy với cùng quyền của phiên chính. Một agent chỉ cần đọc (planner, research, reviewer) vẫn ghi được file và chạy được lệnh. Claude Code đã có lớp quyền riêng (chế độ quyền, danh sách cho phép) mà plugin không nên thay.

## Quyết định

- Xét mỗi lần agent con gọi tool ở `tool.check`, trước khi tool chạy, theo vai của agent (tên agent → vai qua `[agent_role]`).
- Chỉ siết thêm: cái Claude Code đã chặn vẫn chặn; quy tắc của vai không bao giờ cho phép thứ Claude Code không cho.
- Phiên chính và agent không có vai (`general-purpose`, `Explore`, agent của Workflow) không bị giới hạn.
- Ngoài quyền thì *chặn* (model đọc lý do) hoặc *hỏi người dùng*, tuỳ vai. Lệnh nguy hiểm (`[always_ask]`) luôn hỏi với mọi agent có vai, kể cả khi vai bị tạm tắt.
- Lớp thứ hai (0.34.0): vai không chạy lệnh khai `tools:` trong frontmatter, để khi mod không nạp vai đó vẫn hẹp.

## Hệ quả

- Ở chế độ quyền mặc định, các chỗ "hỏi" của vai không thêm hộp hỏi nào — Claude Code đằng nào cũng hỏi. Muốn bấm ít hơn thì đổi chế độ quyền của phiên, không phải nới quy tắc của vai.
- Ở chế độ Auto, câu hỏi của hook không hiện và lệnh vẫn chạy (đo 18/11/2026, nguyên nhân chưa xác nhận). Vì vậy có `[auto_mode] ask = "deny"`: chỗ lẽ ra hỏi thành chặn; đổi lại agent có vai không commit, push hay ghi migration được trong phiên Auto.
- Việc phiên chính tự làm không được lớp này bảo vệ.
