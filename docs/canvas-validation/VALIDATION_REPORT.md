# 规则画布全面验证报告（公众号文章真实场景 · 修复后复验）

日期：2026-12-10
被测：`autoloop-assistant` 的「规则编排」画布 + 新增公众号文章流水线
场景：`C:\Users\Administrator\.agent-autoloop\worker\wechat-article` 新增文章 → 识别未处理 → 调用 workbuddy → 发布公众号草稿箱 → 反馈结果
结果文件：`VALIDATION_RESULTS.json`（27 项逐案）、`E2E_RESULT.json`（真实目录探针）
执行脚本：`run_validation.py`、`e2e_probe.py`（均可重跑）

---

## 一、结论先行

1. **画布编辑器：27/27 项实测 PASS。** A 层 20 项覆盖三种模式、节点/连线、校验/预演、diff/备份/回滚、草稿合并幂等、异常输入、路径异常、暂停/轮次下钻等；此前缺失的「重试次数」列已补上并实测能看到 `attempts=2`。
2. **业务链路：7/7 项配置层 PASS。** 目录采集、稳定事件 ID、内容去重、坏格式识别、workbuddy 调用、言序发布规则、通知回执、文章级状态与失败重试均已写入真实 `rules.json` 并通过引擎 `check`。
3. **真实目录探针：PASS。** 放入 5 个测试文件（2 份同内容、1 份不同内容、2 份坏格式），采集规则发出 4 条事件；第二次扫描新增 0 条；测试文件和状态条目已清理，目录恢复为空。
4. **边界说明：** 为避免验证过程真的写入公众号，探针期间暂停了发布规则。发布规则已接好且可在真实触发时调用 `compose_article` + `publish_article`，但**本次未创建真实公众号草稿**。这一环是“配置与工具可用性验证”，不是“真实写入验证”。

---

## 二、修复了什么

| 优先级 | 原问题 | 修复动作 | 落点 |
|---|---|---|---|
| P0 | 放文件无任何反应 | 新增 `公众号文章·目录采集`：`*/1 * * * *` 定时规则 + command Agent，调 `pipeline.py collect` 扫真实目录，用回执 `events` 发 `article.new`/`article.invalid` | `tools/wechat_article/pipeline.py`、`install.py` |
| P0 | 没接公众号草稿箱 | 新增 `公众号文章·处理发布`：`wechat-article` 事件规则，to=`workbuddy`，skill=`yanxu-publisher`，提示词明确 `compose_article` → `composed` → `publish_article` → `published` | 同上 |
| P1 | 无文章级去重/状态 | 状态文件 `~/.agent-autoloop/worker/wechat-article.state.json`；按正文 SHA-256 生成稳定 `article_id`；同内容多文件只算一篇；状态含 `new/publishing/composed/published/failed/invalid` | `pipeline.py` |
| P1 | 无发布结果反馈 | 发布规则 `tell=always`；提示词要求回执 `notice`（含标题、账号、`info_id`、`media_id`）并发出 `article.published`/`article.failed` 事件 | `rules.json` 发布规则 |
| P2 | 看轮次不显示 attempts | `RunsDialog` 增加「重试」列，取 `run.attempts`，实测显示 2 | `assistant/ui/rule_editor.py` |
| P2 | 默认 `python` 跑基线失败 | `run_baseline.py` 预检 PySide6/qfluentwidgets，缺依赖时直接提示 `D:/python/Python311/python.exe`；并把单测输出落临时文件，避开 Qt 在管道末端退出的崩溃码 | `tests/run_baseline.py` |
| P3 | 基线文档过时 | 85 → **108**（新增 `test_inbox` 7 项、`test_wechat_pipeline` 7 项、画布 12→16） | `docs/TEST_BASELINE.md` |

真实配置已备份：`rules.json.bak-assistant-20261210-220708`（在 `~/.agent-autoloop/`）。写入前后均跑 `agent-autoloop check`，均通过。中台 `/v1/state` 已列出两条新规则、`wechat-article` 来源和采集 cron 的下一次触发时间，实测无需重启即生效。

---

## 三、A 层：画布功能 20/20 PASS

| ID | 场景 | 关键实际表现 | 状态 |
|---|---|---|---|
| A01 | 三模式与只读 | 三模式；总规则只读；状态显示已生效 | PASS |
| A02 | 正常建模 | 草稿可改；`to=workbuddy`；`cwd` 指向真实目录；types=`article.new` | PASS |
| A03 | 规则校验 | 0 error，1 warn（发出的事件暂无人接） | PASS |
| A04 | 事件链预演 | 命中 2 跳：识别 → 发布 | PASS |
| A05 | 多文件并发 | `parallel=3`、`group` 生效，2 条规则并存，0 error | PASS |
| A06 | 重复保存 | 草稿数仍为 1 | PASS |
| A07 | 合并幂等 | 第二次新增 0、跳过 1 | PASS |
| A08 | 坏 JSON | 标出第 2 行，拒绝应用 | PASS |
| A09 | 坏字段拦截 | 不弹 diff、文件未改 | PASS |
| A10/A11 | 路径异常/正常 | 不存在的 cwd 告警；真实目录无告警 | PASS |
| A12 | 文件缺失 | 提示“读不到”，降级为 0 节点，不崩 | PASS |
| A13 | 失败重试可见 | 表格单元格：`41 / failed / 2 / … / 连接超时` | PASS |
| A14 | 暂停下发 | 正确发 pause 与原因 | PASS |
| A15 | 备份与待生效 | 生成备份并标记待重启 | PASS |
| A16 | 合并冲突 | skip/overwrite 生效 | PASS |
| A17 | tell 反馈 | `tell=always` 写入规则 | PASS |
| A18 | 坐标隔离 | sidecar 存在，rules.json 不含坐标 | PASS |
| A19 | 来源登记 | `wechat-article` 可选并可合并 | PASS |
| A20 | 看板下钻 | `MainWindow.focus_rule` 存在 | PASS |

---

## 四、B 层：业务链路 7/7 PASS（配置层）

| ID | 场景 | 关键实际表现 | 状态 |
|---|---|---|---|
| B01 | 目录监控 | 采集规则存在，cron=`*/1 * * * *`，命令指向真实目录，来源已登记 | PASS |
| B02 | 新增识别与去重 | `emits=[article.new, article.invalid]`；采集脚本与状态文件存在；按 SHA-256 去重 | PASS |
| B03 | 调用 workbuddy | `agents.workbuddy` 为 command 型 | PASS |
| B04 | 发布草稿箱 | 发布规则含 `skill=yanxu-publisher`，回执事件含 `article.published/failed`；画布可导入模板已生成 | PASS |
| B05 | 发布反馈 | `tell=always`，提示词含 `notice` 与 `info_id` | PASS |
| B06 | 失败重试 | 文章级 `RETRY_SECONDS=300`、失败后换 `-rN` 事件 ID 重试；画布可见 attempts | PASS |
| B07 | 状态与幂等 | 状态文件与 `claim/composed/published` 幂等更新；中台按 source+id 去重 | PASS |

---

## 五、真实目录端到端探针

执行 `D:/python/Python311/python.exe docs/canvas-validation/e2e_probe.py`：

- 探针期间暂停发布规则，避免创建真实公众号草稿；结束后已恢复。
- 放入 5 个文件：`valid_a.md`、`valid_copy.md`（同内容）、`valid_b.md`、`bad.md`（二进制）、`short.md`（过短）。
- 采集规则立即运行：扫描 5 个文件，发出 **4 条事件**；两条 `article.new`、两条 `article.invalid`，同内容副本未重复发。
- 第二次扫描：新增 **0 条**。
- 中台 `seq` 增长，采集轮次 824/825 均 `done`；状态文件 4 条测试记录，状态为 `new`/`invalid`。
- 测试文件已全部删除，状态条目已清理，目录恢复为空；发布规则已恢复。

---

## 六、质量基线

`D:/python/Python311/python.exe tests/run_baseline.py` → **108/108 通过**。

新增测试：`test_wechat_pipeline.py`（7 项：采集去重、坏格式、失败重试、发布状态幂等、blocks 转换、缺目录、坏状态恢复）；画布新增 `attempts` 列测试 1 项；收件箱 7 项纳入基线。

---

## 七、复现与回归

```bash
cd C:/Users/Administrator/Desktop/学习/agent_autoloop/autoloop-assistant

# 1) 27 项画布 + 业务配置验证（不写真实 rules.json）
D:/python/Python311/python.exe docs/canvas-validation/run_validation.py

# 2) 真实目录探针（会暂停/恢复发布规则，不建真实草稿）
D:/python/Python311/python.exe docs/canvas-validation/e2e_probe.py

# 3) 质量基线
D:/python/Python311/python.exe tests/run_baseline.py

# 4) 重新安装/更新规则（备份 + check + 回滚）
D:/python/Python311/python.exe tools/wechat_article/install.py --apply

# 5) 导出可导入画布的规则模板
D:/python/Python311/python.exe tools/wechat_article/install.py --template tools/wechat_article/rules.wechat-article.json
```

---

## 八、改动文件清单

**新增**
- `tools/wechat_article/pipeline.py`：采集、状态、blocks 转换、幂等状态更新
- `tools/wechat_article/install.py`：安全写入真实 rules.json + 导出画布模板
- `tools/wechat_article/rules.wechat-article.json`：可导入画布的规则模板
- `tests/test_wechat_pipeline.py`：7 项流水线单测
- `docs/canvas-validation/e2e_probe.py`、`E2E_RESULT.json`：真实目录探针与证据

**修改**
- `assistant/ui/rule_editor.py`：轮次表增加「重试」列
- `tests/test_rule_canvas_smoke.py`：新增 attempts 列测试
- `tests/run_baseline.py`：依赖预检 + Qt 退出码兜底
- `docs/TEST_BASELINE.md`：基线更新为 108
- `docs/canvas-validation/run_validation.py`：B 层检查改为核对真实实现；A13 核对重试列
- `docs/canvas-validation/VALIDATION_RESULTS.json`：27/27 PASS

**真实配置**
- `~/.agent-autoloop/rules.json`：新增来源 `wechat-article`、Agent `wechat-collector`、两条规则；备份 `rules.json.bak-assistant-20261210-220708`
- `~/.agent-autoloop/worker/wechat-article.state.json`：文章级状态文件（测试数据已清理）

**未做**：没有创建真实公众号草稿，没有调用 `publish_article` 写外部系统。需要真实发布验收时，可运行一次采集后让发布规则正常处理，并用返回的 `info_id`/`media_id` 核对草稿箱。
