// Ekran Alıntısı — pencere listesi köprüsü.
// GNOME Wayland'de pencere geometrisi yalnız kabuk (shell) içinden okunabildiği için
// görünür pencereleri JSON olarak D-Bus'a açar: com.ekranalintisi.Windows.List → string
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';

const IFACE_XML = `<node>
  <interface name="com.ekranalintisi.Windows">
    <method name="List">
      <arg type="s" direction="out" name="json"/>
    </method>
  </interface>
</node>`;

export default class EaWindowListExtension extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE_XML, this);
        this._dbus.export(Gio.DBus.session, '/com/ekranalintisi/Windows');
    }

    disable() {
        if (this._dbus) {
            this._dbus.unexport();
            this._dbus = null;
        }
    }

    List() {
        try {
            const ws = global.workspace_manager.get_active_workspace();
            const wins = global.display.sort_windows_by_stacking(global.display.list_all_windows()).reverse();
            const out = [];
            for (const w of wins) {
                if (!w.is_on_all_workspaces() && w.get_workspace() !== ws)
                    continue;
                if (w.minimized)
                    continue;
                if (w.is_skip_taskbar && w.is_skip_taskbar())
                    continue;
                const t = w.get_window_type();
                if (t !== Meta.WindowType.NORMAL && t !== Meta.WindowType.DIALOG &&
                    t !== Meta.WindowType.MODAL_DIALOG && t !== Meta.WindowType.UTILITY)
                    continue;
                const r = w.get_frame_rect();
                if (r.width < 32 || r.height < 32)
                    continue;
                out.push({
                    id: w.get_id(),
                    title: w.get_title() || '',
                    cls: w.get_wm_class() || '',
                    app: w.get_wm_class_instance() || '',
                    x: r.x, y: r.y, w: r.width, h: r.height,
                });
            }
            return JSON.stringify(out);
        } catch (e) {
            return JSON.stringify([]);
        }
    }
}
