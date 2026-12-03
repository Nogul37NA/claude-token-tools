# Xử lý sự cố và hạn chế đã biết

Mỗi dòng: thấy gì → vì sao → làm gì. Mô tả tính năng: [tinh-nang.md](tinh-nang.md). Lý do của các quyết định: [adr/](adr/README.md).

## Cài đặt và cập nhật

| Thấy gì | Vì sao | Làm gì |
|---|---|---|
| Gõ `/token-estimate` app không nhận | Lệnh của plugin luôn kèm tên plugin | Gõ `/token-tools:token-estimate` |
| `claude plugin update token-tools` không cập nhật | Phải ghi đủ tên@marketplace | `claude plugin update token-tools@token-tools` |
| Sửa plugin xong, phiên khác vẫn chạy bản cũ | Engine 2.1.321 cài một bản sao theo `version` trong `~/.claude/plugins/cache/`; `/reload-plugins` ở phiên đang chạy có thể giữ bản cũ. Engine 2.1.325 với marketplace là thư mục trên máy thì đọc thẳng từ thư mục đó (`plugin update` in "read from its folder") | Tăng `version` trong `.claude-plugin/plugin.json` → `claude plugin marketplace update token-tools` → `claude plugin update token-tools@token-tools` → `/reload-plugins` hoặc mở phiên mới |
| Gõ `/token-tools:ship` (hoặc `race` / `spawn` / `sync-models` / `autotest`) mà lệnh không chạy | Các lệnh này có `disable-model-invocation: true` (0.34.0). Tài liệu Claude Code mô tả trường này cho skill và lệnh của project, chưa nói rõ cho lệnh của plugin | Ghi lại phiên bản engine và báo lại; tạm thời xoá dòng đó trong `commands/<lệnh>.md` |
| Claude không tự chạy `ship` / `race` khi bạn chỉ nhắc tới | Đúng thiết kế: lệnh mở phiên, chạy nhiều agent hoặc ghi cấu hình chỉ chạy khi người gõ | Gõ lệnh |

## Số liệu

| Thấy gì | Vì sao | Làm gì |
|---|---|---|
| $ của `ctt` cao hơn $ Claude Code tự báo (12/11/2026: $54,27 so với $31,59) | `ctt` tính theo bảng giá API; giả thuyết gần nhất là Claude Code tính đọc cache $0,10 và ghi cache 1 giờ theo giá 5 phút | Với gói thuê bao, dùng % hạn mức làm thước đo (`/token-tools:token-limits`) |
| Token từng agent và ngân sách agent luôn bằng 0 trên Windows | Transcript của agent con nằm ở đường dẫn dài hơn 260 ký tự (phiên mở không chọn thư mục) | Cập nhật lên ≥ 0.22.2 |
| Báo cáo thiếu các phiên cũ | Claude Code tự xoá transcript theo `cleanupPeriodDays` | Lưu mốc thành CSV khi còn (`report --out`); không tính lại được về sau |
| Báo cáo ghi "model lạ" | Model id chưa có trong bảng giá, đang tính theo giá fallback | Thêm model vào `~/.claude/claude-token-tools/prices.toml` |
| `$ / 1%` hạn mức dao động | Mới có ít mốc; mỗi mốc là cận dưới (claude.ai và máy khác cũng tính vào hạn mức) | Ghi ≥ 5 mốc ở các thời điểm khác nhau rồi mới dùng để ước lượng |

## Quyền và hộp hỏi

| Thấy gì | Vì sao | Làm gì |
|---|---|---|
| Phải bấm cho phép quá nhiều lần | Hộp hỏi đến từ chế độ quyền của phiên, không phải từ token-tools: ở chế độ mặc định các chỗ "hỏi" của vai không thêm hộp nào | Đổi chế độ quyền của phiên, hoặc tự thêm quy tắc cho phép vào `settings.json` (vd `Bash(py -I tests/run_tests.py)`) |
| Agent hết ngân sách hỏi liên tục | Trước 0.34.0 mọi lượt gọi tool đều hỏi | ≥ 0.34.0: hỏi một lần rồi sau mỗi `[budget] ask_step` × ngân sách. Bấm *Tăng ngân sách* hoặc *Tạm dừng* trên thẻ agent |
| Phiên Auto: lệnh "luôn hỏi" (`git push`, lệnh có `prod`…) chạy mà không hiện hộp hỏi | Đo 18/11/2026: ở chế độ Auto câu hỏi của hook không hiện; nguyên nhân chưa xác nhận | Thêm `[auto_mode] ask = "deny"` vào `~/.claude/claude-token-tools/permissions.toml` — chỗ lẽ ra hỏi thành chặn |
| Phiên Auto có `ask = "deny"`: agent không commit, push, POST tới `localhost` được | Đúng thiết kế: mọi chỗ "hỏi" thành chặn, agent ghi việc đó vào báo cáo | Tự làm việc đó. `[always_ask]` là mục khoá (0.36.0): một máy không tự bỏ mẫu được |
| Đã xoá một mẫu `[always_ask]` hoặc một mã `auto_approve_never` trên máy mà vẫn bị hỏi | Mục khoá (0.36.0): bản của máy chỉ thêm được, mục mặc định được giữ lại | `py -I bin/ctt.py permissions` in dòng ⚠ cho từng chỗ bị giữ. Cần nới cho cả nhóm: sửa `defaults/` và phát hành bản mới |
| Sửa `permissions.toml` bằng tay chưa có hiệu lực | Khung đọc lại hồ sơ quyền mỗi phút một lần (0.23.1) | Chờ một phút. File TOML sai thì khung báo một dòng và dùng bản trước |
| Agent bị chặn mà bạn muốn cho | Vai của agent không có quyền đó | Phòng điều hành → *Quyền hạn*: thêm đường dẫn / lệnh, hoặc *Tạm tắt* vai (lệnh nguy hiểm vẫn hỏi) |

## Phòng điều hành và thông báo

| Thấy gì | Vì sao | Làm gì |
|---|---|---|
| Thông báo hệ thống "token-tools: its prompt.compose hook was skipped. 'cc-plugin-sec-default' runs first" | Plugin bảo mật do tổ chức cài chuyển sự kiện đi vòng qua các plugin khác | Không cần làm gì. Chỉ `[delegation] hint_model = true` mất tác dụng; plugin không tìm cách vượt qua |
| Thông báo không tới, ô **Thông báo** ghi `disabled` / `no-channel` | Thông báo của app đang tắt | Bật thông báo của app |
| Ô **Thông báo** ghi `no-surface` | App không nhận thông báo từ mod: app desktop (thử 20/11/2026, kể cả khi bật Remote Control), `-p`, SDK | Chỉ terminal báo được: iTerm2 / kitty / Ghostty |
| Mục MCP hiện ⚠ "Schema MCP chiếm … token" | Tổng schema tool MCP trong context vượt `[mcp] schema_warn_tokens` (20k) | Tắt server chưa gọi lần nào bằng `/mcp`; hoặc nâng ngưỡng (`0` = tắt cảnh báo) |
| `ctt report` in "Ghi lại cache … KHÔNG do nghỉ" | Đổi model giữa phiên, compact, hoặc tool / MCP / plugin đổi làm cache mất hiệu lực | `py -I bin/ctt.py cache-breaks` xem từng lượt và nguyên nhân |
| MCP server ghi *cần đăng nhập* | Server chưa được cấp quyền trong phiên | `/mcp` |
| Nút "Mở transcript trong app" không chạy | Chỉ chạy khi khung nằm cạnh khung chat | Đặt khung cạnh khung chat |
| Hook cảnh báo quá nhiều | Ngưỡng mặc định 200k / 60 phút / 8k | Chỉnh `[hooks]` trong policy, hoặc `CTT_HOOKS=off` |
| Đổi model giữa phiên mà không thấy dòng 🔀 | Context dưới `[hooks] rewrite_warn_min_tokens` (20k), tên model không rõ (`default`), hoặc app không ghi lệnh `/model` vào transcript | `py -I bin/ctt.py cache-breaks` vẫn đếm lượt đó sau khi nó xảy ra |
| Gửi câu hỏi mà bị trả lại "Chưa gửi lượt này…" | Đã đặt `[hooks] rewrite_confirm_usd`: lượt sắp ghi lại cache từ mức $ đó bị giữ một lần | Làm theo lời báo (đổi lại model cũ / mở phiên mới), hoặc gửi lại đúng câu đó. Bỏ hẳn: đặt lại `0` |

## Ship, race, phiên con

| Thấy gì | Vì sao | Làm gì |
|---|---|---|
| `ship-step --status done` bị từ chối | Mã lần thử đã cũ: bước đã được bắt đầu lại | `ship-next <id>` xem lần thử đang chạy, báo lại với `--attempt <mã>` |
| `ship-step --status running` bị từ chối | Bước còn chờ bước khác (`needs`) hoặc cổng quyết định | `ship-next <id>` |
| "Cần chú ý" báo bước treo ⚠ khi đang build | Không transcript nào được ghi thêm trong `stall_minutes`; chỉ là cảnh báo | Chờ, hoặc tăng `[workflow] stall_minutes` (`0` = tắt) |
| `ship-stage --auto-approved` bị từ chối | Công cụ kiểm lại: phiếu có mã rủi ro trong `auto_approve_never`, mức rủi ro Cao, kế hoạch mở phiên con, hoặc `auto_approve_usd = 0` | Duyệt tay; `ship-approval <id>` in lý do |
| `ship-fix` bị từ chối | Đã hết `[workflow] fix_rounds` vòng sửa (mặc định 2) | Ghi phần còn lại thành việc mở ở bước Giao; cần nhiều vòng hơn thì tăng `fix_rounds` |
| `race-stats` ghi CHƯA ĐỦ MẪU | Model·effort đó có ít hơn `[race] min_samples` cuộc (mặc định 5) | Chưa đổi `[roles]` theo số đó; chạy thêm cuộc đua |
| `testcase-env` in ⚠ "mật khẩu ghi thẳng" hoặc `"CHƯA ĐẶT"` | Mật khẩu gõ thẳng trong policy, hoặc biến `${env:…}` chưa có trên máy | Đổi thành `${env:TÊN_BIẾN}`, đặt biến (xem [cài cho người mới](cai-dat-cho-nguoi-moi.md)), mở lại app |
| Lệnh mở phiên con bị từ chối | Vượt `[sessions] max_depth` (2) hoặc `max_children` (4) | Đóng bớt phiên con hoặc nâng trần trong policy |
| Tin giữa phiên cha và phiên con không tới (⚠ trên cây phiên) | Hai phiên khác chế độ quyền, Claude Code giữ tin lại | Mở phiên con cùng chế độ quyền |
| `race-start --ship` bị từ chối | Tree bẩn, bước chưa chạy, không phải bước code, đã đua, hoặc quá `race_steps` | Chạy bước đó bằng một agent như thường |
| `ship-review` bị bỏ qua | Không tìm thấy chương trình, quá `timeout_seconds`, hoặc mã thoát khác 0 | Kiểm `[review] command`; lượt không dừng vì bước này |
| `/token-tools:autotest` không ghi vào ô đã có kết quả | Ô đã điền được giữ nguyên (0.31.3); mọi ô đã điền thì thoát mã 2 | `--force` nếu muốn ghi đè |

## Hạn chế đã biết

Đo lường

- Chi phí là giá API quy đổi, lệch với số Claude Code tự báo; giá đọc cache có `assumed = true` trong `prices.toml` là giả định. $ do Claude Code tự báo chưa lấy được trên máy phát triển (app desktop không chạy status line).
- Loại task được gán sau khi làm (số file đã sửa, số lượt), không phải trước.
- `ctt delegation` chỉ so token và $, không thấy việc phải làm lại.

Quyền

- Quyền theo vai chỉ áp cho agent có vai. Phiên chính, `general-purpose`, `Explore` và agent của Workflow không bị giới hạn.
- `developer` / `debugger` / `tester` / `automation` thừa hưởng mọi tool (không khai `tools:`); chỉ đường dẫn và lệnh của chúng bị giới hạn.
- "Nội dung đọc được là dữ liệu" là lớp mềm trong lời nhắc — model vẫn có thể bị dẫn dắt. Lớp cứng mới chỉ xét lệnh shell: `WebFetch` và script agent tự viết rồi chạy (`node`, `py`) không bị các mẫu gửi dữ liệu bắt.
- Ở chế độ Auto, chỗ "hỏi" không hiện hộp hỏi và lệnh vẫn chạy trừ khi đặt `[auto_mode] ask = "deny"`; nguyên nhân chưa được xác nhận.
- Quyền tool MCP theo vai chưa có ô chọn trên khung (sửa bằng `permissions-set` hoặc file).

Điều khiển

- App không có lệnh dừng agent: *Tạm dừng* là chặn mềm các lượt gọi tool tiếp theo.
- Bước treo chỉ là cảnh báo; một lệnh build chạy lâu hơn ngưỡng cũng bị báo.
- App desktop không nhận thông báo từ mod (thử 20/11/2026).
- Trên máy có `cc-plugin-sec-default`, hook `prompt.compose` bị bỏ qua.
- `ship-review` (review bằng nhà cung cấp khác) mới test bằng chương trình giả, chưa chạy với CLI thật nào.
