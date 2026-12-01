// prefs.js — Bubble Extension Preferences (GNOME 45+)

import Adw from 'gi://Adw';
import Gtk from 'gi://Gtk';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {
    ExtensionPreferences,
    gettext as _,
} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

export default class BubblePreferences extends ExtensionPreferences {

    _callDaemon(method, parameters) {
        try {
            Gio.DBus.session.call(
                'com.bubble.Daemon',
                '/com/bubble/Daemon',
                'com.bubble.Daemon',
                method,
                parameters,
                null,
                Gio.DBusCallFlags.NONE,
                2000,
                null,
                null,
            );
        } catch (e) {
            console.error(`[Bubble prefs] D-Bus ${method} failed: ${e}`);
        }
    }

    fillPreferencesWindow(window) {
        const settings = this.getSettings();

        const page = new Adw.PreferencesPage({
            title:     _('General'),
            icon_name: 'preferences-system-symbolic',
        });

        // ── Keyboard shortcut ──────────────────────────────────────────────
        const kbGroup = new Adw.PreferencesGroup({
            title:       _('Keyboard Shortcut'),
            description: _('Shortcut to toggle the chat bubble.'),
        });

        const currentBinding = settings.get_strv('bubble-toggle')[0] ?? '(none)';

        const kbRow = new Adw.ActionRow({
            title:    _('Toggle Bubble'),
            subtitle: currentBinding,
        });

        const copyBtn = new Gtk.Button({
            label:        _('Copy gsettings command'),
            valign:       Gtk.Align.CENTER,
            css_classes:  ['flat'],
        });
        copyBtn.connect('clicked', () => {
            const cmd =
                `gsettings set org.gnome.shell.extensions.bubble ` +
                `bubble-toggle "['<Super>b']"`;
            const display = copyBtn.get_display();
            display.get_clipboard().set(cmd);
        });
        kbRow.add_suffix(copyBtn);

        kbGroup.add(kbRow);

        const hint = new Adw.ActionRow({
            title: _('To change the shortcut, run in a terminal:'),
        });
        const hintLabel = new Gtk.Label({
            label:        `gsettings set org.gnome.shell.extensions.bubble bubble-toggle "['&lt;Super&gt;b']"`,
            wrap:         true,
            use_markup:   true,
            halign:       Gtk.Align.START,
            css_classes:  ['caption', 'dim-label'],
            selectable:   true,
        });
        hint.add_suffix(hintLabel);
        kbGroup.add(hint);

        // ── Daemon info ────────────────────────────────────────────────────
        const daemonGroup = new Adw.PreferencesGroup({
            title:       _('Daemon'),
            description: _('The Bubble daemon bridges the extension to FastFlowLM.'),
        });

        const daemonRow = new Adw.ActionRow({
            title:    _('Service name'),
            subtitle: _('bubble.service  (systemd user service)'),
        });

        const startBtn = new Gtk.Button({
            label:       _('systemctl --user start bubble'),
            valign:      Gtk.Align.CENTER,
            css_classes: ['flat'],
        });
        startBtn.connect('clicked', () => {
            try {
                const proc = Gio.Subprocess.new(
                    ['systemctl', '--user', 'start', 'bubble'],
                    Gio.SubprocessFlags.NONE,
                );
                proc.wait_async(null, null);
            } catch (e) {
                console.error(`[Bubble prefs] ${e}`);
            }
        });
        daemonRow.add_suffix(startBtn);
        daemonGroup.add(daemonRow);

        const portRow = new Adw.ActionRow({
            title:    _('FastFlowLM port'),
            subtitle: _('Default 52625 — override with $OFLM_SERVE_PORT in the service environment.'),
        });
        daemonGroup.add(portRow);

        // ── Avatars ───────────────────────────────────────────────────────
        const avatarGroup = new Adw.PreferencesGroup({
            title:       _('Avatars'),
            description: _('Give yourself and Bubble a face. The model avatar is a 2x2 chibi grid: excited, dreaming, neutral, thoughtful.'),
        });

        const userAvatarRow = new Adw.ActionRow({
            title:    _('Your avatar'),
            subtitle: settings.get_string('user-avatar-path') || _('No image selected'),
        });

        const pickUserBtn = new Gtk.Button({
            label:       _('Choose image'),
            valign:      Gtk.Align.CENTER,
            css_classes: ['flat'],
        });
        pickUserBtn.connect('clicked', () => {
            const dialog = new Gtk.FileDialog({ title: _('Choose your avatar') });
            const filter = new Gtk.FileFilter();
            filter.set_name(_('Images'));
            filter.add_mime_type('image/png');
            filter.add_mime_type('image/jpeg');
            filter.add_mime_type('image/webp');
            filter.add_mime_type('image/gif');
            const filters = Gio.ListStore.new(Gtk.FileFilter.$gtype);
            filters.append(filter);
            dialog.set_filters(filters);
            dialog.open(window, null, (_d, res) => {
                try {
                    const file = dialog.open_finish(res);
                    const path = file?.get_path();
                    if (!path) return;
                    settings.set_string('user-avatar-path', path);
                    userAvatarRow.subtitle = path;
                    this._callDaemon('SetUserAvatar', new GLib.Variant('(s)', [path]));
                } catch (_e) {
                    // User cancelled or dialog failed.
                }
            });
        });

        const clearUserBtn = new Gtk.Button({
            label:       _('Clear'),
            valign:      Gtk.Align.CENTER,
            css_classes: ['flat'],
        });
        clearUserBtn.connect('clicked', () => {
            settings.set_string('user-avatar-path', '');
            userAvatarRow.subtitle = _('No image selected');
            this._callDaemon('ClearUserAvatar', null);
        });

        userAvatarRow.add_suffix(pickUserBtn);
        userAvatarRow.add_suffix(clearUserBtn);
        avatarGroup.add(userAvatarRow);

        const modelAvatarRow = new Adw.ActionRow({
            title:    _('Bubble avatar'),
            subtitle: _('Created by the model when it asks, or on demand here.'),
        });
        const createModelBtn = new Gtk.Button({
            label:       _('Create'),
            valign:      Gtk.Align.CENTER,
            css_classes: ['flat'],
        });
        createModelBtn.connect('clicked', () => {
            this._callDaemon('CreateModelAvatar', new GLib.Variant('(s)', ['']));
        });
        const clearModelBtn = new Gtk.Button({
            label:       _('Clear'),
            valign:      Gtk.Align.CENTER,
            css_classes: ['flat'],
        });
        clearModelBtn.connect('clicked', () => {
            this._callDaemon('ClearModelAvatar', null);
        });
        modelAvatarRow.add_suffix(createModelBtn);
        modelAvatarRow.add_suffix(clearModelBtn);
        avatarGroup.add(modelAvatarRow);

        page.add(kbGroup);
        page.add(avatarGroup);
        page.add(daemonGroup);
        window.add(page);
    }
}
