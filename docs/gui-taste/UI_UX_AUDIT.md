# GUI 系统分析与优化方案（ui-ux-pro-max）

日期：2026-12-11
对象：`autoloop-assistant` 桌面图形操作台（PySide6 6.12.1 + qfluentwidgets 1.11.3，7 个视图）
口径：以仓库当前代码、`theme.qss`、`docs/canvas-validation/` 截图为「当前 GUI」；不改动用户 2026-12-07 已签字的 Fluent 现代风基准、12px 基准字号、白底终端、三条硬规则。

---

## 结论先行

界面整体是**合格的密集信息桌面台**，不是需要重做的界面：配色、语义色、折叠、日志四按钮、状态红绿灰都有契约，主文字对比度 14.85:1，5 个 KPI 卡片和 3 块折叠表的信息密度合理。

真正的短板集中在**后加的复杂视图绕开了已有契约**，以及**三个可实测的可用性缺口**：

1. 风格审计从 `PASS (0 failures)` 退化到 `FAIL (27 failures)`——27 行硬编码色值集中在规则画布/源码编辑器/图模型；
2. 状态栏连接状态只用文字，漏掉了用户自己定的「状态红绿灰」硬规则；
3. 焦点态在原生输入/表格控件上不可见，且 Qt QSS 根本不支持 `:focus` 伪状态（实测证实）。

批次 1 的样式契约、状态色、焦点态、图标语义，以及批次 2 的色板收回、工具栏收敛、防重复提交、最小窗口尺寸，**全部已改完并验收**（见第四节）。批次 3 只剩 3 个观察项，不需要现在动。

---

## 一、怎么查的（可复现）

| 手段 | 具体动作 |
|---|---|
| skill 检索 | `ui-ux-pro-max/scripts/search.py`：`--design-system` 2 次、`--domain ux` 5 组、`--domain icons` 1 组 |
| 视觉实证 | 逐张看 `docs/screenshots/assistant-tab0-看板.png`、`docs/canvas-validation/rule-master-edit.png`、`group-tabs-and-load.png` |
| 数值实证 | WCAG 相对亮度公式算 15 组前景/背景对比度 |
| 契约实证 | `pyside6-taste/scripts/audit.py --style fluent`、`render_qss.py --check` |
| 像素实证 | 离屏渲染抓 `QLabel`/`QLineEdit` 像素，统计边框与文字主色 |
| 回归实证 | `tests/run_baseline.py`、`compileall` |

skill 检索命中的规则（作为下面体检表的判据）：`Focus States`、`Loading Buttons / Loading States / Loading Indicators`、`Error Placement`、`Color Only`、`Color Contrast`、`Target Size (Minimum)`、`Touch Spacing`、`Deep Linking`、`Back Button`、`icon-context-accessibility`、Pre-Delivery Checklist。

---

## 二、按 10 类规则逐项体检

下表是**优化前的体检快照**（判据与证据保留，便于回查）；不通过项的修复结果与验收见第四节。

| 优先级 | 类别 | 结果 | 依据 |
|---|---|---|---|
| 1 | 可访问性 | **不通过** | 主文字 14.85:1、次要 6.22:1 达标；但 `role=hint` 10px 小字在 app 底色上仅 **4.46:1**（差 0.04）；48 条 QSS 无任何焦点态；全项目 0 处 `setAccessibleName` / `setTabOrder` |
| 2 | 触摸与交互 | 部分 | 按钮 32px、工具按钮 24px、行高 28px 满足 WCAG 24px 下限与桌面密度；`bar2` 按钮间距靠 layout 默认 6px 左右，低于 8px 建议 |
| 3 | 性能 | 通过 | 桌面端无 CLS/图片懒加载问题；SSE 用 800ms 防抖重拉全量 state，不逐条刷控件 |
| 4 | 风格选择 | **不通过** | Fluent 形态一致、SVG 图标无 emoji；但 27 行画布/源码色值不走 token；「密钥」与「设置」都用了 `FluentIcon.SETTING`，图标语义重复 |
| 5 | 布局与响应式 | 部分 | `resize(1150,760)` 无 `setMinimumSize`；两行工具栏共 21 个控件，窄窗口只会挤压不会重排 |
| 6 | 字号与色彩 | 通过（有取舍） | 12px 基准已签字不改；语义色 token 化；`role=number-warn` #C28500 对白 3.16:1，仅够大字（20px）阈值，属边缘；禁用字 #B0B0B0 对 #EDEDED 1.85:1（WCAG 对 disabled 豁免） |
| 7 | 动画 | 通过 | Fluent 控件自带过渡；无自定义动画，无 reduced-motion 冲突 |
| 8 | 表单与反馈 | **不通过** | 收件箱 `error_label` 就近显示错误、有 helper tooltip，做得好；但 `in_background()` 起的后台任务无 busy 反馈，「跑一轮」「保存并生效」等按钮点击后不禁用，可重复提交 |
| 9 | 导航 | 通过（有取舍） | Pivot 7 项平铺、看板/轮次可下钻规则节点（`focus_rule`）；桌面工具无 URL，Deep Linking 不适用；无返回栈，但下钻后靠 Pivot 可回 |
| 10 | 图表与数据 | 通过 | 状态列是「文字 + 颜色」双通道（`done`/`failed` + `role=ok/bad/idle`），KPI 数字都带文字 caption，未发现只靠颜色传达的情况 |

**注意**：`Color Only` 这条本体是合规的，唯一缺口是状态栏连接态没上语义色（下面 P0-2）。

---

## 三、根因：三个被实测复现的缺陷

### 根因 1：token 契约在后续功能迭代中回归
`audit.py` 实测 `AUDIT: FAIL (27 failures)`，全部是 `HARDCODE_COLOR`：
`assistant/rule_graph.py:25-27`（3 行）、`assistant/ui/rule_canvas.py`（13 行）、`assistant/ui/rule_editor.py`（11 行），共 31 处色值出现。

这些正是 12-09～12-10 新增的画布、源码编辑器、JSON 着色、行号、错误行高亮。它们直接写 `QColor("#...")`，没走 `tokens/fluent.json → render_qss.py`。后果不是「不好看」，而是：换主题/深色时画布不跟随，且风格审计这条自动化防线已经红了。`render_qss.py` 开头那句 "Never write literal colour values in widget code" 被绕过了。

### 根因 2：审计口径漏测真实背景，掩盖了对比度问题
`audit.py` 的 `CONTRAST_MUTED` 只测 `#707070 on #FFFFFF` = 4.95（PASS）。但 `role=hint` 和 `role=idle` 实际大量坐在 app 底色 `#F3F3F3` 上，真值是 **4.46**（不达 4.5）；`role=idle` 在 `#EDEDED` 上是 4.23。审计测错了背景，所以一直报 PASS。这是「工具说没问题、眼睛看着发灰」的根因。

### 根因 3：Qt QSS 不支持 `:focus` 伪状态
第一次修焦点时按 Web 习惯写了 `QLineEdit:focus { border: ... }`，离屏抓像素实测：聚焦前后边框都是 `#E0E0E0`（224,224,224），`:focus` 完全没生效。Qt 的 QSS 伪状态表里没有 `:focus`。正确路径是「应用级事件过滤器把 FocusIn/FocusOut 写成动态属性 + QSS 属性选择器 + repolish」（已按此实现并复验）。

---

## 四、优化方案

### 批次 1：已落地，不用你动手

| 问题 | 改法 | 落点 |
|---|---|---|
| 状态栏连接态只有文字 | 新增 `_set_role()`，连接中=灰 `idle`、已连接=绿 `ok`、连不上/缺 owner=红 `bad`，文字照旧保留 | `assistant/ui/main_window.py` |
| 10px hint 4.46:1 | hint 改用 `text.secondary`（6.22:1）；`text.muted` 从 `#707070` 调深到 `#666666`（app 底色 5.17:1、禁用底 4.9:1） | `tokens/fluent.json` → `theme.qss` |
| 无焦点态 | 新增 `FocusIndicator` 应用级事件过滤器 + `[focused="true"]` 属性选择器，聚焦时边框转 `#0067C0` | `main.py`、`tokens/fluent.json` |
| 审计口径漏洞 | 补 `CONTRAST_SECONDARY_ON_APP` / `CONTRAST_MUTED_ON_APP` / `CONTRAST_MUTED_ON_DISABLED` 三条检查 | `pyside6-taste/scripts/audit.py` |
| 图标语义重复 | 「密钥」改 `FluentIcon.CERTIFICATE`，「设置」保留 `SETTING` | `assistant/ui/main_window.py` |

**验收（全部实测）**：
- 离屏像素：三个 role 文字主色分别为 rgb(14,124,58) 绿 / rgb(196,43,28) 红 / rgb(102,102,102) 灰；发 FocusIn 后输入框边框由 (224,224,224) 变 (0,103,192)，`focused=true`。
- `render_qss.py --check`：`OK: 49 component rules, 51 tokens`（原 48 条）。
- `audit.py`：5 条 CONTRAST 检查全部通过，剩余失败仅 27 条 `HARDCODE_COLOR`（即根因 1，属下一批）。
- `tests/run_baseline.py`：**127/127 通过**；`compileall` 通过。
- `theme.qss` 差异只有 4 行：两处色值、一处注释、一条新增焦点规则，未触碰 12px 基准和任何已签字条款。

### 批次 2：已落地（2026-12-11 收尾）

**A. 27 处色值收回契约，audit 回到 `PASS (0 failures)`**
新增项目自带的 `assistant/palette.json`（32 个语义键）+ `assistant/palette.py`（`value()` 纯 Python、`color()` 延迟 import Qt，模型层不被拖进 PySide6）。`rule_graph.py`(3) / `rule_canvas.py`(13) / `rule_editor.py`(11) 共 27 行全部改成 `pc("...")` / `palette_value(...)`，项目里再无 `#RRGGBB` 字面量。工具仍可整个文件夹拷走独立运行，不依赖用户级 skill 目录；`audit.py` 新增 `check_palette()` 校验色板格式。`QWidget#app` 的 QSS 语义色仍由 `fluent.json → theme.qss` 生成，两套色板职责分开。

**B. 工具栏渐进披露，主行动作 21 → 6**
`rule_editor.py`：第二行只留 `校验 / 预演 / 操作 ▾ / 另存 / 仅保存 / 保存并生效`；「操作 ▾」分两组收 9 项（草稿/定义 5 项 + 其它 4 项），`draft_actions` 保留 QAction 引用供防重复提交用。第一行把 `节点栏 / 详情 / 适合画布` 三个低频视图开关收进「视图 ▾」，腾出的宽度给组页标签；`GroupTabBar` 按 `fontMetrics` 给标签算最小宽度并加 tooltip，长组名用省略号降级而非硬裁成半截。两行 `setSpacing(8)`。验收截图：`docs/gui-taste/toolbar-after.png`。

**C. 按动作粒度补 loading 与防重复提交**
新增两处 `_guard()`（看板 / 规则页），点一下即禁用入口并切「处理中…」，完成或失败都恢复；`跑一轮 / 暂停 / 恢复 / 停 / 保存并生效 / 仅保存 / 合并草稿 / 合并并生效` 全部接入。沿用 `inbox.py:_show_pressed()` 的成熟做法，**没有**做全局 busy 计数（SSE 刷新频繁会闪烁，违反 `Loading Indicators` 规则）。

**D.** `main_window.py` 加 `setMinimumSize(960, 640)`。

**顺带修的两处不同步**：`_open_recent_menu` 还引用已移除的 `load_draft_btn`，改指向 `more_btn`；`docs/canvas-validation/run_validation.py` 的 A01 仍期望「总规则只读」（12-10 已按用户要求改为可编辑）、A16 仍用旧的 `def:agents:workbuddy` choices 键（12-10 修过键格式 bug），两处同步到当前设计后 27/27 恢复 PASS。

**批次 2 全量验收（顺序执行，避开 Qt 子进程竞争）**：

| 检查 | 结果 |
|---|---|
| `audit.py --style fluent` | `PASS (0 failures)` |
| `render_qss.py --check` | `OK: 49 component rules, 51 tokens` |
| 项目内 `#RRGGBB` 字面量 | 0 |
| 规则页主行动作数 | 6 |
| `tests/run_baseline.py` | 127/127，质量基线通过 ✅ |
| `docs/canvas-validation/run_validation.py` | 27/27 PASS |
| `compileall` | 通过 |
| 离屏截图 | `docs/gui-taste/toolbar-after.png`：两行不拥挤、画布紫/绿节点配色无回归、状态栏连接态绿字生效 |

### 批次 3：长期观察项（不必现在动）

- `role=number-warn` #C28500 对白 3.16:1，目前只用在 20px 大字（合格）；若以后用到小字，需先调深。
- 禁用字 #B0B0B0 对 #EDEDED 1.85:1，WCAG 对 disabled 元素豁免，但从「看得清为什么不能点」角度可提到 3:1。
- Fluent 按钮的焦点态由库自身提供，本次未覆盖；若要做全控件焦点审计，需另立一轮。

---

## 五、skill 推荐里没有采纳的部分（诚实说明）

`--design-system` 跑了两轮：第一轮命中 `Product Demo + Features`（营销落地页 pattern），第二轮命中 `Enterprise Gateway`（企业官网 pattern）+ `Data-Dense Dashboard`（style 命中）。**产品形态不匹配**，且返回的 teal/blue 配色、Inter/Fira Code 字体、Hero→CTA 分节结构与已签字的 Fluent 基准冲突，因此只采纳了 `Data-Dense Dashboard` 这一风格判断和 Pre-Delivery Checklist 的方向性检查，配色/字体/落地页结构一律不采纳。

`--stack` 未使用：skill 提供的 22 个栈里没有 PySide6/Qt，按「Never assume a stack」不硬套 `wpf`/`winui` 的 XAML 建议。本文的可用性判据来自 `--domain ux` / `--domain icons` 的通用规则，实现建议来自项目自身代码与 Qt 实测。

---

## 六、不动的红线

12px 基准字号、白底终端、区域可折叠、日志四按钮、状态红绿灰、Fluent 现代风、`theme.qss` 由 token 生成（不手改）——全部保持。本次改的是 token 源与生成产物，未绕过流程。

---

## 七、复现命令

```bash
cd C:/Users/Administrator/Desktop/学习/agent_autoloop/autoloop-assistant

# 契约与渲染
python C:/Users/Administrator/.workbuddy/skills/pyside6-taste/scripts/render_qss.py --style fluent --check
python C:/Users/Administrator/.workbuddy/skills/pyside6-taste/scripts/audit.py --style fluent

# 回归
D:/python/Python311/python.exe tests/run_baseline.py
D:/python/Python311/python.exe -m compileall -q assistant main.py
```

**限制**：焦点态像素验证是在 `WA_DontShowOnScreen` 下显式投递 `QFocusEvent` 完成的（该环境不激活窗口，`setFocus()` 不产生 FocusIn）；真实窗口点击会走同一条事件过滤器路径，但本次没有做真人交互验收。截图环境的中文方框是字体回退问题，非布局缺陷。
