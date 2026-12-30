# 插件

插件在进程启动后由 `terminatorlib/plugin.py` 按配置里的 `enabled_plugins` 加载。每个插件一个文件，放在本目录。新建终端不会把已加载的插件卸掉再装一遍。URL 匹配由终端的 `update_url_matches` 补上。插件要在此后创建的终端上接信号时，实现 `attach_terminal(terminal)`，并且对同一个终端重复调用必须无效果。

插件只需实现它持有资源的回调。三个回调都应能重复调用。单个插件清理失败不会阻止注册表通知其他插件。

| 入口 | 清理时机 |
|---|---|
| `detach_terminal(terminal)` | 窗格已经移出布局，VTE 仍可读。断开窗格信号、取消计时器、写完并关闭日志文件。拖动和临时最大化不触发 |
| `detach_window(window)` | 窗口注销时移除按键信号和窗口引用。其他窗口继续工作 |
| `unload()` | 禁用或重载插件时释放仍在使用的窗格和窗口，停止插件自己的轮询，恢复仍由插件持有的进程信号处理器 |

[AutoTheme](auto_theme.py) 禁用时断开主题监视并取消尚未执行的首次应用。设置对话框关闭时移除自己注册的样式。[CommandNotify](command_notify.py) 按窗格接入和断开 VTE 通知。[Remote](remote.py) 卸载时清空监视并通知轮询线程停止，GTK 最多等待半秒。正在读取进程信息的线程返回后自行退出。

验收 TX-14.5 见[插件生命周期测试](../../tests/test_plugin_lifecycle.py)。

本 fork 的会话保存不走插件。`save_last_session_layout.py` 和 `save_user_session_layout.py` 是上游留下的布局插件，不负责 `session.json`。会话的读写在 `terminatorlib/session.py`，见 [架构](../../docs/design/architecture.md)。

改插件的启用、卸载和 URL 处理器时，看 `tests/test_plugins_r11.py`、`tests/test_r14_plugin_enable.py` 和 `tests/test_startup_log.py`。不要在插件里再写一份会话恢复。

`command_notify.py` 依赖的 `notification-received` 没有进入上游 VTE，所以在上游 VTE 上这个插件不加载。这里不改写成 termprop，也不删除。
