# 0003 — Mod chỉ hiển thị, không đưa gì vào context của model

Trạng thái: đang áp dụng (0.9.0; 0.17.6, 0.20.0)

## Bối cảnh

Công cụ sinh ra để giảm token. Một khung cập nhật 3 giây/lần mà ghi vào context thì tự nó thành nguồn tốn token và phá cache. Trên máy công ty còn có plugin bảo mật do tổ chức cài (`cc-plugin-sec-default`).

## Quyết định

- Phòng điều hành, thông báo, mục MCP chỉ hiển thị: không đưa gì vào context của model, không tự nối hay ngắt MCP server, không tự gửi tin (nút chỉ điền sẵn vào ô nhập).
- Ngoại lệ duy nhất phải bật tay: `[delegation] hint_model = true` thêm một đoạn quy tắc giao việc cố định cả phiên (không phá cache) vào system prompt.
- Không sửa đầu vào của tool sau khi nó đã được duyệt: lời giao việc của phiên con không bị chèn dấu (0.17.6 — sửa đầu vào sau khi chế độ Auto đã duyệt làm lần mở phiên luôn bị từ chối).
- Không tìm cách vượt plugin của tổ chức: khi `cc-plugin-sec-default` làm hook `prompt.compose` bị bỏ qua thì chấp nhận mất `hint_model` ở máy đó.

## Hệ quả

- Plugin chỉ thêm ~130 token nạp sẵn mỗi phiên.
- Gợi ý (giao việc, bàn giao, cảnh báo ngân sách) nằm trên khung và trong thông báo — người dùng phải nhìn khung mới thấy; model không tự biết.
- Số liệu đọc từ transcript ở nền (15 giây/lần khi khung mở, 60 giây/lần khi đóng mà thông báo bật).
