# 0004 — Việc có tác dụng phụ do người gõ và công cụ quyết định

Trạng thái: đang áp dụng (0.34.0)

## Bối cảnh

- `ship`, `race`, `spawn`, `sync-models`, `autotest` mở phiên, chạy nhiều agent hoặc ghi cấu hình. Model có thể tự gọi một lệnh khi câu chữ của người dùng chỉ na ná.
- Lần duyệt 1 của `/token-tools:ship` được bỏ qua khi phiếu rẻ hơn `[workflow] auto_approve_usd`, và chính model tự so số tiền. Một migration rẻ vẫn là migration.

## Quyết định

- Năm lệnh trên có `disable-model-invocation: true`: chỉ chạy khi người gõ. Bước race trong ship đọc thẳng `commands/race.md` thay vì gọi lệnh.
- Tự duyệt do công cụ quyết định, không do model: `ctt ship-approval` trả lời tự duyệt hay phải hỏi kèm lý do. Luôn hỏi khi phiếu có mã rủi ro trong `[workflow] auto_approve_never` (mặc định `flyway`, `prod_hotfix`, `money`, `auth`, `unclear_requirements`), phiếu ở mức rủi ro Cao, hoặc kế hoạch mở phiên con.
- `ship-stage --auto-approved` kiểm lại điều kiện và từ chối nếu không đủ; lượt ghi ai duyệt (`approval.by` = `user` / `auto`).
- Mặc định `auto_approve_usd = 0`: luôn hỏi.

## Hệ quả

- Loại rủi ro quyết định việc hỏi, số tiền chỉ là điều kiện cần.
- Lượt tự duyệt để lại dấu vết, đo được trong báo cáo ship.
- Tài liệu Claude Code mô tả `disable-model-invocation` cho skill và lệnh của project, chưa nói rõ cho lệnh của plugin — phải gõ thử sau khi cập nhật engine.
