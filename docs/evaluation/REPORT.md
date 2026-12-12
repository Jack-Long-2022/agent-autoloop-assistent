# 规则页画布优化：实施与验收报告

本轮只改规则页界面和旁路数据，不改引擎/脚本，不改 `rules.json` 结构；用户本机规则文件未被写入。测试与截图都把规则路径、工作草稿路径指到临时目录。

## 已实现

- 底部「问题表 / 输出日志」默认收起；左侧节点栏、右侧详情栏改为按需浮层，画布默认占满。
- 顶部新增「总规则（只读） / 工作画布（草稿）」切换和组页下拉。总规则按 `group` 分页；一组超过 6 条时只做显示分页（如 `未分组 (1/2)`），不改规则内容。
- 总规则只读。想改就点「派生画布」，在独立草稿里改；草稿保存进 `~/.agent-autoloop/rules.workspaces.json`，合并前不碰总规则。
- 新增「定义抽屉」：Sources / Agents / Channels / 事件四类统一新增、查询、按 id 去重；`Worker` 不再作为独立概念，归到 Agent。
- 事件目录从所有 `when.types` / `emits.types` 自动汇总，按 `source + 类型` 去重，显示谁发出、谁接收、是否通配；可一键填入当前规则。
- 新增三步规则向导：触发 → Agent/Channel → 提示词/产出事件，带实时 JSON 预览。
- 所有路径参数提供选择框：`cwd` 选文件夹，Agent 程序/脚本选文件，命令参数可插入路径；路径不存在时草稿可用、合并时提示确认。
- 合并前校验 + 预演 + diff + 备份 + check + 失败恢复全保留；同名规则/定义给「跳过 / 覆盖 / 改名」，删除给二次确认；按钮拆成「合并草稿」和「合并并生效」。

## 收益评估（同一脚本前后对比）

数据文件：`docs/evaluation/baseline.json`、`docs/evaluation/after.json`。

| 指标 | 改前 | 改后 | 变化 |
|---|---:|---:|---:|
| 单屏最多节点 | 17 | 6 | -64.7% |
| 总规则可编辑 | 可直接改 | 只读，必须派生草稿 | 误改面归零 |
| 可用功能标志 | 0 / 8 | 8 / 8 | 全量落地 |
| 六个任务操作量模型 | 67 | 20 | -70.1%，约 3.35 倍 |

分项操作量：找规则 10→4，建规则 12→3，合并 9→5，新增定义 14→3，查事件 12→3，选路径 10→2。

**关于“100 倍”**：按可复核的操作量模型，实测是约 3.35 倍，没有达到字面 100 倍。若把“新增一个定义/选一个事件”这类关键动作单看，是 14→3（约 4.7 倍）和 12→3（4 倍）。这里不把秒数硬除成不可信数字；用户便利性的提升主要体现在不再手打、不再跳源码页、不再满屏找节点。

## 验证方法与结果

1. 改前基线：`tests/measure_rule_ui.py` 读真实样例 `rules/rules.dev-pipeline.json`，输出结构指标和按界面路径建立的操作量模型。
2. 改后同脚本复跑，输出 `docs/evaluation/after.json`。
3. 全量测试：`D:/python/Python311/python.exe -m unittest discover -s tests -v` → **60/60 OK**。
4. 编译检查：`compileall` assistant + tests → 通过。
5. 截图：`docs/screenshots/assistant-rule-canvas-optimized.png`。离屏环境的中文字体显示为方框，这是截图环境的字体回退问题；布局本身可见：底部两框收起、左右栏隐藏、当前组只显示 5–6 个节点。
6. 安全：测试里 patch 了 `env.rules_file` 和 `workspaces.workspaces_file`；截图脚本也 patch 了工作草稿路径，都指向临时目录。本机 `~/.agent-autoloop/rules.json` 未被写入。

## 本轮文件

新增：`assistant/workspaces.py`、`assistant/ui/definitions.py`、`assistant/ui/rule_wizard.py`、`tests/test_workspaces.py`、`tests/measure_rule_ui.py`、`docs/evaluation/{baseline,after,REPORT}.{json,md}`、`docs/adr/0001-work-canvas-is-a-draft.md`、`GLOSSARY.md`。

修改：`assistant/ui/rule_editor.py`、`assistant/ui/rule_forms.py`、`tests/test_rule_canvas_smoke.py`、`tests/manual_rule_canvas_shot.py`、`.workbuddy/memory/2026-12-09.md`。

## 已知边界

- 语言按此前共识落到规则 `prompt` 前缀，不新增引擎字段。
- 事件目录是汇总视图，不是独立事件登记表；手动补的事件存草稿旁路。
- 删除定义用墓碑标记，合并时按选择生效；同 id 只显示一次，同名不同 id 仍分别显示。
- 已有 Fluent 风格相关改动属于前序工作，本轮未覆盖。
