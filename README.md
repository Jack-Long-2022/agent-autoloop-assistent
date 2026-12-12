# agent-autoloop 助手

agent-autoloop 的单人图形操作台，一个**独立工具**：把整个文件夹拷到任何装了 agent-autoloop
（官方 release 默认安装）的电脑就能用，不给中台装任何插件。

## 它能干什么

| 视图 | 功能 |
|---|---|
| 看板 | 等你/在跑/排队、规则表（跑一轮/暂停/恢复）、轮次表（停/看时间线）、谁在线；事实流实时刷新 |
| 收件箱 | 中台的卡片在这里等你拍板：点选项、写自己的话、结案 |
| 想法 | 把一条改进想法作为事件发给中台，先「预演」看会派给谁（`emit --dry-run`，纯本地） |
| 规则 | 画布编排 rules.json：四类协议节点拖放、连线、类型化表单；也留了源码 / 导入调试两个模式。保存前 diff + 校验，可一键重启生效 |
| 密钥 | 四类访问密钥的增删查（等价 `key list / key new / key remove`），新密钥只显示一次 |
| 命令台 | 白名单运行 agent-autoloop 命令（交互式命令禁跑），旁边是可搜索的命令手册 |
| 设置 | 本机体检、一键安装/修复助手通道、启动/重启中台 |

## 在新电脑上用（三步）

1. 装 Python 3.9 或更新（Windows 官方安装器默认带 tkinter 之类，这里用不到，只要 Python 本体）。
2. 装依赖：`pip install -r requirements.txt`（就是 PySide6）。
3. 跑起来：`python main.py`。

前提：这台电脑已经按官方方式装好 agent-autoloop（`~/.agent-autoloop/` 存在，`agent-autoloop`
命令可用）。没装好时「设置」页的体检会告诉你缺什么。

## 规则编排怎么用

「规则」页默认是画布，不用再手写 rules.json：

- **左侧**：四类协议节点（定时 / 事件 / 采集转发 / 外部任务），按住拖到画布就新建一条规则，弹出类型化表单填字段。
- **连线**：从节点右侧圆点拖到另一个节点，填一下事件 source / types 即可。上游自动写 `emits`，下游 `when` 自动对齐；已有的 `emits → when` 关系会自动画成线，回环用虚线标出，没人接的事件会警告。
- **改节点**：双击打开表单，左侧按配置顺序分六步——触发条件 / 执行配置 / 技能 / 提示词 / 事件输出 / 通知，顶部显示规则名、触发方式和 Agent 类型，底部常驻 JSON 预览。脚本型 Agent（`use=command`）不显示技能和提示词两步；命令里带 `{prompt}` 的 command 保留提示词步。每步带 ＋Source / ＋Agent / ＋Channel / 查事件目录 / askFirst 入口，隐藏步的原值不会在保存时被清空。协议类型改为「套用模板」按钮，点下才重置触发和 emits。右键可复制、删除、试跑、暂停/恢复、看最近轮次。
- **画布操作**：滚轮缩放、中键平移、顶部搜索框过滤、「适合画布」自动排版。看板规则表和轮次表的「看规则」可直接跳到对应节点。
- **源码 / 导入**：源码模式带行号、JSON 着色、错误行标红；「导入 / 调试」是原本孤立的规则调试页，现在接进了同一个入口，导入同名规则时会让你选跳过 / 覆盖 / 改名。
- **保存**：顶部「校验」跑本地字段级校验 + 引擎 `check`，错误会拦住保存并落在结果表里，点一行跳到节点。「预演」能看事件会顺着 emits 跑到哪几跳，也能指定时刻模拟定时触发。保存前展示 diff，可回滚到任意历史备份。「保存并生效」一步完成保存 + 重启中台。

画布坐标存在 `~/.agent-autoloop/rules.canvas.json`，**不写进 rules.json**，引擎拿到的仍然是干净的标准配置。「载入样例」只是把仓库里 17 条开发流水线规则读进编辑器当草稿，不点保存不会动本机配置。

## 第一次运行

打开后去「设置」页点「安装 / 修复助手通道」，工具会：

1. 跑 `agent-autoloop key new channel assistant` 登记通道密钥（明文只出现一次，存进 `~/.agent-autoloop/assistant.json`）；
2. 在 rules.json 的 channels 里登记 `assistant` 通道（改前自动备份）；
3. 跑 `agent-autoloop check` 确认没写坏；
4. 重启中台（等登录服务自动拉回）。

之后「收件箱」开始收卡，看板实时刷新。config.json 不改——外部通道的注册点只有
rules.json 和 hub.db 里的密钥。

## 工具怎么跟中台打交道

- **本人身份**（owner key，读 `~/.agent-autoloop/config.json`）：看板、停轮次、结案、事实流；
- **来源身份**（source key，同上）：想法表单发事件；
- **通道身份**（安装时生成的 channel key，存 assistant.json）：长轮询领卡、回执、作答。

三个身份都是本机 HTTP 直连中台（127.0.0.1），密钥全部留在本进程，不出机器。

## 结构

```
main.py            入口
assistant/
  env.py           本机环境与密钥来源
  api.py           中台 HTTP 客户端（owner/source/channel 三身份）
  ui/threads.py     后台线程：SSE 事实流 + 通道长轮询
  cli.py           agent-autoloop 子进程封装（白名单/预演/密钥命令）
  manual.py        命令手册（从 app/cli/main.ts 自动提取）
  jsonio.py        rules.json 读改写（备份 + 与引擎格式一致）
  installer.py     安装/重启编排
  rule_graph.py    规则 ↔ 图模型、连线推导、字段校验、diff、备份、预演（纯 Python）
  rule_config.py   自定义规则文件的校验 / 预演 / 导入（同名可选跳过/覆盖/改名）
  ui/rule_canvas.py   可拖放、可连线的节点画布
  ui/rule_forms.py    四类协议表单、连线设置、askFirst / 暂停对话框
  ui/rule_editor.py   画布 / 源码 / 导入三合一的规则页
  ui/              七个视图
tests/             unittest（手册 / JSON / CLI / 规则图模型 / 画布冒烟）
```

跑测试：`python -m unittest discover -s tests -v`

## 已知边界

- 手册从引擎源码 `app/cli/main.ts` 提取，引擎大改后提取不到就显示「手册不可用」，别的功能不受影响；
  除此之外工具对引擎零代码耦合。
- `emit --dry-run` 预演需要本机 config.json 有 source 段（官方 init 默认有）。
- 通道密钥丢了（assistant.json 删了）就去「设置」重新安装，会换发新密钥。
