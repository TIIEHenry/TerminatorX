from gi.repository import Gtk

from terminatorlib.translation import _
import terminatorlib.plugin as plugin

AVAILABLE = ['CurrDirOpen']


class CurrDirOpen(plugin.MenuItem):
    capabilities = ['terminal_menu']
    config = None

    def callback(self, menuitems, menu, terminal):
        cwd = terminal.get_cwd()

        menuitem = Gtk.ImageMenuItem(_('Open current directory'))
        image = Gtk.Image()
        image.set_from_icon_name('folder', Gtk.IconSize.MENU)
        menuitem.set_image(image)
        menuitem.set_always_show_image(True)
        menuitem.connect("activate", lambda _item: terminal.open_url("file://" + cwd))

        menuitems.append(menuitem)
