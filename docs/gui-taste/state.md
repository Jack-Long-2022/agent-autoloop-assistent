# GUI 审美状态（pyside6-taste）

## 风格 brief（2026-12-07 转向 Fluent 现代风，已签字）

- **当前基准**：Fluent 现代风。形态由 `qfluentwidgets`（PySide6-Fluent-Widgets 1.11.3）提供，语义色由 `theme.qss` + token 提供。
- **结构**：顶部 `Pivot` 图标导航 + 圆角折叠区块 + 圆角表格 / 卡片 + 底部状态栏。
- **形态**：圆角卡片（8px）、按钮带 `FluentIcon`、主按钮 `PrimaryPushButton` 蓝色、表格斑马纹、hover 动效。
- **语义色**：绿=完成、红=失败、灰=等待；统计数字蓝/橙/绿；终端输出白底细框不用纯黑。
- **许可**：GPLv3，内部使用免费；对外分发需换 MIT 的 FluentQt 或买 Pro 授权。
- **版本**：实测 PySide6 6.12.1 正常（官方对 6.10+ 的样式警告未触发）。

> 历史：原基准为 CANoe 工业风（直角/灰底/禁圆角/禁渐变）。2026-12-07 用户看过真实工程界面后指出「颜色灰、区域小、没科技范儿」，并在样板对比后明确选择「转 Fluent 现代风」。CANoe 条款中与圆角/阴影/图标/密度冲突的部分已作废；三条硬规则（折叠 / 日志四按钮 / 状态红绿灰）与「终端不用纯黑」继续有效。

## 本轮变更（2026-12-07）
| 文件 | 变更 |
|---|---|
| `theme.qss` | 新增，由 token 生成，40 条规则 |
| `main.py` | 移除内联 stylesheet，改为加载 theme.qss；主窗口 `setObjectName("app")` |
| `assistant/ui/dashboard.py` | 卡片改为 `role=tile/number/big/secondary`，去掉硬编码色值与字号 |
| `assistant/ui/desk.py` | 去掉 `DARK` 常量；终端输出改 `role=terminal`（白底细框），输入框 `role=mono` |
| `assistant/ui/inbox.py` | 卡片改 `role=card/card-answered`；去掉 `#888` 内联色 |
| `assistant/ui/rules.py` | 编辑器改 `role=mono`，去掉内联字号 |
| `tests/manual_*.py` | 三个手动脚本改为加载 theme.qss |
| `assistant/ui/collapsible.py` | 新增通用折叠区块（标题条 + ▾/▸ + 展开吃满剩余空间） |
| `assistant/ui/dashboard.py` | 规则 / 最近轮次 / 谁在线三块接入折叠 |
| `assistant/ui/desk.py` | 试命令 / 命令手册两块接入折叠 |
| `assistant/ui/setup.py` | 本机体检 / 操作记录两块接入折叠 |
| `theme.qss` | 新增 `QPushButton[role=section]` 灰底加粗左对齐标题条（41 条规则） |
| `theme.json` | 新增 `accent.metric`、`panel.header` token 与 6 条状态色规则 |
| `assistant/ui/dashboard.py` | 统计数字按语义分蓝 / 橙 / 绿（tone 参数 + role） |
| `assistant/ui/setup.py` | 体检 OK / 缺 改为带 role 的 QLabel，绿字 / 红字 |
| `theme.qss` | 47 条规则；标题条浅蓝底 + 左侧蓝条；卡片左侧蓝条 |
| `references/RULES.md` | Skill 内新增固定位置的三条硬规则（折叠 / 日志四按钮 / 状态红绿灰） |
| `assistant/ui/log_panel.py` | 新增通用日志面板，自带四个操作按钮 |
| `dashboard.py` / `desk.py` / `setup.py` | 三处日志区接入 LogPanel；轮次状态列改红绿灰徽章；时间线弹窗也用 LogPanel |
| `theme.qss` | 48 条规则，新增 `QLabel[role=idle]` 灰态 |

## 验收
- `audit.py`：`AUDIT: PASS (0 failures)`（原先 12 处硬编码）
- 单测：`python -m unittest discover -s tests -v` → 10/10 OK
- 截图：`shots/current/`（改前）与 `shots/after/`（改后），各 7 张
- 截图环境：`D:\python\Python311\python.exe`，PySide6 6.12.1，原生平台 + `WA_DontShowOnScreen`
- 折叠轮（2026-12-07）：编译 OK；41 条规则；`AUDIT: PASS (0 failures)`；单测 10/10 OK；截图 `shots/foldable/` 8 张，其中 `tab0-折叠态.png` 显示收起两块后「最近轮次」由约 5 行涨到 16 行。
- 配色轮（2026-12-07）：用户三选一选「浅色加状态色」；47 条规则；`AUDIT: PASS (0 failures)`；单测 10/10 OK；截图 `shots/colored/` 8 张。底色仍灰白，颜色只做语义点缀。
- 规则轮（2026-12-07）：三条硬规则固化到 `RULES.md`；48 条规则；`AUDIT: PASS (0 failures)`；单测 10/10 OK；截图 `shots/rules/` 8 张。命令台四按钮整排显示；轮次状态 done 绿、nothing 灰，当前数据无失败轮次故红色未出现。
- **Fluent 转向轮（2026-12-07）**：用户三选一选「转 Fluent 现代风」。工程接入 `PySide6-Fluent-Widgets` 1.11.3；`main.py` 加 `setTheme(Theme.LIGHT)` 且先于 QSS；`main_window.py` 用 `TabStrip`（Pivot + QStackedWidget，保留 QTabWidget 接口）；全部页签的按钮/输入框/表格/列表换 Fluent 控件，日志区与状态徽章保持原生以保留 QSS 语义色；`Collapsible` / `LogPanel` 换 Fluent 按钮。48 条规则；`AUDIT: PASS (0 failures)`；单测 10/10 OK；截图 `shots/fluent/` 8 张。踩坑记录：`TableWidget()` 不接受行列数、`LineEdit(text)` 不接受位置文本、按钮签名是 `(icon, text)`、Pivot 的 `currentItemChanged` 可能传字符串或 PivotItem、指示条动画约 1 秒（截图延迟需 ≥1200ms）。

## 已确认（2026-12-07 用户签字，不再重复询问）
- [x] 卡片从浅灰圆角改为白底直角 → 接受，固化为基准（2px 视觉直角）。
- [x] 命令台终端从纯黑改为白底细框 → 接受，固化为基准。
- [x] 12px 基准字号 → 接受，不偏小；后续不得为「好看」自行调大。

## 确认 / 纠正回写记录
日期 | 用户原话 | 落到哪个文件 | 对应 token/规则 ID
---|---|---|---
2026-12-07 | 「这三点全部接受」（卡片白底直角 / 终端白底 / 12px 字号） | `~/.workbuddy/skills/pyside6-taste/references/TASTE.md` 第 7 条、第 2 条；`references/DESIGN.md` 第 3/4/5 节；`tokens/theme.json` meta.confirmed_decisions | `color.surface`、`geometry.radius.sm`、`typography.size.ui`、`typography.size.md`
2026-12-07 | 「大块的区域要增加折叠开关……能把其他区域折叠，这样能够有更大的空间观察某个区域」 | `assistant/ui/collapsible.py`（新增）；`dashboard.py`/`desk.py`/`setup.py`；`references/TASTE.md` 第 8 条；`references/DESIGN.md` 第 1/3/5 节 | `QPushButton[role="section"]`、layout stretch=1
2026-12-07 | 「浅色加状态色」（三选一） | `references/TASTE.md` 第 3 条；`references/DESIGN.md` 第 2/3/5 节；`tokens/theme.json` meta.confirmed_decisions | `color.accent.metric`、`color.panel.header`、`role=number-success/warn`、`role=ok/bad`
2026-12-07 | 「记住几个GUI规则，把规则在一个技能的固定的位置维护起来：1 区域要能折叠；2 凡日志显示都要配按钮（清空/复制/保存/转Agent分析）；3 凡状态类要有红绿灰视觉显示」 | `references/RULES.md`（新建，固定位置）；`SKILL.md` 必读清单 + 回写流程；`references/DESIGN.md` 第 1/3/5 节；`assistant/ui/log_panel.py` | `role=ok` / `role=bad` / `role=idle`、`LogPanel`、`Collapsible`
2026-12-07 | 「主要原因可能是这些控件没有使用风格比较现代的风格的那种控件……请你搜索一下有没有比较现代化的那些控件可以使用」→ 三选一明确选「转 Fluent 现代风」 | `references/TASTE.md`（整体重写为 Fluent 基准）；`references/DESIGN.md`（整体重写）；`tokens/theme.json`（meta + color + geometry）；`scripts/audit.py`（radius 阈值 12px）；工程全部 `assistant/ui/*.py` + `main.py` + `requirements.txt` | `qfluentwidgets`、`setTheme(Theme.LIGHT)`、`TabStrip`、48 条 QSS 规则
2026-12-10 | 「显示总规则是只读，我觉得这个总规则可以被编辑，可以被另存，要增加另存的开关；每一个节点块双击都可以点开查看/修改配置并保存」 | `assistant/ui/rule_editor.py`（去掉 `_guard_readonly`、下拉与状态文案改「总规则（可编辑）」、新增另存开关与 `save_as`）、`assistant/ui/rule_canvas.py`（节点 tooltip 提示双击）、`docs/adr/0001-work-canvas-is-a-draft.md`（修订）、`tests/test_rule_canvas_smoke.py`（4 条新用例） | 另存开关 = 可勾选 `PushButton`，激活时两个保存按钮文案切「另存副本」；节点双击 → `editRequested` → `RuleDialog`（含 JSON 预览与「保存节点」）
2026-12-12 | 「紧凑一些，然后留出更多的操作空间」 | `theme.qss`、`assistant/ui/` | Fluent 控件统一到 12px 基准字号。普通按钮约 31px，常规表格行高 28px。缩减控件和页边距后，剩余高度优先给画布、日志、结果和列表。
