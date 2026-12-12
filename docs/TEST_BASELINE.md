# 质量基线（测试库）

这份基线用来锁住当前已实现的功能。以后任何代码改动，只要基线全绿，就说明前面的功能没被破坏。

## 怎么跑（一条命令）

```bash
python tests/run_baseline.py
```

它做两件事：编译检查 → 全量单测。退出码 0 = 通过，非 0 = 有回归，应阻止提交/合并。

CI 已接入同一入口：`.github/workflows/tests.yml` 推送后自动跑，不再单独调 `unittest`。

环境要求：Python 3.11 + `requirements.txt`（PySide6、Fluent Widgets）。测试用离屏 Qt（`QT_QPA_PLATFORM=offscreen`），无人值守，不弹窗，不读用户真实 `rules.json`/配置，不连中台。

## 覆盖范围

| 测试模块 | 用例数 | 保护什么 |
|---|---:|---|
| `test_rule_graph.py` | 20 | 规则图解析/往返、连线推导、通配匹配、校验、cron 预演、事件链预演、diff、坐标旁路 |
| `test_rule_canvas_smoke.py` | 16 | 规则页 GUI：三模式、样例图渲染、聚焦/过滤、连线写回、表单长提示词、源码页报错行、保存全链路、检查拦截失败、备份回滚、重试次数列 |
| `test_rule_config.py` | 10 | 规则文件选择、校验、预演、导入、冲突跳过/覆盖/改名、check 失败恢复 |
| `test_cli.py` | 9 | 命令白名单、交互式禁跑、Windows/POSIX 启动参数、密钥生成、emit 预演参数 |
| `test_workspaces.py` | 12 | 草稿持久化、组分页、大组拆页、定义去重、事件目录、合并冲突、语言与路径字段 |
| `test_api.py` | 8 | HTTP 客户端：Bearer 三种身份、URL 转义、body、长轮询超时、错误映射 |
| `test_env.py` | 7 | 路径派生、config/密钥解析、listen 兜底、坏配置容错、healthz 判定 |
| `test_inbox.py` | 7 | 收件箱：卡片发送/结案、失败恢复、状态与错误展示 |
| `test_installer.py` | 5 | 保存链路：非法 JSON 拦截、备份+check、失败恢复、安装幂等、体检结构 |
| `test_jsonio.py` | 3 | 通道合并、备份写盘、中文不转义、字节格式 |
| `test_manual.py` | 4 | 手册提取（本机未装引擎时自动跳过） |
| `test_wechat_pipeline.py` | 7 | 公众号目录采集：去重、坏格式、失败重试、发布状态幂等、异常路径 |
| **合计** | **108** | |

## 基线结果（2026-12-10）

- 编译检查：通过
- 全量单测：**108 / 108 通过**（其中 `test_manual` 依赖本机引擎，未安装时跳过）
- 运行方式：`D:/python/Python311/python.exe tests/run_baseline.py`（缺 PySide6 时会提示解释器路径）

## 后续怎么用

1. 改任何功能前，先跑一次基线，确认起点是绿的。
2. 改完再跑，红了的用例就是被破坏的旧功能，先修或更新测试并说明理由。
3. 新增功能时同步补测试，把新行为纳入基线。
4. 不要删测试来"让基线变绿"——那等于拆掉了防护。

## 关于手动脚本

`tests/manual_*.py`、`tests/measure_rule_ui.py` 是手动验收/度量脚本，不是回归测试，靠人工触发，不进基线套件。
