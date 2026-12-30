# terminatorlib

这个包实现窗口、标签、分屏和终端。进程入口是仓库根的 `terminator`，不是本目录里的文件。插件另见 [plugins](plugins/README.md)。

跨模块约定在 [架构](../docs/design/architecture.md)。改会话、浮层或配置键之前先读那一页。按任务找已有函数和验收条件，见下方[能力地图](#能力地图)。

| 要改的行为 | 源码 | 测试 |
|---|---|---|
| 会话 | [启动读取](#启动时读取上次布局)、[保存窗口](#保存时排除特殊窗口)、[退出保留标签](#正常退出保留锁定标签)，以及仓库根 `terminator` | 各项见下文 |
| 关闭前询问 | [关闭确认](#关闭终端前确认运行中的程序) | `tests/test_close_confirm.py` 和 `tests/` 里名字含 `exit_close` 的文件 |
| 关闭后内存增长、重复回调 | [关闭后释放资源](#关闭后释放资源)、[排障步骤](../docs/guides/maintenance.md#反复开关后内存持续增长) | `tests/test_*_lifecycle.py`、`tests/test_scrollback_ordering.py` |
| 回滚缓存 | `scrollback.py`、`scrollback_text.py` | `tests/test_scrollback_*.py` |
| 浮层最大化 | `paneoverlay.py`；父节点用 `util.logical_parent` | `tests/test_paneoverlay.py` |
| 窗格标题栏 | `titlebar.py` | `tests/test_titlebar_chrome.py` |
| 自动字号和带字号放大 | `autofont.py` 选择档位，`terminal.py` 处理字格与终端尺寸 | `tests/test_autofont.py`、`tests/test_scaled_zoom_font.py` |
| 备用屏幕隐藏滚动条 | `altscreen.py`；隐藏期间保留同宽槽，避免 VTE 列数变化 | `tests/test_altscreen.py` |
| 默认值和配置文件 | `config.py`；界面在 `prefseditor.py` | `tests/test_prefs_session_titlebar.py` 等 |
| 刷新命名布局 | `prefseditor.py` 保留可对应窗格的命令、目录和配置文件 | `tests/test_prefseditor_layout_profile.py` |
| 标签树、分屏比例 | `notebook.py`、`paned.py`、`window.py` | `tests/test_notebook_split.py`、`tests/test_paned_ratio.py` |
| 终端和 VTE | `terminal.py` | `tests/` 中对应 `test_*.py` |
| 在文件夹中打开当前目录 | `terminal_popup_menu.py` | `tests/test_terminal_popup_menu.py` |
| 自动分割 | `window.py` 按窗口尺寸显示按钮，`container.py` 按焦点窗格的可用行列检查分割 | `tests/test_window_title.py`、`tests/test_balance_split.py` |
| 回滚顶满后变窄，视口被扔到最旧一行 | `terminal.py` 按离底部的距离放回；判断在 `altscreen.py` 的 `scroll_value_after_reflow` | `tests/test_scroll_reflow.py` |
| TUI 换档后缩在左上角 | `terminal.py` 的 `_Vte.do_size_allocate` 在公布格子前换档；`_tui_holds_the_grid` 挡住定时器 | `tests/test_tui_font_grid.py` |
| 窗格注意标记和 agent 状态 | `agentstate.py`；终端、标题栏、标签和 `ipc.py` | `tests/test_agent_state.py` |

`util.py` 提供配置目录、状态目录、缓存目录和 `logical_parent`。状态目录是会话文件的默认位置，缓存目录是回滚缓存的位置。

全局默认键不要在本页抄一遍。改默认值时改 `config.py`，并核对首选项和 `doc/terminator_config.adoc`。

## 能力地图

### 启动时读取上次布局

- 能力编号：restore-on-launch
- 适用场景：排查普通启动没有恢复上次会话，或检查指定工作目录、`--restore` 和 `--no-restore` 对恢复的影响。
- 复用入口：[`launch_wants_restore`](session.py)
- 复用入口：[`launch_is_plain`](session.py)
- 复用入口：[启动选项与会话锁测试](../tests/test_session.py)
- 职责边界：`--restore` 只覆盖自动恢复开关。仍须持锁且为普通启动，`--no-restore` 和一次性跳过标记优先。跳过读取不影响持锁进程以后保存会话。
- 需求：[TX-01.1](../docs/requirements/terminatorx.md#tx-01-普通启动恢复上次的布局)、[TX-01.2](../docs/requirements/terminatorx.md#tx-01-普通启动恢复上次的布局)
- 验证命令：tests

### 保存时排除特殊窗口

- 能力编号：exclude-explicit-windows
- 适用场景：判断带启动命令、命名布局、`-j` / `--config-json` 或指定工作目录的窗口能否写入会话。
- 复用入口：[`is_explicit_launch`](session.py)
- 复用入口：[`SessionManager.exclude_windows`](session.py)
- 复用入口：[启动参数与排除窗口测试](../tests/test_m21_persist_fixes.py)
- 职责边界：用 `is_explicit_launch` 判断命令、非默认命名布局或 JSON 配置，只把本次新建的窗口交给 `exclude_windows`。单独指定工作目录的窗口和后来开的普通窗口仍可保存。
- 需求：[TX-01.3](../docs/requirements/terminatorx.md#tx-01-普通启动恢复上次的布局)
- 验证命令：tests

### 正常退出保留锁定标签

- 能力编号：retain-locked-tabs
- 适用场景：排查重开后标签丢失，或处理没有锁定标签时的空会话。
- 复用入口：[`plain_launch_action`](session.py)
- 复用入口：[`layout_after_exit_policy`](session.py)
- 复用入口：[`retain_locked_tabs`](session.py)
- 复用入口：[锁定标签和运行中快照测试](../tests/test_tab_lock.py)
- 职责边界：恢复时先由 `layout_after_exit_policy` 区分退出状态。运行中快照保留完整布局，正常退出才用 `retain_locked_tabs` 裁剪，没有标签列表的窗口整窗保留。裁剪后为空时，`plain_launch_action` 选择新窗口，跳过默认布局。
- 需求：[TX-01.4](../docs/requirements/terminatorx.md#tx-01-普通启动恢复上次的布局)、[TX-01.5](../docs/requirements/terminatorx.md#tx-01-普通启动恢复上次的布局)
- 相关决策：[正常退出只保留锁定的标签](../docs/decisions/locked-tabs.md)
- 验证命令：tests

### 关闭终端前确认运行中的程序

- 能力编号：confirm-close
- 适用场景：为窗格、标签或窗口接入关闭确认，排查重复弹窗或漏问。
- 复用入口：[`request_close_terminal`](close_confirm.py)
- 复用入口：[`Container.construct_confirm_close`](container.py)
- 复用入口：[`construct_confirm_close_with_processes`](close_confirm.py)
- 复用入口：[关闭确认测试](../tests/test_close_confirm.py)
- 职责边界：单个窗格用 `request_close_terminal` 确认并关闭。标签和窗口用 `Container.construct_confirm_close` 做确认。它先调用 `construct_confirm_close_with_processes`，已有结果就直接返回，包括取消。设为 `always` 且只有空闲 shell 时，进程检查返回 `None`，由容器继续弹窗。
- 需求：[TX-02.1](../docs/requirements/terminatorx.md#tx-02-关闭仍在运行的程序前询问)、[TX-02.2](../docs/requirements/terminatorx.md#tx-02-关闭仍在运行的程序前询问)、[TX-02.3](../docs/requirements/terminatorx.md#tx-02-关闭仍在运行的程序前询问)
- 验证命令：tests

### 关闭后释放资源

- 能力编号：release-closed-resources
- 适用场景：排查内存泄漏、菜单或首选项残留、重复回调，给窗格或插件添加清理逻辑。
- 复用入口：[`Container.closeterm`](container.py)
- 复用入口：[`Terminal.close`](terminal.py)
- 复用入口：[`Searchbar.destroy`](searchbar.py)
- 复用入口：[`Searchbar.sync_parent`](searchbar.py)
- 复用入口：[`Titlebar.groupentry_cancel`](titlebar.py)
- 复用入口：[`Notebook.hoover`](notebook.py)
- 复用入口：[`Notebook.get_child_metadata`](notebook.py)
- 复用入口：[`Paned.wrapcloseterm`](paned.py)
- 复用入口：[`Window._unbind_hide_key`](window.py)
- 复用入口：[`Window.hoover`](window.py)
- 复用入口：[`bind_popup_menu`](util.py)
- 复用入口：[`TerminalPopupMenu.show`](terminal_popup_menu.py)
- 复用入口：[`PrefsEditor.on_destroy_event`](prefseditor.py)
- 复用入口：[`Terminator.connect_signals`](terminator.py)
- 复用入口：[`Config.connect_gsetting_callbacks`](config.py)
- 复用入口：[`ScrollbackCache.on_terminal_close`](scrollback.py)
- 复用入口：[`atomic_write_txt`](scrollback_text.py)
- 复用入口：[`PluginRegistry.detach_terminal`](plugin.py)
- 复用入口：[`PluginRegistry.detach_window`](plugin.py)
- 复用入口：[插件清理时机](plugins/README.md)
- 复用入口：[窗格与系统设置测试](../tests/test_terminal_lifecycle.py)
- 复用入口：[标签迁移和缩放测试](../tests/test_notebook_lifecycle.py)
- 复用入口：[窗口和热键测试](../tests/test_window_lifecycle.py)
- 复用入口：[菜单和首选项测试](../tests/test_menu_prefs_lifecycle.py)
- 复用入口：[缓存写入顺序测试](../tests/test_scrollback_ordering.py)
- 复用入口：[插件清理测试](../tests/test_plugin_lifecycle.py)
- 职责边界：容器在移除窗格前保留会话，终端在脱离布局后释放控件和监听。拖动或缩放不能销毁将被复用的控件。插件在 VTE 仍可用时结束日志和监听，异步缓存单独处理写入顺序。分项测试见需求页。
- 需求：[TX-14.1](../docs/requirements/terminatorx.md#tx-14-反复开关后释放资源)、[TX-14.2](../docs/requirements/terminatorx.md#tx-14-反复开关后释放资源)、[TX-14.3](../docs/requirements/terminatorx.md#tx-14-反复开关后释放资源)、[TX-14.4](../docs/requirements/terminatorx.md#tx-14-反复开关后释放资源)、[TX-14.5](../docs/requirements/terminatorx.md#tx-14-反复开关后释放资源)
- 验证命令：tests

### 浮层最大化期间查找布局父节点

- 能力编号：logical-layout-parent
- 适用场景：保存布局、旋转分屏时寻找父容器，或排查遍历标签树时重复计入最大化窗格的问题。
- 复用入口：[`logical_parent`](util.py)
- 复用入口：[`enumerate_descendants`](util.py)
- 复用入口：[浮层和占位槽测试](../tests/test_paneoverlay.py)
- 职责边界：向上用 `logical_parent` 跳过浮层、窗格框和左侧标签列表外壳，最大化时返回占位槽所在的容器。向下用 `enumerate_descendants` 遍历子树，经占位槽计入浮动终端一次。
- 需求：[TX-05.2](../docs/requirements/terminatorx.md#tx-05-单个窗格可以盖住其余窗格)
- 相关决策：[布局遍历跳过临时外壳](../docs/decisions/logical-parent.md)
- 验证命令：tests

### 窄窗格选择自动字号

- 能力编号：select-font-tier
- 适用场景：调整字号换档，排查对半分屏后误缩字。
- 复用入口：[`keeps_full_size`](autofont.py)
- 复用入口：[`select_font_tier`](autofont.py)
- 复用入口：[`_auto_font_before_allocate`](terminal.py)
- 复用入口：[字号档位和面积阈值测试](../tests/test_autofont.py)
- 复用入口：[TUI 行列数测试](../tests/test_tui_font_grid.py)
- 职责边界：先看窗格面积是否达到页面的 45%，再按可用行列选档。终端在 VTE 公布新行列数前应用字号。
- 需求：[TX-06.1](../docs/requirements/terminatorx.md#tx-06-窄窗格自动缩小字号)
- 验证命令：tests

### 自动分割前检查剩余行列

- 能力编号：guard-auto-split
- 适用场景：顶栏、菜单或快捷键触发自动分割时提示窗格太小。
- 复用入口：[`split_auto`](container.py)
- 复用入口：[`_auto_split_too_small`](container.py)
- 复用入口：[`_auto_split_child_cells`](container.py)
- 复用入口：[分割前容量测试](../tests/test_balance_split.py)
- 职责边界：按焦点窗格估算，分割后不足 30 列或 8 行就保留原布局。无法估算时允许分割。手动指定方向和载入布局不受此限。顶栏按钮是否显示由窗口判断。
- 需求：[TX-13.4](../docs/requirements/terminatorx.md#tx-13-顶栏在布局够大时提供自动分割)
- 验证命令：tests
