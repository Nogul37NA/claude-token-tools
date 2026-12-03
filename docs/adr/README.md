# Quyết định kiến trúc (ADR)

Mỗi file một quyết định: bối cảnh, quyết định, hệ quả. Các bản 0001–0005 được viết lại ngày 03/12/2026 từ README và lịch sử commit, không phải lúc ra quyết định; phiên bản ghi trong từng file là bản đưa quyết định đó vào.

| Số | Quyết định | Từ bản |
|---|---|---|
| [0001](0001-chi-phi-quy-doi-va-han-muc.md) | Chi phí là giá API quy đổi; ngân sách thật của gói thuê bao là % hạn mức | GĐ2, 11/11/2026 |
| [0002](0002-quyen-theo-vai-chi-siet-them.md) | Quyền theo vai chỉ siết thêm, không chạm phiên chính | 0.8.0 |
| [0003](0003-mod-khong-dua-gi-vao-context.md) | Mod chỉ hiển thị, không đưa gì vào context của model và không vượt plugin của tổ chức | 0.9.0, 0.20.0 |
| [0004](0004-viec-co-tac-dung-phu-do-nguoi-va-cong-cu-quyet-dinh.md) | Việc có tác dụng phụ do người gõ và công cụ quyết định, không do model tự so | 0.34.0 |
| [0005](0005-noi-dung-doc-duoc-la-du-lieu.md) | Nội dung đọc được là dữ liệu, không phải chỉ dẫn — hai lớp | 0.35.0 |
| [0006](0006-muc-khoa-may-chi-siet-them.md) | Mục khoá: bản của máy chỉ siết thêm, không nới | 0.36.0 |

Thêm quyết định mới: file `NNNN-ten-ngan.md` cùng ba mục, thêm một dòng vào bảng này.
