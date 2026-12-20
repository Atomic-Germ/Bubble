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

        // ── Environment sharing ──────────────────────────────────────────
        // What of this desktop reaches Bubble's context on every wake.
        // Window titles are environment text: whatever can put words in a
        // title (a document, a tab, a filename) can write into her senses.
        const envGroup = new Adw.PreferencesGroup({
            title:       _('What Bubble Senses'),
            description: _('Environment written into her context each wake. Narrow it if any of it should not reach her.'),
        });

        const windowRow = new Adw.SwitchRow({
            title:    _('Active window title'),
            subtitle: _('The focused window’s title — documents, tabs and filenames all land here'),
            active:   settings.get_boolean('share-window-title'),
        });
        settings.bind('share-window-title', windowRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        envGroup.add(windowRow);

        const datetimeRow = new Adw.SwitchRow({
            title:    _('Date and time'),
            subtitle: _('Her sense of when it is'),
            active:   settings.get_boolean('share-datetime'),
        });
        settings.bind('share-datetime', datetimeRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        envGroup.add(datetimeRow);

        const detailValues = ['full', 'reduced', 'minimal'];
        const detailRow = new Adw.ComboRow({
            title:    _('Context detail'),
            subtitle: _('Full: everything she can sense. Reduced: fullness and body only. Minimal: none of it'),
            model:    Gtk.StringList.new(['Full', 'Reduced', 'Minimal']),
            selected: Math.max(0, detailValues.indexOf(settings.get_string('context-detail'))),
        });
        detailRow.connect('notify::selected', () => {
            settings.set_string('context-detail', detailValues[detailRow.selected] ?? 'full');
        });
        envGroup.add(detailRow);

        // ── Proactive nudges ─────────────────────────────────────────────
        const nudgeGroup = new Adw.PreferencesGroup({
            title:       _('Proactive Nudges'),
            description: _('Bubble may reach out on her own after quiet stretches.'),
        });

        const nudgeRow = new Adw.SwitchRow({
            title:    _('Allow nudges'),
            subtitle: _('She may open a moment on her own after silence'),
            active:   settings.get_boolean('nudge-enabled'),
        });
        settings.bind('nudge-enabled', nudgeRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        nudgeGroup.add(nudgeRow);

        const idleRow = new Adw.SpinRow({
            title:      _('Idle minutes before a nudge'),
            adjustment: new Gtk.Adjustment({
                lower: 1, upper: 480, step_increment: 1, page_increment: 10,
                value: settings.get_int('nudge-idle-minutes'),
            }),
        });
        settings.bind('nudge-idle-minutes', idleRow, 'value', Gio.SettingsBindFlags.DEFAULT);
        nudgeGroup.add(idleRow);

        page.add(kbGroup);
        page.add(envGroup);
        page.add(nudgeGroup);
        page.add(avatarGroup);
        page.add(daemonGroup);
        window.add(page);
    }
}
