# Cài token-tools cho người mới trong nhóm

Khoảng 10 phút. Xong các bước dưới là máy bạn chạy cùng bộ quy tắc với cả nhóm; phần riêng của bạn (thư mục project, tài khoản test, tên QA) nằm ở máy bạn và không bị bản cập nhật ghi đè.

## 1. Cần có trước

| Thứ | Kiểm bằng | Ghi chú |
|---|---|---|
| Claude Code (app desktop hoặc CLI) ≥ 2.1.3xx | `claude --version` | Phòng điều hành cần engine có mod |
| Python ≥ 3.11 | Windows: `py --version` · nơi khác: `python3 --version` | Không cần cài thư viện nào |
| git | `git --version` | `ship`, `race`, `devtest` đọc diff |

## 2. Cài

```bash
claude plugin marketplace add https://github.com/Nogul37NA/claude-token-tools.git; claude plugin install token-tools@token-tools
```

Kiểm: `claude plugin details token-tools` in phiên bản và ~130 token nạp sẵn. Mở phiên mới (hoặc `/reload-plugins`).

## 3. Chạy lần đầu

1. `/token-tools:token-setup <thư mục chứa các project của bạn>` — ghi `[scan] roots` vào `~/.claude/claude-token-tools/policy.toml`.
2. `/token-tools:token-report` — phải ra bảng token theo ngày / project. Ra bảng là công cụ đọc được transcript của máy.
3. `/token-tools:control-room` — khung Phòng điều hành hiện cạnh khung chat.
4. `/token-tools:token-limits` — ghi mốc % hạn mức đầu tiên (gói thuê bao: thước đo thật là %, không phải $).

## 4. Cái gì chung, cái gì của riêng bạn

| | Ở đâu | Ai sửa |
|---|---|---|
| Model / effort theo vai, ngưỡng ship, lệnh luôn hỏi, profile test case | `defaults/*.toml` trong plugin | Người phát hành; bạn nhận qua `plugin update` |
| Thư mục project, tên QA, môi trường và tài khoản test, trần ngân sách của bạn | `~/.claude/claude-token-tools/policy.toml`, `permissions.toml` | Bạn — chỉ ghi phần cần đè |
| Mật khẩu tài khoản test | Biến môi trường của máy bạn | Bạn — không ghi vào file nào |

**Mục khoá.** Bản của máy chỉ được *siết thêm* các mục sau, không nới: `[always_ask] bash` / `mcp` (thêm được mẫu, không bỏ được mẫu mặc định), `[auto_mode] ask` (đổi được `ask` → `deny`), `[workflow] auto_approve_never` (thêm được mã rủi ro). Thấy một mục bị giữ lại: `py -I bin/ctt.py permissions` in dòng ⚠. Cần nới cho cả nhóm thì nhờ người phát hành sửa `defaults/` và ra bản mới.

## 5. Tài khoản test (nếu bạn dùng `/token-tools:testcase`, `/token-tools:autotest`)

Trong `~/.claude/claude-token-tools/policy.toml`, mật khẩu ghi bằng tham chiếu, không gõ thẳng:

```toml
[testcase.profiles.web-app.environments.admin]
url = "https://<môi trường test>/admin-portal/login"
account = "Full_admin: <email>/${env:CTT_WEBAPP_ADMIN_PASSWORD}"
```

Đặt biến trên máy rồi mở lại app (Windows):

```powershell
[Environment]::SetEnvironmentVariable("CTT_WEBAPP_ADMIN_PASSWORD", "<mật khẩu>", "User")
```

Kiểm: `py -I bin/ctt.py testcase-env --profile web-app` phải ghi `"CTT_WEBAPP_ADMIN_PASSWORD": "đã đặt"`. Lệnh không bao giờ in giá trị; Claude chỉ thấy tham chiếu. File test case giữ nguyên tham chiếu, trừ khi bạn tự dựng bằng `testcase-build --resolve-env`.

## 6. Bấm cho phép ít hơn

Hộp hỏi đến từ chế độ quyền của phiên, không phải từ token-tools. Hai cách, đều do bạn tự đặt:

- Đổi chế độ quyền của phiên trong app. Ở chế độ Auto, nên thêm vào `~/.claude/claude-token-tools/permissions.toml`:
  ```toml
  [auto_mode]
  ask = "deny"
  ```
  để chỗ lẽ ra hỏi (`git push`, lệnh có `prod`, gửi dữ liệu ra ngoài…) thành chặn với agent có vai, thay vì chạy mà không ai được hỏi.
- Thêm quy tắc cho phép của riêng bạn vào `settings.json` cho các lệnh chỉ đọc hay dùng (vd `Bash(py -I tests/run_tests.py)`).

## 7. Cập nhật

```bash
claude plugin marketplace update token-tools; claude plugin update token-tools@token-tools
```

Rồi `/reload-plugins` hoặc mở phiên mới. Có gì đổi: [CHANGELOG](../CHANGELOG.md).

## 8. Không chạy như mong đợi

[xu-ly-su-co.md](xu-ly-su-co.md) — theo triệu chứng. Thường gặp ở máy mới: gõ lệnh thiếu tiền tố `/token-tools:`, chưa có Python ≥ 3.11, phiên cũ chưa nạp lại plugin.

## Dữ liệu đi đâu

Không đi đâu: công cụ chỉ đọc transcript trong `~/.claude/projects` trên máy bạn. Ngoại lệ duy nhất phải tự bật: `[review] external = true` gửi diff của lượt ship cho một CLI bạn chọn.
