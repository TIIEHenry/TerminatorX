# 架构与契约

对应需求：TX-01、TX-02、TX-03、TX-04、TX-05、TX-06、TX-07、TX-08、TX-09、TX-10、TX-11、TX-12、TX-13、TX-14。

范围：TerminatorX 进程内的模块关系。状态：当前有效。

构建入口是 `setup.py`，安装两个包：`terminatorlib` 和 `terminatorlib.plugins`。进程入口是仓库根的 `terminator`。各文件的职责和测试见 [模块入口](../../terminatorlib/README.md)。

## 启动

`terminator` 解析参数、取得会话锁、决定是否恢复，然后 `Terminator.create_layout`。布局完成后再拉起各个终端里的 shell。会话设置失败不能阻止窗口打开：创建布局失败时改为开一个新窗口。

`launch_is_plain` 检查进程是否拿到 `session.lock`、使用默认布局来源（`layout_from_default`）且未指定 `-e`、`-x`、`--working-directory` 或 `-j` / `--config-json`。普通启动时，`launch_wants_restore` 再按[恢复开关与启动参数](../requirements/terminatorx.md#tx-01-普通启动恢复上次的布局)决定是否读取会话。

## 布局树

窗口里的结构是 Window、Paned、Notebook、Terminal。描述和重建沿 `Container.describe_layout` / `create_layout` 递归。终端节点记录 profile、分组、标题、uuid，以及在保存工作目录时的 directory。

左侧标签列表是 Notebook 旁边的盒子，不是布局节点。`util.layout_root_widget` 从窗口的 GTK 子控件找回 Notebook。父节点用 `logical_parent`，见 [逻辑父节点](../decisions/logical-parent.md)。

会话写盘前把叶子转成字符串。从配置读回的布局值也是字符串，恢复代码按字符串比较。

在首选项中刷新命名布局时，先把原模板里可对应窗格的 `command`、`directory` 和 `profile` 复制到新布局，再用 `strip_live_ids` 移除运行时标识。旧模板有终端 UUID 时，只匹配两边都唯一的 UUID。没有 UUID 时，所有节点的键、类型、父节点和顺序一致才按位置匹配。刷新不采集正在运行的程序，普通会话恢复仍按 TX-01 处理。

## 会话契约

提供方是 `SessionManager`（`terminatorlib/session.py`）。消费方是启动脚本 `terminator`、`Terminator` 的退出路径、首选项里的会话页，以及回滚缓存（按终端 uuid 对上这次恢复出来的终端）。

| 动作 | 条件 | 结果 |
|---|---|---|
| 读会话 | 满足[启动条件](#启动) | `plain_launch_action` 调用 `layout_after_exit_policy` 保留运行中快照或裁剪正常退出的布局。裁剪后为空则开新窗口，有终端才按会话布局恢复 |
| 运行中保存 | 持有锁，且该窗口没有被标成排除 | 防抖写入完整布局 |
| 正常退出保存 | `save_now(final=True)` | 先并上几秒内关掉的窗口，再只留锁定标签 |
| 排除窗口 | `is_explicit_launch` 判定存在启动命令、非默认命名布局或 `--config-json` | `SessionManager.exclude_windows` 只标记本次新建的窗口。单独的 `--working-directory` 不排除窗口 |
| 暂停写入 | 首选项「清除会话」或「下次使用先前的会话」 | 本次运行不再覆盖文件 |

`--no-restore` 只跳过这一次读取，属主进程之后仍写。这和早期设计稿里「指定了 `-e` 就完全不写」不同，以本节为准。

改 `restore_last_session`、`session_file` 或 `session_save_delay_ms` 时，要同时看 `config.py` 的默认值、`prefseditor.py` 的会话页、`terminator` 里的恢复判断，以及 `doc/terminator_config.adoc`。只改其中一个，另外三处会继续用旧行为。

## 回滚缓存

提供方是 `terminatorlib/scrollback.py`（文本提取在 `scrollback_text.py`）。缓存目录是 `~/.cache/terminator/scrollback/`。恢复时按终端 uuid 回填。备用屏幕的内容不写入。空提示符不回放。

写缓存前，若备用屏幕检测还在等待防抖，先检查当前的滚动范围和前台进程。滚动范围收成一页且前台忙时，保留原快照，稍后重试。这个检查不切换滚动条。Bash 关闭作业控制时，子进程可能和 shell 共用前台进程组。此时在 Linux 上用 `/proc/<pid>/wchan` 的 `do_wait` 判断 shell 是否正在等子进程。读不到等待状态时沿用原来的进程组判断。

会话模块决定哪些 uuid 会留到下次；缓存模块按这个结果保留或丢掉文件。不要在终端里直接删缓存文件。

异步写入按 UUID 合并，每个窗格最多等待一份原始快照。等待区的原始数据预算是 8 MiB。单份超预算快照可以独占空的等待区。正在转换的快照、转换临时数据和磁盘文件另计。放不下的窗格保持待保存状态，等待区腾空后优先重试。等待期间，按回车触发的命令前快照可在预算内更新已排队的内容，或额外加入一个窗格。

每次异步写入或删除使用独立的令牌，完成后回收。工作线程在锁外转换快照、写临时文件并同步到磁盘。替换目标文件前持锁复核令牌。同步保存、删除、清空缓存和停用会使相应的旧任务失效，同一 UUID 再次使用时也不接受旧回调。

## 关闭确认

窗格标题栏和终端菜单通过 `request_close_terminal` 发起关闭。标签和窗口调用 `Container.construct_confirm_close`。容器委托 `close_confirm.py` 汇总进程，忽略 shell 和 `close_confirm_ignore` 中的程序。进程检查返回 `None` 时由容器继续处理空闲 shell 的确认，已有结果时直接返回。入口和测试见[关闭确认](../../terminatorlib/README.md#关闭终端前确认运行中的程序)。

## 资源释放

窗格还在布局中时，`Terminal.close` 把关闭请求交给容器。`Container.closeterm` 先处理缩放和会话快照，移除并注销窗格，再调用脱离布局后的 `Terminal.close`。此时取消待执行的 GTK 回调，在 VTE 仍可用时处理回滚缓存和插件，销毁查找对话框和字号浮层。给 shell 发送 SIGHUP 后先等它写完历史，再释放 PTY。分割、拖动和最大化期间的临时移除不走这条释放路径。

替换标签内容前用 `Notebook.get_child_metadata` 记录位置、自定义标题和锁定状态。移走页面时，只有仍需复用的标签控件可以保留。窗口移除或重新挂载左侧标签列表时一起移动外壳和 Notebook。最后一个分屏关闭或从字号缩放还原后，布局仍通过 `logical_parent` 找到窗口。

查找对话框由窗格持有。跨窗口移动时，`Searchbar.sync_parent` 跟随窗格更新所属窗口。移走或关闭最后一个窗格后，`Window.hoover` 调用 GTK 的 `destroy()`，让标题栏按钮和回调一起释放。单独发出 `destroy` 信号会留下这些引用。

菜单由 `util.bind_popup_menu` 跟踪。选项处理完或所属控件销毁后，在 GTK 空闲回调里销毁菜单。首选项同样等控件销毁回调完成后释放 Builder 和过滤模型。GTK 主题、系统字体和焦点设置由各自的进程级监听处理。X11 的隐藏热键按组合键共享，最后一个使用它的窗口销毁时解绑。

## 窗格外观

| 行为 | 提供方 | 何时起作用 |
|---|---|---|
| 标题栏按钮、焦点描边 | `titlebar.py`，窗口和终端负责显示或藏起整条栏 | 分割后才显示整条栏；`titlebar_buttons` 只控制按钮 |
| 浮层最大化 | `paneoverlay.py` | 快捷键或双击标题栏；Shift+Esc 收回 |
| 三档字号 | `autofont.py`，终端在尺寸变化时调用 | `KEEP_FULL_SIZE_SHARE` 为 0.45；阅读列数默认 60 |
| 备用屏幕藏滚动条 | `altscreen.py`；隐藏期间保留同宽槽，列数不变 | 配置文件键 `scrollbar_hide_in_alt_screen` |
| 窗口标题 | `window.py` 跟随焦点终端 | `window_title_mode` |
| 分割后均分 | `container.py` 在用户分割后调用 `paned.py` 的 `do_redistribute`；分隔条宽度从 `max-position` 反推 | `balance_on_split`；载入布局期间不均分 |
| 窗格注意标记 | `agentstate.py` 计算两层状态；终端在响铃、焦点和按键时调用；`ipc.py` 的 `set_agent_state` 写入语义状态 | `attention_on_bell` 默认关。等待批准和出错不因焦点清除。标记不写入会话 |

字号锁定存在终端上，并随布局保存。终端右键和完整菜单里的「自动字号」勾选读写 `auto_font_scale`，关掉之后勾选仍留在菜单里。浮层展开期间，自动字号不要因为尺寸动画改掉档位。换档发生在同一次尺寸分配里，VTE 把新格子交给程序之前。已经在前台的全屏程序，定时器不再改字号；窗格尺寸变了才换档。否则程序仍按旧的行列数画，画面缩在窗格左上角。滚动条自动藏起、像素回到 VTE 时，字号仍按滚动条占着宽度时计算；把这段宽度当成窗格变宽会把字号抬上去，行数变少，滚动条又出现，纵向滚动位置就被来回改。备用屏幕把调整值收成 0 之后，不再把隐藏前的偏移写回去。回滚已经顶到行数上限时，列数变少会让 VTE 把视口放到最旧的一行，历史仍在；终端按离底部的距离放回去。列数没变、范围收成一页，或 VTE 已经留在中间时，不改这个值。

Ctrl+Shift+Z 同时放大窗格和字体。`_Vte.do_size_allocate` 在 VTE 计算行列数之前，用目标区域确定放大字号。验收时同时比较内容区能容纳的字格、VTE 报告的行列数和 PTY 尺寸，避免后两者一起沿用旧字体的网格。

## 窗口顶栏

非无边框窗口用 `window.py` 的 `Gtk.HeaderBar`。左侧是标签列表开关。右侧从窗口按钮往左依次是终端菜单、自动分割、查找。自动分割只在窗口分配够大、且 `term_zoomed` 为假时占一个位置。点它和菜单里的自动分割一样，对焦点窗格发出 `split-auto`。`borderless` 为真时没有这条顶栏。

`Container.split_auto` 在改变布局前，按焦点窗格当前的字格估算切分后的可用行列。预计不到 30 列或 8 行时只显示窗格内提示。窗口尺寸决定按钮是否可见，窗格尺寸决定这次能否自动分割。指定方向分割、拖动分隔条和恢复布局不经过这项检查。

## 终端菜单

终端右键和完整菜单（窗口菜单、窗格标题栏、齿轮）都有「在文件夹中打开」。它用这个窗格的当前目录。目录必须存在于本机，然后交给系统的文件管理器。没有这样的目录时，这一项仍留在菜单里，但不能点。

## 配置

全局默认值在 `config.py` 的 `DEFAULTS`。配置文件（profile）默认值在同文件的 profile 段，滚动条隐藏属于这一段。首选项从这两处读，再写回用户配置。手册 `doc/terminator_config.adoc` 是给用户看的键说明，不另在 `docs/` 维护第三份键表。

## 插件

插件由 `terminatorlib/plugin.py` 加载，代码在 `terminatorlib/plugins/`。已经加载的插件不会因为新建终端而卸掉重装。新建终端自己补上 URL 匹配，再调用各插件的 `attach_terminal`。旧的 `save_last_session_layout` 不再负责本 fork 的会话。新会话逻辑在 `session.py`，不要把保存再挂回那个插件。

关闭终端、注销窗口和禁用插件分别触发 `detach_terminal`、`detach_window` 和 `unload`。资源归属及测试见[插件入口](../../terminatorlib/plugins/README.md)。

## 已知限制

- Wayland 不保存、不恢复窗口坐标。X11 上落到已断开的屏幕时，窗口回到主显示器。
- 回滚缓存是上次输出的只读记录，不是还在运行的程序。
- 窗格注意标记只存在于这次运行。DBus 状态入口到不了 ssh 和容器。OSC 7501 不在这里解析。
- 早期设计稿（归档中的 `archive/docs/session-restore-design.md` 和 `archive/docs/sub/`）行号基于 2026-09-07 的 `9f2d0b6`。现行行为以本页和代码为准。
