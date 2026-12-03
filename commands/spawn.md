---
description: Mở thẳng một phiên con dưới phiên này cho một việc (vd một ticket) — không chạy cả quy trình ship
argument-hint: "<tiêu đề / mã ticket> <việc cần làm> [--cwd <thư mục>] [--read-only]"
disable-model-invocation: true
---

Yêu cầu: `$ARGUMENTS`. Gõ lệnh này là người dùng **đã yêu cầu rõ** mở một phiên con cho việc đó — không hỏi lại "có mở không", không ước lượng, không lập bảng chia việc. Phiên này không tự làm việc đó.

## 1. Đọc yêu cầu

- **Tiêu đề**: từ đầu tiên nếu nó là mã ticket (vd `ABC-123`) cộng 3–6 từ tóm tắt việc; không có mã thì tự đặt 3–8 từ.
- **Việc**: phần còn lại. Chỉ có mã ticket hoặc trống, mà context phiên này cũng không nói việc đó là gì: hỏi **một** câu ngắn "Phiên con làm gì?" rồi dừng chờ. Context đã có (ticket vừa bàn, file vừa đọc) thì tự viết, không hỏi.
- `--cwd <thư mục>`: nơi phiên con làm việc; không ghi thì là thư mục của phiên này. Viết đúng như hệ điều hành viết (Windows: `C:\Users\…`, gạch ngược).
- `--read-only`: phiên con chỉ đọc / tra cứu → `use_worktree` false. Không ghi thì coi là có ghi code → `use_worktree` true.

## 2. Viết lời giao việc

Phiên con bắt đầu trắng (`context` "fresh"), chỉ biết những gì ghi ở đây. Viết bằng lời của mình, ≤ 25 dòng:

- Mục tiêu (1–2 câu) và mã ticket nếu có.
- File / vùng code liên quan, tài liệu cần đọc (đường dẫn, link) — lấy từ context phiên này, không mở thêm file chỉ để viết lời giao.
- Xong khi nào: 2–5 dòng kiểm được.
- Ràng buộc: không commit, không push khi người dùng chưa cho; quy tắc người dùng đã đặt trong phiên này.
- "Báo cáo ≤ 10 dòng: đã làm gì, file nào, test nào, việc còn mở."

Không đưa mật khẩu, token, khoá API vào lời giao việc. Không tự thêm dấu gì để nối phiên: plugin tự đặt phiên con dưới phiên này.

## 3. Mở

- **Trong app desktop Claude Code** (có tool `mcp__ccd_session__start_session`; nếu nó chỉ có tên trong danh sách deferred thì nạp bằng `ToolSearch` query `select:mcp__ccd_session__start_session,mcp__ccd_window__open_session_in`): gọi `start_session` với `initiation` "user_asked", `context` "fresh", `title`, `prompt` là lời giao việc, `use_worktree` như mục 1, `cwd` nếu người dùng ghi `--cwd`; **không** đặt `permission_mode` (giữ cùng chế độ với phiên này).
- Khởi động được (kết quả có `session_id`): gọi `mcp__ccd_window__open_session_in` với `session_id` đó và `target` "split". Tool báo không làm được thì không thử lại.
- Bị từ chối: không thử lại quá 1 lần, nói đúng lý do trong một dòng —
  - plugin chặn vì trần `[sessions] max_children` / `max_depth`: nêu nguyên câu từ chối; gợi ý chờ một phiên con xong hoặc lưu trữ phiên con đã xong.
  - "Blocked by auto mode": nói người dùng nhắn lại bằng lời có "mở phiên con".
  - thư mục chưa tin cậy: nói người dùng bấm *Trust repository*, rồi gọi lại đúng lệnh đó một lần.
- **Ngoài app** (không có `start_session`): in một lệnh để người dùng tự chạy trong terminal mới, trong một khối ```bash riêng: `claude "<lời giao việc>"`.

## 4. Báo

Một hai dòng: tên phiên con (kèm link nếu có `session_id`), thư mục / worktree, và "nằm dưới phiên này trên thanh bên". Không tóm tắt lại lời giao việc. Khi phiên con báo xong: kiểm kết quả (file, nhánh) trước khi nói với người dùng là xong; nhánh của phiên con chỉ gộp khi người dùng đồng ý.
