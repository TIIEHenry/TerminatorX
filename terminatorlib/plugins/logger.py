# Plugin by Sinan Nalkaya <sardok@gmail.com>
# See LICENSE of Terminator package.

""" logger.py - Terminator Plugin to log 'content' of individual
terminals """

import os
from gi.repository import Gtk,Vte
import terminatorlib.plugin as plugin
from terminatorlib.translation import _
from terminatorlib.util import err

AVAILABLE = ['Logger']

class Logger(plugin.MenuItem):
    """ Add custom command to the terminal menu"""
    capabilities = ['terminal_menu']
    loggers = None
    dialog_action = Gtk.FileChooserAction.SAVE
    dialog_buttons = (_("_Cancel"), Gtk.ResponseType.CANCEL,
                      _("_Save"), Gtk.ResponseType.OK)
    vte_version = Vte.get_minor_version()

    def __init__(self):
        plugin.MenuItem.__init__(self)
        self._unloaded = False
        if not self.loggers:
            self.loggers = {}

    def callback(self, menuitems, menu, terminal):
        """ Add save menu item to the menu"""
        vte_terminal = terminal.get_vte()
        if vte_terminal not in self.loggers:
            item = Gtk.MenuItem.new_with_mnemonic(_('Start _Logger'))
            item.connect("activate", self.start_logger, terminal)
        else:
            item = Gtk.MenuItem.new_with_mnemonic(_('Stop _Logger'))
            item.connect("activate", self.stop_logger, terminal)
            item.set_has_tooltip(True)
            item.set_tooltip_text("Saving at '" + self.loggers[vte_terminal]["filepath"] + "'")
        menuitems.append(item)
        
    def write_content(self, terminal, row_start, col_start, row_end, col_end):
        """ Final function to write a file """
        if self.vte_version < 72:
            from terminatorlib.scrollback import legacy_get_text_range
            content = legacy_get_text_range(
                terminal, row_start, col_start, row_end, col_end)
        else:
            content = terminal.get_text_range_format(Vte.Format.TEXT,row_start, col_start, row_end, col_end)
        content = content[0]
        fd = self.loggers[terminal]["fd"]
        fd.write(content)
        self.loggers[terminal]["col"] = col_end
        self.loggers[terminal]["row"] = row_end

    def save(self, terminal):
        """ 'contents-changed' callback """
        last_saved_col = self.loggers[terminal]["col"]
        last_saved_row = self.loggers[terminal]["row"]
        (col, row) = terminal.get_cursor_position()
        # Save only when buffer is nearly full,
        # for the sake of efficiency
        if row - last_saved_row < terminal.get_row_count():
            return
        self.write_content(terminal, last_saved_row, last_saved_col, row, col)
        
    def start_logger(self, widget, terminal):
        """ Handle menu item callback by saving text to a file"""
        vte_terminal = terminal.get_vte()
        if self._unloaded or vte_terminal is None or vte_terminal in self.loggers:
            return
        savedialog = Gtk.FileChooserDialog(title=_("Save Log File As"),
                                           action=self.dialog_action,
                                           buttons=self.dialog_buttons)
        savedialog.set_transient_for(widget.get_toplevel())
        savedialog.set_do_overwrite_confirmation(True)
        savedialog.set_local_only(True)
        savedialog.show_all()
        try:
            if savedialog.run() != Gtk.ResponseType.OK:
                return
            # The dialog runs its own GTK loop, so the terminal can close first.
            if (self._unloaded or terminal.get_vte() is not vte_terminal or
                    vte_terminal in self.loggers):
                return
            logfile = os.path.join(savedialog.get_current_folder(), savedialog.get_filename())
            col, row = vte_terminal.get_cursor_position()
            fd = open(logfile, 'w+')
            try:
                handler_id = vte_terminal.connect('contents-changed', self.save)
            except Exception:
                fd.close()
                raise
            self.loggers[vte_terminal] = {
                'filepath': logfile, 'handler_id': handler_id, 'fd': fd,
                'col': col, 'row': row,
            }
        except Exception as ex:
            error = Gtk.MessageDialog(None, Gtk.DialogFlags.MODAL, Gtk.MessageType.ERROR,
                                      Gtk.ButtonsType.OK, str(ex))
            error.set_transient_for(savedialog)
            try:
                error.run()
            finally:
                error.destroy()
        finally:
            savedialog.destroy()

    def stop_logger(self, _widget, terminal):
        self._stop_logger(terminal.get_vte())

    def detach_terminal(self, terminal):
        self._stop_logger(terminal.get_vte())

    def unload(self):
        self._unloaded = True
        for vte_terminal in list(self.loggers):
            try:
                self._stop_logger(vte_terminal)
            except Exception as ex:
                err('Logger::unload: %s' % ex)

    def _stop_logger(self, vte_terminal):
        entry = self.loggers.get(vte_terminal)
        if entry is None:
            return
        try:
            col, row = vte_terminal.get_cursor_position()
            if (entry['col'], entry['row']) != (col, row):
                self.write_content(vte_terminal, entry['row'], entry['col'], row, col)
        finally:
            self.loggers.pop(vte_terminal, None)
            try:
                if entry['handler_id']:
                    vte_terminal.disconnect(entry['handler_id'])
            finally:
                entry['fd'].close()
