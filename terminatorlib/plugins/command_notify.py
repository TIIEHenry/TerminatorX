"""
This plugin will launch a notification when a long running command finishes
and terminal is not active.

It uses VTE's special sequence which is sent when shell prints the prompt. It
depends on https://github.com/GNOME/vte/blob/vte-0-58/src/vte.sh (which has to
be added to /etc/profile.d) and you need to ensure `__vte_prompt_command` is
executed on `PROMPT_COMMAND` in Bash or in `precmd_functions` in Zsh.

This plugin also relies on the widely distributed vte patches to wire in a 
`notification_received` signal to catch the OSC escape sequence in the prompt.

On upstream VTE the plugin never loads. ``notification-received`` came
from Fedora patches that were never merged, and Fedora 41 removed them.
VTE 0.78 reports shell command boundaries as termprops instead. This
plugin does not use those, and it is not part of the agent-state path.

Code is adapted from https://github.com/x4lldux/terminator-long-cmd-notify
Thanks to @xll4dux on Github for the code and his permission to use it

"""
import terminatorlib.plugin as plugin
from terminatorlib.terminator import Terminator
import gi
from gi.repository import GObject, Vte

try:
    gi.require_version('Notify', '0.7')
    from gi.repository import Notify
except (ImportError, ValueError):
    Notify = None

VERSION = '0.1.0'

### Test for proper signal
if Notify is not None and GObject.signal_lookup('notification-received', Vte.Terminal):
    AVAILABLE = ['CommandNotify']
else:
    AVAILABLE = []

class CommandNotify(plugin.Plugin):
    capabilities = ['command_watch']

    def __init__(self):
        self.watched = {}
        Notify.init('TerminatorX')
        for terminal in Terminator().terminals:
            self.attach_terminal(terminal)

    def attach_terminal(self, terminal):
        if terminal in self.watched or getattr(terminal, '_closed', False):
            return
        vte = terminal.get_vte()
        if vte is not None:
            handler = vte.connect('notification-received', self.notification_received)
            self.watched[terminal] = (vte, handler)

    def detach_terminal(self, terminal):
        watch = self.watched.pop(terminal, None)
        if watch is not None:
            vte, handler = watch
            if vte.handler_is_connected(handler):
                vte.disconnect(handler)

    def unload(self):
        for terminal in list(self.watched):
            self.detach_terminal(terminal)

    def notification_received(self, vte, summary, body):
        if not vte.has_focus():
            Notify.Notification.new(summary, body, 'terminator').show()

