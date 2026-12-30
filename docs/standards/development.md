# 开发规范

范围：本仓库的修改、验证和文档。状态：当前有效。

## 修改与验证

修改前先确定目标需求或维护现象、适用的原则和决策、要改的文件、怎样验证。小修复沿用现有提交说明。行为变化要改 [需求](../requirements/terminatorx.md)；跨模块约定变化要改 [架构](../design/architecture.md)。

从本目录直接运行：

```bash
python3 terminator --help
```

依赖和安装见 [INSTALL.md](../../INSTALL.md)。手册在 `doc/`。翻译见 [TRANSLATION.md](../../TRANSLATION.md)。

长期沿用的本地路径和命令：

| 目的 | 入口或路径 |
|---|---|
| 从源码构建 | `python3 setup.py build` |
| 直接启动 | `python3 terminator`；参数和一次性启动方式先看 `python3 terminator --help` |
| 安装 | `python3 setup.py install --single-version-externally-managed --record=install-files.txt` |
| 用户配置 | `~/.config/terminator/config`，或 `$XDG_CONFIG_HOME/terminator/config` |
| 会话状态 | `~/.local/state/terminator/session.json`，或 `$XDG_STATE_HOME/terminator/session.json` |
| 回滚缓存 | `~/.cache/terminator/scrollback/`，或 `$XDG_CACHE_HOME/terminator/scrollback/` |
| 聚焦测试 | `tests/run_tests.sh tests/test_<topic>.py -q` |
| 统一检查 | `python3 scripts/wiki/wiki.py verify --root .` |

每轮开始先运行 `python3 scripts/wiki/wiki.py remind --root .`，再读 [知识入口](../INDEX.md)、对应模块入口和需求条目。

只暂存本轮相关路径，保留其他工作区改动。源码或启动脚本改动要跑 `verify` 中的测试，用户可感知的行为写入 `CHANGELOG.md`，长期约定写在 `docs/` 对应入口，不只留在会话里。

验证命令只登记在 `docs/wiki.json` 的 `verify` 里。统一入口：

```bash
python3 scripts/wiki/wiki.py verify --root .
```

| 改动范围 | 通过条件 |
|---|---|
| `terminatorlib/` 或启动脚本 `terminator` | `verify` 里的 `tests` 退出码为 0 |
| 只改文档 | `verify` 里的 `check` 退出码为 0 |
| 能力地图或随仓工具 | `verify check map-queries` 同时通过，确认实际查询仍能找到对应入口 |
| 会话、浮层、字号、关闭确认的契约 | 上述测试，并对照架构里的对应小节 |

`tests` 执行 `tests/run_tests.sh`。它使用仓库根的 `.venv-test`（带系统 site-packages，以便导入 PyGObject），需要本机的 Gtk 3、VTE 2.91 和 Xvfb。脚本默认启动独立的 Xvfb，只有显式设置 `TERMINATOR_TEST_DISPLAY` 时才复用指定显示。收集测试前由根目录 `conftest.py` 请求 Gtk 3.0，测试文件不要提前导入 Gtk 4。

端到端套件不在这条 `verify` 里。它需要窗口管理器，并且默认不随单元测试收集。运行方式见 [tests/e2e/README.md](../../tests/e2e/README.md)。

## 查询能力地图

在仓库根目录按任务关键词查[已登记的能力](../../terminatorlib/README.md#能力地图)，也可以从改动文件反查受影响的行为。

```bash
python3 scripts/wiki/wiki.py map --root . --search 上次布局
python3 scripts/wiki/wiki.py map --root . --file terminatorlib/session.py
python3 scripts/wiki/wiki.py verify check map-queries --root .
```

例如同一个 `session.py` 中，启动时读取布局、保存时排除窗口、退出时保留锁定标签各有独立判断。打开命中的实现和测试，按需求确定本次要改哪一项。查不到时继续查模块表和源码。修改方法名、路径、适用条件或测试时同步维护对应条目。检查器能核对路径，函数名仍须读源码确认。

[检索检查](../../scripts/check_capability_map.py)用实际任务关键词核对返回的文件和函数名，逐条查询关闭确认的验收编号，并检查反查 `container.py` 能同时找到关闭确认与自动分割。新增能力时选一个开发者会输入的词，记录应命中的入口。允许同时命中其他能力。该检查无需图形环境，产品行为由 `tests` 验证。

## 维护文档工具

随仓库分发的 ProjectWiki 工具、说明、技能和钩子在 `scripts/wiki/`。接入项目的文档检查范围不含这份工具包。升级前比对上次同步版本、本地改动和新版，保留项目定制，按[配置说明](../../scripts/wiki/reference.md)核对配置和门禁变化。能力地图在 `docs/wiki.json` 的 `capability_map.files` 登记，条目写法见[能力地图格式](../../scripts/wiki/formats.md#能力地图)。

测试说明里的 `TX-` 编号表示该文件覆盖了对应验收条目。改行为时改测试并保留编号。没有对应测试的条目不要只在说明里补编号。

检查文档结构和本地钩子时运行

```bash
python3 scripts/wiki/wiki.py check --root .
python3 scripts/wiki/wiki.py doctor --root .
```

每个 clone 启用一次 Git 钩子：

```bash
git config core.hooksPath scripts/wiki/hooks
```

提交和自动合并前分别由 `pre-commit` 和 `pre-merge-commit` 运行 `check --staged`。提交消息由 `commit-msg` 运行 `remind --staged` 检查。不要用 `--no-verify` 跳过。

已知失败要写明哪条测试、怎么复现、什么条件下可以删掉这条记录。暂时不处理的放进 `dev/inbox/` 或对应计划。

## 协作

只暂存本次相关的文件。不要为了工作区干净去还原别人的改动。

用户能感知的行为变化写入 `CHANGELOG.md` 的未发布段落。开发步骤和内部挪动不写进变更日志。

## 文档

当前知识原位改。过程记录放 `dev/`。整篇失效或已经做完的计划、审查，用 `archive` 命令归档，不要手移文件后再改链接。

归档目录和历史审查按文件名检索。`archive/docs/` 里的设计稿描述的是 2026-09-07 的方案，不是现行行号。

验证记录用 `verify` 的输出。输出里的哈希只代表当时被登记的文件。
