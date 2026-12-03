# token-tools

Plugin `token-tools` (repo `claude-token-tools`; tên plugin không được bắt đầu bằng `claude-` — engine Claude Code 2.1.321 từ chối).

Quản lý token và chọn model cho Claude Code, dùng chung cho mọi project trên máy.
Python ≥ 3.11 thuần (không thư viện ngoài). Chỉ đọc dữ liệu local trong `~/.claude/projects`, không gửi đi đâu.

## Cài (plugin Claude Code)

```bash
claude plugin marketplace add https://github.com/Nogul37NA/claude-token-tools.git; claude plugin install token-tools@token-tools
```

Cập nhật: `claude plugin update token-tools@token-tools` (phải ghi đủ tên@marketplace). Plugin chỉ thêm ~130 token nạp sẵn mỗi phiên (`claude plugin details token-tools`). Lần đầu: `/token-tools:token-setup <thư mục chứa project>` rồi `/token-tools:token-report`.

## Lệnh

Lệnh plugin luôn gọi kèm tên plugin (app không nhận tên rút gọn như `/token-estimate`). Lệnh có ✎ chỉ chạy khi bạn gõ: chúng mở phiên, chạy nhiều agent hoặc ghi cấu hình, Claude không tự gọi. Tham số và mô tả đầy đủ: [docs/lenh.md](docs/lenh.md).

| Lệnh trong phiên | Việc |
|---|---|
| `/token-tools:token-setup` | Khai các thư mục chứa project của máy (lần đầu) |
| `/token-tools:token-report` | Token và chi phí quy đổi theo ngày / project / phiên |
| `/token-tools:token-calibrate` | P50/P90 token và chi phí theo loại task |
| `/token-tools:token-limits` | Ghi mốc % hạn mức gói ↔ $ quy đổi |
| `/token-tools:token-estimate` | Phiếu ước lượng trước khi làm: token, $, % hạn mức, model từng bước, rủi ro, ngân sách |
| `/token-tools:control-room` | Phòng điều hành: agent nào đang làm gì, token / $ từng agent, hạn mức, quyền hạn |
| `/token-tools:ship` ✎ | Một yêu cầu → sản phẩm qua 7 chặng, 2 lần duyệt (kế hoạch, commit) |
| `/token-tools:race` ✎ | Cùng một việc giao 2–3 agent khác model, test + review mù, bạn chọn bản thắng |
| `/token-tools:spawn` ✎ | Mở thẳng một phiên con cho một việc |
| `/token-tools:handoff` | Bàn giao sang phiên mới bằng bản tóm tắt ≤ 2k token |
| `/token-tools:devtest` | File Dev test + Smoke test (.xlsx) bàn giao cho QC từ code đã đổi |
| `/token-tools:testcase` | Bộ test case (.xlsx) từ SRS / PRD / Postman, hoặc sửa theo comment review |
| `/token-tools:autotest` ✎ | File test case → script tự động → chạy → điền kết quả vào bản sao |
| `/token-tools:sync-models` ✎ | Áp chính sách model cho agent + phiên chính — xem diff, đồng ý mới ghi |

## Phần tự chạy (chi tiết: [docs/tinh-nang.md](docs/tinh-nang.md))

- **Hook cảnh báo** (mặc định không chặn): context vượt 200k token, phiên nghỉ quá 60 phút, đổi model giữa phiên, một lần gọi tool trả > 8k token. Tắt nhanh: `CTT_HOOKS=off`.
- **Phòng điều hành**: khung cạnh khung chat — hạn mức, ngân sách phiếu, mỗi agent một thẻ, MCP, tiến độ ship / race, thông báo.
- **Quyền theo vai**: mỗi lần agent con gọi tool được xét theo vai trước khi chạy; chỉ siết thêm so với Claude Code, phiên chính không bị giới hạn. **Ngân sách từng agent** theo phiếu ước lượng đã duyệt hoặc trần `[budget.roles]`; hết thì hỏi bạn.
- **9 agent theo vai** gọi được ở mọi project: `token-tools:planner`, `architect`, `research`, `developer`, `debugger`, `tester`, `automation`, `reviewer`, `docs`.

## Dùng trực tiếp (không qua plugin)

```bash
py -I bin/ctt.py report --days 14        # token theo ngày / project / phiên
py -I bin/ctt.py calibrate --days 30     # P50/P90 token và chi phí theo loại task
py -I bin/ctt.py sync                    # xem diff policy model (dry run)
py -I bin/ctt.py sync --apply            # ghi
py -I bin/ctt.py limits --five-hour 22 --five-hour-reset 2026-11-11T11:20:00Z \
                        --week 65 --week-reset 2026-11-13T02:00:00Z   # ghi mốc % hạn mức gói ↔ $ quy đổi
py -I bin/ctt.py limits                  # xem trung vị $ / 1% hạn mức
py -I tests/run_tests.py                 # chạy test
```

## Cấu hình (2 lớp)

| Lớp | Vị trí | Ai sửa |
|---|---|---|
| Mặc định | `defaults/policy.toml`, `defaults/prices.toml`, `defaults/permissions.toml` (trong repo) | người phát hành tool |
| Riêng từng máy | `~/.claude/claude-token-tools/policy.toml`, `prices.toml`, `permissions.toml` — chỉ ghi phần cần đè (vd `[scan] roots`) | người dùng; cập nhật tool không ghi đè |

Sửa plugin xong muốn các phiên khác thấy: tăng `version` trong `.claude-plugin/plugin.json` → `claude plugin marketplace update token-tools` → `claude plugin update token-tools@token-tools` → `/reload-plugins` hoặc mở phiên mới (vẫn ra bản cũ: xem [xử lý sự cố](docs/xu-ly-su-co.md)).
Báo cáo ghi vào `~/.claude/claude-token-tools/reports/` (đổi bằng `--out`). Biến môi trường: `CTT_HOME`, `CTT_CLAUDE_PROJECTS`.

## Tài liệu

| File | Nội dung |
|---|---|
| [docs/lenh.md](docs/lenh.md) | Bảng lệnh đầy đủ, lệnh `ctt` của phiếu ước lượng |
| [docs/tinh-nang.md](docs/tinh-nang.md) | Từng tính năng theo chủ đề: hook, Phòng điều hành, quyền, ngân sách, giao việc, ship, số liệu đối chiếu, cấu trúc mã nguồn |
| [docs/cai-dat-cho-nguoi-moi.md](docs/cai-dat-cho-nguoi-moi.md) | Cài cho người mới trong nhóm: cái gì chung, cái gì riêng, mục khoá, tài khoản test |
| [docs/xu-ly-su-co.md](docs/xu-ly-su-co.md) | Gặp gì thì làm gì, và các hạn chế đã biết |
| [docs/adr/](docs/adr/README.md) | Vì sao làm thế: các quyết định lớn |
| [CHANGELOG.md](CHANGELOG.md) | Thay đổi theo từng phiên bản |

## Lộ trình

GĐ0 mốc ban đầu ✅ · GĐ1 lõi + test ✅ · GĐ2 đối chiếu số liệu (token ✅, $ chờ CLI) · GĐ3 plugin ✅ · GĐ4 hook cảnh báo ✅ · GĐ5 phiếu ước lượng ✅ · GĐ6 đo hiệu quả 2 tuần · GĐ7 thử nghiệm 2–3 người.
