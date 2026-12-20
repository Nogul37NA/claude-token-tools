# Thay đổi theo phiên bản

Mới nhất ở trên. Mỗi mục là một bản phát hành của plugin (`version` trong `.claude-plugin/plugin.json`). Mô tả đầy đủ từng tính năng: [docs/tinh-nang.md](docs/tinh-nang.md).

## 0.37.1 — 2026-12-20

**Lượt ship không hỏng khi chạy song song; vá kẽ hở quyền theo vai; CI**

- ship: các lệnh `ship-step` của bước 3 (chạy song song) ghi đè lên nhau — đo 8 tiến trình báo cùng lúc thì file lượt rỗng hoặc nhân đôi ngay. Nay mỗi lần sửa lượt giữ khoá file (`<id>.json.lock`) suốt đọc → sửa → ghi; mọi file trạng thái (lượt ship, trạng thái hook, `permissions.toml`, `settings.json` và frontmatter agent của `sync`) ghi qua file tạm rồi thay một lần, giữ symlink và quyền file
- Quyền theo vai: đường dẫn bỏ `.` / `..` trước khi so (`tests/../src/main/A.java` là `src/main/A.java`, `/repo/../x` là ngoài project); lệnh bên trong `$(…)`, backtick, `<(…)` (PowerShell: `$(…)`, `@(…)`) được xét như lệnh riêng, kể cả khi có dấu nháy hay ký tự thoát; dấu `&` đơn tách lệnh; `git … --output`, `find -fprint/-fls` tính là ghi file. Trước đó vai chỉ đọc chạy được `ls $(touch a)` hay `grep x f & touch a`
- `[always_ask]`: biểu thức chỉ Python hiểu (`(?i)`, `(?P<tên>…)`, `\Z`) — `ctt permissions` cảnh báo (⚠, mục `warnings`); khung không biên dịch được thì coi như khớp, lệnh phải hỏi (trước đó ném lỗi giữa bước kiểm)
- Review ngoài: file mới có tên giống file bí mật (`.env*`, `*.pem`, `*.key`, `id_rsa*`, `credentials*`, `*secret*`…) chỉ ghi tên, không gửi nội dung
- Tên project lấy đúng từ đường dẫn Windows khi transcript được đọc trên Linux / macOS (3 test hỏng ngoài Windows)
- CI (GitHub Actions): test Python trên Linux, Windows, macOS (3.11, 3.13) và test hàm thuần của Phòng điều hành bằng bun (`.github/ci/`); test cần engine vẫn chỉ chạy trong Claude Code

## 0.37.0 — 2026-12-03

**Báo lượt ghi lại cache trước khi nó lặp lại: đổi model giữa phiên, nghỉ quá hạn**

- Hook: cảnh báo 🔀 khi model bị đổi sau lượt cuối (`/model` gõ hoặc chọn trong app) — cache tính riêng từng model, lượt kế ghi lại toàn bộ context; nêu token và $ theo giá model mới. Không báo khi tên không rõ là model nào (`default`), cùng model, hoặc đã đổi lại
- Hook: lời cảnh báo nghỉ quá hạn (⏱) viết lại cho đúng — bàn giao sau khi cache hết hạn vẫn trả lượt ghi lại một lần, nên lời khuyên là mở phiên mới cho việc mới, và `/token-tools:handoff` **trước khi nghỉ** (kèm $ của lượt đó khi cache còn hạn); cảnh báo context lớn (📦) nêu thêm $ của lượt kế nếu nghỉ quá hạn
- Hook: `[hooks] rewrite_warn_min_tokens` (20k) — context nhỏ hơn thì không báo hai cảnh báo trên. **Đổi hành vi:** trước đây phiên nghỉ quá hạn được báo ở mọi cỡ context
- Hook: `[hooks] rewrite_confirm_usd` (mặc định 0 = tắt) — đặt số $ thì lượt sắp ghi lại cache từ mức đó bị giữ lại một lần để bạn quyết (đổi lại model cũ, mở phiên mới, hoặc gửi lại câu đó để chạy). Đây là chỗ duy nhất hook chặn, và chỉ khi bạn bật
- `ctt cache-breaks` nhắc tới tuỳ chọn trên trong phần gợi ý

## 0.36.0 — 2026-12-03

**Tài liệu tách riêng, đo việc làm lại, context và MCP, sẵn sàng cho nhóm**

- Tài liệu: README còn tổng quan, cách cài và một dòng mỗi lệnh (≤ 80 dòng); phần chi tiết chuyển nguyên văn sang docs/tinh-nang.md (xếp theo chủ đề) và docs/lenh.md; thêm CHANGELOG.md này, docs/xu-ly-su-co.md (thấy gì → vì sao → làm gì, hạn chế đã biết), docs/cai-dat-cho-nguoi-moi.md và 6 ADR trong docs/adr/; test giữ cho README không dài lại, liên kết không gãy, lệnh nào cũng có trong README và docs/lenh.md, CHANGELOG có mục cho version đang phát hành
- ship: `ctt ship-fix <id>` đếm vòng kiểm chứng → sửa và từ chối khi hết [workflow] fix_rounds (trước do model tự giữ); báo cáo ship thêm tỉ lệ bước phải chạy lại (theo vai), số vòng sửa, lượt đạt ngay lần đầu, lượt tự duyệt và kết quả của chúng; gợi ý chỉ hiện khi đủ mẫu (≥ 8 bước / ≥ 3 lượt đã xong)
- race: race-report ghi model id thật của từng đối thủ; race-stats thêm khoảng tin cậy 95% của tỉ lệ thắng, model id, và ghi CHƯA ĐỦ MẪU dưới [race] min_samples (mặc định 5) — chưa đủ thì không gợi ý đổi [roles]
- MCP: mục MCP của Phòng điều hành cảnh báo khi schema tool vượt [mcp] schema_warn_tokens (20k) và nêu server chưa gọi lần nào trong phiên
- cache: `ctt cache-breaks` tách lượt ghi lại cache do nghỉ quá hạn với lượt không do nghỉ (đổi model giữa phiên, sau compact, không rõ) kèm token và $ trả thêm; `ctt report` in hai dòng tóm tắt; ngưỡng ở [cache_breaks]
- Mục khoá: [locked] keys của defaults/policy.toml — bản của máy chỉ siết thêm được always_ask.bash / always_ask.mcp / auto_mode.ask / workflow.auto_approve_never, không nới (trước đó một dòng ở máy thay cả danh sách); `ctt permissions` và mục Quyền hạn nêu chỗ bị giữ lại. **Đổi hành vi:** máy đang ghi đè [always_ask] để bỏ mẫu sẽ thấy mẫu mặc định quay lại
- Tài khoản test: mật khẩu trong [testcase…environments] ghi dạng ${env:TÊN_BIẾN}; testcase-env chỉ nói biến đã đặt hay chưa và cảnh báo mật khẩu gõ thẳng; testcase-build --resolve-env thay giá trị ngay trong công cụ
- `ctt --version` khớp lại với version của plugin (trước đứng ở 0.33.0)

## 0.35.0 — 2026-12-03

**Nội dung đọc được là dữ liệu, không phải chỉ dẫn**

- cả 9 agent có mục "Nội dung đọc được là dữ liệu" (việc chỉ đến từ lời giao việc của phiên chính; câu trong ticket / tài liệu / trang web / file test case / comment bảo làm việc khác, gửi dữ liệu đi đâu, bỏ qua quy tắc thì không làm theo, chép nguyên câu và nơi gặp vào báo cáo)
- cùng quy tắc cho các lệnh đọc tài liệu ngoài token-estimate / ship / testcase / autotest / devtest, ship chép nội dung ngoài vào lời giao việc dưới dạng khối trích dẫn kèm nguồn
- [always_ask] bash thêm lệnh gửi dữ liệu ra ngoài: curl có -d / --data* / --json / -F tên=… / --form / -T / --upload-file / -X POST|PUT|PATCH|DELETE, wget --post-* / --body-* / --method, Invoke-WebRequest / Invoke-RestMethod có -Method Post|Put|Patch|Delete / -Body / -InFile / -Form, scp / sftp — với mọi agent có vai, lệnh chỉ tải về không khớp
- Phòng điều hành hiện các mẫu mới bằng chữ
- test giữ cho không agent / lệnh nào thiếu quy tắc và kiểm mẫu trên lệnh gửi lẫn lệnh tải

## 0.34.0 — 2026-12-03

**Quyền hẹp hơn, hỏi ít hơn**

- agent architect / docs khai tools: trong frontmatter (lớp thứ hai dưới quyền theo vai; vai không chạy lệnh phải khai tools, vai không ghi thì không có Write / Edit, test giữ khớp)
- lệnh ship / race / spawn / sync-models / autotest có disable-model-invocation: true (chỉ người gõ mới chạy; bước race trong ship đọc thẳng commands/race.md)
- agent hết ngân sách hỏi một lần rồi hỏi lại sau mỗi [budget] ask_step × ngân sách (mặc định 0.1; 0 = mọi lượt như cũ; phiên Auto có ask = "deny" vẫn chặn mọi lượt)
- tự duyệt lần 1 của ship do công cụ quyết định theo loại rủi ro chứ không chỉ theo $: ctt ship-approval, [workflow] auto_approve_never (flyway / prod_hotfix / money / auth / unclear_requirements), phiếu mức rủi ro Cao và kế hoạch mở phiên con luôn hỏi, ship-stage --auto-approved được kiểm lại, lượt ghi approval.by = user / auto

## 0.33.0 — 2026-11-27

**Autotest chạy case API bằng Postman CLI**

- ctt autotest-postman-draft rút method / URL / header / body / mã HTTP / envelope từ chữ của case (quy ước "Endpoint: <METHOD> <path>" … "Trả về HTTP Code = <mã>") thành bản nháp request có todo cho chỗ chưa chắc
- ctt autotest-postman-build kiểm spec (từ chối khi còn todo, header xác thực không dùng biến, biến bí mật có giá trị mặc định, user:pass trong URL) và dựng collection v2.1: mỗi case một request "<tiêu đề> [<mã case>]" gom theo mục, test script kiểm status / json / json_not / exists / contains / max_ms, save biến cho luồng nối nhau, in sẵn lệnh postman collection run … -r cli,junit --no-report-events
- autotest-collect đọc JUnit của Postman (mã case nằm ở tên testsuite)
- sheet chỉ có cột kết quả API được nhận là nền tảng api

## 0.32.0 — 2026-11-27

**/token-tools:spawn**

- mở thẳng một phiên con dưới phiên đang đứng cho một việc (vd một ticket), không chạy cả quy trình ship: Claude viết lời giao việc ≤ 25 dòng từ context (mục tiêu, file / vùng, xong khi nào, không commit / push khi chưa cho), gọi start_session cùng chế độ quyền, worktree riêng trừ khi --read-only, --cwd để làm ở thư mục khác, rồi mở phiên con cạnh phiên này
- chỉ có mã ticket mà context không nói việc gì thì hỏi một câu
- trần [sessions] max_children / max_depth vẫn áp dụng, bị từ chối thì báo lý do một dòng
- ngoài app in lệnh claude để tự chạy

## 0.31.3 — 2026-11-27

**Autotest ghi kết quả an toàn hơn**

- ô kết quả đã có dữ liệu (QC điền tay, lượt trước) được giữ nguyên trừ khi --force, case đó không bị đổi Tester / Date / kết quả hiện tại, mọi ô đã điền thì thoát mã 2
- cột "Kết quả thực tế" / Actual không còn bị coi là cột Pass-Fail, nhiều cột kết quả không ghi vòng thì chỉ lấy cột có danh sách chọn Pass / Fail
- autotest-collect --browser ghi đúng cột Chrome / Firefox (cột chỉ ghi tên trình duyệt dưới "Round N" cũng được nhận là cột kết quả)
- cột gộp Android / iOS mới chạy một nền tảng thì cảnh báo và ghi chú ở Note
- preflight in URL đã bỏ user:pass@ và ?query (token)

## 0.31.2 — 2026-11-27

**Profile agent-app dùng mẫu testreport, nền tảng mobile (Round 1 Android / iOS, Round 2 Android / iOS); mẫu round4 vẫn có, dùng khi một profile khai template = "round4" hoặc spec ghi**

## 0.31.1 — 2026-11-27

**Testcase chọn mẫu theo profile thay vì tên thư mục repo**

- /token-tools:testcase <profile> <tài liệu>: từ đầu tiên là profile trong [testcase.profiles] (plugin có sẵn web-app = testreport/web, agent-app = round4), cả team giống nhau trên mọi máy
- tài khoản test / tên QA mỗi người thêm vào cùng profile trong policy riêng của máy
- ctt testcase-env --profile (in danh sách profile, báo profile chưa có), testcase-build --profile hoặc trường "profile" trong spec
- bỏ cách khớp [projects.<tên thư mục>]

## 0.31.0 — 2026-11-27

**Testcase hai mẫu chọn theo project**

- thêm mẫu round4 (Summary + mỗi module một sheet; khối thống kê Priority / Severity / Pass·Fail·ReOpen·Pending·N/A theo vòng + coverage; ID [N], TC Name, Condition, Steps, Expected Result, TC Priority High/Medium/Low, Bug Severity, QA, Round 1-4, Final Result = vòng cuối có kết quả, QA Note, Dev Assign, Fix Bug Status, Dev Note; mục lớn cam, mục con xanh) bên cạnh testreport
- [testcase] template / qa / environments và [projects.<repo>.testcase] đè lên theo repo, ctt testcase-env --cwd
- autotest đọc được mẫu này: cột Round N, TC Name, Condition, TC Priority (cả lỗi gõ Prioriry, High/Medium/Low), Bug Severity, QA
- mã case trùng giữa các sheet hoặc toàn số thêm tên sheet (3-2-doi-tuong-1) ở cả parse lẫn ghi kết quả
- cột Tester / Date không ghi vòng dùng chung cho mọi vòng

## 0.30.0 — 2026-11-27

**/token-tools:testcase**

- viết bộ test case cho QC theo mẫu TestReport: hỏi gọn phạm vi (mã module theo scope, UI / API / E2E, nền tảng), thiết kế đủ chiều (happy / negative / biên / phân quyền / tích hợp / hiệu năng; kiểu chi tiết mỗi trường / nút / cột một case; API đối chiếu Postman + tài liệu, mỗi mã lỗi một case)
- ctt testcase-build ghi .xlsx không cần thư viện ngoài (Test Report tổng hợp, mỗi module một sheet, Evidence; cột kết quả theo web / mobile / api; công thức ID kèm giá trị sẵn, danh sách chọn Pass/Fail/Untest/N/A, Priority 1-3)
- ctt testcase-read dựng lại spec từ file đã review, giữ nguyên comment
- ctt testcase-env đọc môi trường / tài khoản test từ policy riêng của máy (không ship giá trị nào)
- devtest.pack dùng chung, công thức trả chữ ghi t="str"
- autotest: dòng case phải có Kết quả mong đợi (bỏ qua dòng Tiền điều kiện), đọc cột Priority số trần

## 0.29.1 — 2026-11-27

**Sửa 4 lỗi autotest**

- vai automation mới (agent + [roles.automation]: ghi spec / page object / flow Maestro / cấu hình bộ chạy, chạy yarn / maestro / adb; .env* và package.json phải hỏi) và autotest mở lượt ship-start --cwd <repo automation> để khung quyền tính repo đó là project (trước đây subagent tester bị chặn ghi)
- từ khoá phân loại khớp trọn từ ("rung" không còn khớp "trung tâm")
- case chưa chạy ghi Untest / Pending trước N/A
- mã case toàn số hoặc quá ngắn chỉ ghép khi nằm trong [ ] hoặc sau @, ghép được tên file flow "Login_05.yaml"

## 0.29.0 — 2026-11-27

**/token-tools:autotest**

- file test case → script tự động → chạy → ghi kết quả: đọc .xlsx/.csv/.md bất kỳ (tự dò tiêu đề gộp nhiều tầng, cột kết quả theo vòng / Android / iOS / Web, dòng mục, danh sách chọn), gợi ý auto / cần dữ liệu / test tay
- preflight repo (Playwright / Maestro / Appium / Postman), máy (node, java, adb, thiết bị) và phiếu xin thông tin cho dev/PM
- sinh script theo module với [mã case] trong tên test, tự sửa lỗi script nhưng giữ lỗi app
- ctt autotest-collect gom JUnit, autotest-result ghi Pass/Fail/Untest + Tester + Date + ghi chú vào bản sao .xlsx (giữ ô công thức, bật tính lại)
- [autotest] trong policy
- autotest.md — sửa mô tả devtest (sinh file Dev test + Smoke test bàn giao QC, không phải bộ test case)
- README + mô tả lệnh devtest — devtest sinh file Dev test + Smoke test bàn giao QC, không phải bộ test case
- ví dụ trung tính trong autotest.md và test (bỏ mã case lấy từ file mẫu, dùng example.com)

## 0.28.0 — 2026-11-26

**/token-tools:devtest**

- xong task xuất file .xlsx dev test bàn giao QC theo mẫu nhóm: sheet Web/APP (12 cột Module → Test (MT dev-staging), gộp ô theo module/nhóm/màn), sheet Smoke test (mục 2.2.x, case P0/P1, R1 chọn OK/NOK/PENDING/N/A, bảng đếm Round 1 bằng công thức)
- case viết từ diff/log của nhánh
- ctt devtest ghi xlsx không cần thư viện ngoài
- [devtest] tester/out_dir
- ship gọi ở bước Giao khi có sửa giao diện

## 0.27.0 — 2026-11-20

**Race trong ship**

- bước ghi code (subagent developer / debugger) chạy dạng /token-tools:race khi bảng chia việc đánh dấu race: true hoặc sau lần lỗi đầu (nấc vừa chạy vs nấc kế của [escalation])
- race-start --ship/--step gắn cuộc đua vào lần thử của bước, tree bẩn thì chạy 1 agent
- ship tự chọn bản đề xuất, race-apply áp bản thắng chưa commit
- [workflow] race_steps / race_on_failure
- khung ghi bước đang đua, không nhắc chọn bản thắng

## 0.26.4 — 2026-11-20

**Lý do no-surface dễ hiểu**

- app này chưa nhận thông báo từ mod (app desktop hiện tại, kể cả khi bật Remote Control)
- README ghi rõ chỉ terminal iTerm2 / kitty / Ghostty báo được

## 0.26.3 — 2026-11-20

**Gộp bản sửa 0.23.1**

- khung đọc lại hồ sơ quyền mỗi phút

## 0.26.2 — 2026-11-20

**Ctt delegation thêm cột điều phối**

- lời giao việc + tin nhắn gửi agent (output model chính, ghi cache, đọc lại) và các lượt phiên chính do thông báo agent xong đánh thức
- tính vào phía đã giao và vào bảng hòa vốn

## 0.26.1 — 2026-11-20

**Bậc giá prompt dài cho Haiku 5.5**

- pricing: bậc giá prompt dài (long_above / long_input / long_output) — Haiku 5.5 prompt > 100K token tính $0,50 / $2,50, cache theo cùng tỉ lệ; áp cho báo cáo, delegation và hook cảnh báo cache; bỏ assumed ở Haiku 5.5 (đã đối chiếu)

## 0.26.0 — 2026-11-20

**Thông báo từ Phòng điều hành ($.ui.notify)**

- mặc định chỉ báo việc app không tự báo: ngân sách agent/phiếu qua 80%/100%, bước ship treo, hết thang nâng model
- nhóm chặn/hỏi/duyệt, race chờ chọn, MCP cần đăng nhập mặc định tắt (bật lại trong ô Thông báo)
- key ổn định theo run/phiếu/sự kiện, thu hồi khi xong, cùng key 10 phút một lần, tối đa 6/10 phút (thừa thì gửi sau), chờ 60 s kèm untilBack
- vẫn chạy khi khung đóng (đọc lại 60 s/lần chỉ khi bật)
- cài đặt trong $.store, đọc lỗi thì không gửi và không ghi đè
- ctt: add --version option

## 0.25.0 — 2026-11-19

**/token-tools:race**

- đua nhiều agent: cùng một việc giao 2–3 subagent khác model/effort, mỗi agent một worktree, chạy song song
- tester chạy test từng worktree, reviewer chấm mù (chỉ nhận diff, nhãn xáo)
- ctt race-report bảng Test / Điểm / Diff / Token / $ và bản đề xuất (điểm cao nhất, hoà trong tie_points thì bản rẻ hơn, test lỗi −3)
- bạn chọn bản thắng, merge khi đồng ý
- ctt race-stats tỉ lệ thắng và $ trung vị theo model·effort
- khối Race trên Phòng điều hành (chi phí khi đang đua, nhắc chọn bản thắng)
- race-start từ chối khi tree bẩn
- [race] trong policy

## 0.24.0 — 2026-11-19

**Mục MCP trên Phòng điều hành**

- từng MCP server của phiên (nguồn, trạng thái đã nối / cần đăng nhập / đã cấu hình / chưa duyệt / tắt, token schema trong context, lần gọi, lỗi, token kết quả, lần gọi theo tool), server cần đăng nhập nổi lên Cần chú ý
- ctt mcp đọc ~/.claude.json, .mcp.json, plugin đã cài, mcp-needs-auth-cache.json và transcript
- chỉ hiển thị, không tự nối server

## 0.23.1 — 2026-11-18

**Khung đọc lại hồ sơ quyền mỗi phút**

## 0.23.0 — 2026-11-18

**[auto_mode] ask = "deny"**

- ở chế độ Auto, chỗ lẽ ra hỏi thì chặn

## 0.22.2 — 2026-11-18

**Đọc được transcript ở đường dẫn dài hơn 260 ký tự trên Windows**

## 0.22.1 — 2026-11-18

**Phiếu gắn đúng phiên khi làm ở thư mục khác, ship-resume in tên file**

## 0.22.0 — 2026-11-18

**Review ngoài (ship-review) và ghi chú khi nào dùng cho từng vai**

## 0.21.0 — 2026-11-18

**Cổng quyết định**

- câu hỏi vướng một bước, các bước khác chạy tiếp

## 0.20.0 — 2026-11-18

**Nâng model khi bước lỗi, báo bước treo, quyền tool MCP theo vai**

## 0.19.0 — 2026-11-18

**Ship chạy chắc hơn**

- mã lần thử, bước chờ nhau, ship-next, ship-resume

## 0.18.1 — 2026-11-12

**Plugin Claude Code đo token/chi phí, Phòng điều hành, agent theo vai, cây phiên, /token-tools:ship và báo cáo ship**

## Trước 0.18.1

Lịch sử git của repo này bắt đầu từ 0.18.1. Những gì các bản trước đó đưa vào (quyền theo vai 0.8.0, khung vẽ bằng phần tử gốc 0.9.0, sửa quyền trên khung 0.10.0, `ctt delegation` 0.11.0, gợi ý giao việc 0.12.0, ngân sách từng agent 0.13.0, nhiều phiên 0.14.0, bộ agent theo vai 0.15.0, cây phiên 0.16.0) được mô tả kèm số phiên bản trong [docs/tinh-nang.md](docs/tinh-nang.md).
