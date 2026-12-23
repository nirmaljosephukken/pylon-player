"""The 1.9.1 settings in Preferences, kept out of dialogs.py: Interface (keep on top, pause when minimized,
holiday snow, thumbnail sheet size), Playback (jump lengths, finished files to the Recycle Bin, #107) and
Privacy (back up and restore settings and history)."""
import json
import os
import time

from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QMessageBox, QPushButton

from .thumb_sheet import SHEET_GRIDS
from .util import trash_word
from .window_more import AUTO_TRASH, JUMP_LONG, JUMP_SHORT, ON_TOP, jump_text

BACKUP_KIND = "pylon-backup"


def _combo(name, items, current, on_change):
    c = QComboBox()
    c.setObjectName(name)
    for value, label in items:
        c.addItem(label, value)
    c.setCurrentIndex(max(0, c.findData(current)))
    c.currentIndexChanged.connect(lambda _i: on_change(c.currentData()))
    return c


def interface_more(dlg, f):
    store = dlg.store
    form = QFormLayout()
    form.addRow("Keep Pylon on top", _combo("on_top", ON_TOP.items(), store.setting("on_top"),
                                            lambda v: store.set_setting("on_top", v)))
    form.addRow("Thumbnail sheet", _combo("sheet_grid", ((k, f"{c} × {r} pictures") for k, (c, r) in SHEET_GRIDS.items()),
                                          store.setting("sheet_grid"), lambda v: store.set_setting("sheet_grid", v)))
    form.addRow("Picture in picture size", _combo("pip_width", ((320, "Small"), (480, "Medium"), (640, "Large")),
                                                  store.setting("pip_width"), lambda v: store.set_setting("pip_width", v)))
    f.addLayout(form)
    line = QCheckBox("Show a thin progress line in picture in picture")
    line.setObjectName("pip_progress")
    line.setChecked(bool(store.setting("pip_progress")))
    line.toggled.connect(lambda v: store.set_setting("pip_progress", v))
    f.addWidget(line)
    mini = QCheckBox("Pause a video while Pylon is minimized, and carry on when it's back")
    mini.setObjectName("pause_minimized")
    mini.setToolTip("Music and audio only keep playing. Picture in picture isn't paused.")
    mini.setChecked(bool(store.setting("pause_minimized")))
    mini.toggled.connect(lambda v: store.set_setting("pause_minimized", v))
    f.addWidget(mini)
    snow = QCheckBox("Snow on the Home screen over the holidays (1 December to 6 January)")
    snow.setObjectName("holiday_snow")
    snow.setChecked(bool(store.setting("holiday_snow")))
    snow.toggled.connect(lambda v: (store.set_setting("holiday_snow", v), dlg.win.home.sync_snow()))
    f.addWidget(snow)


def playback_more(dlg, f):
    store = dlg.store
    form = QFormLayout()
    form.addRow("Left and Right jump", _combo("jump_short", ((s, jump_text(s)) for s in JUMP_SHORT),
                                              store.setting("jump_short"), lambda v: store.set_setting("jump_short", v)))
    form.addRow("Ctrl+Left and Ctrl+Right jump", _combo("jump_long", ((s, jump_text(s)) for s in JUMP_LONG),
                                                        store.setting("jump_long"), lambda v: store.set_setting("jump_long", v)))
    bin_box = _combo("auto_trash", AUTO_TRASH.items(), store.setting("auto_trash"), lambda v: _set_auto_trash(dlg, bin_box, v))
    bin_box.setToolTip(f"When a file plays right to the end, Pylon moves it to the {trash_word()} as it goes on to "
                       "the next one, to keep your drive tidy. Only files on this computer, never discs or streams. "
                       f"You can bring a file back from the {trash_word()}.")
    form.addRow(f"Finished files to the {trash_word()}", bin_box)
    f.addLayout(form)


def _set_auto_trash(dlg, box, value):
    if value and not dlg.store.setting("auto_trash"):
        ok = QMessageBox.question(
            dlg, f"Finished files to the {trash_word()}",
            f"Every {'file' if value == 'all' else 'video'} that plays to the end will be moved to the {trash_word()} "
            f"as Pylon goes on to the next one. You can bring files back from the {trash_word()} until you empty it."
            "\n\nTurn this on?") == QMessageBox.Yes
        if not ok:
            box.blockSignals(True)
            box.setCurrentIndex(max(0, box.findData("")))
            box.blockSignals(False)
            return
    dlg.store.set_setting("auto_trash", value)


def privacy_more(dlg, f):
    row = QHBoxLayout()
    out = QPushButton("Back up settings and history…")
    out.setObjectName("backup_export")
    out.setToolTip("Saves your settings, shortcuts, library folders, playlists, streams, bookmarks, presets "
                   "and history in one file, to keep or to move to another computer.")
    out.clicked.connect(lambda: export_backup(dlg))
    inp = QPushButton("Restore from a backup…")
    inp.setObjectName("backup_import")
    inp.clicked.connect(lambda: import_backup(dlg))
    row.addWidget(out)
    row.addWidget(inp)
    row.addStretch(1)
    f.addLayout(row)


def backup_data(store) -> dict:
    data = json.loads(json.dumps(store.data))          # a copy, as it would be saved
    for k in ("opensubtitles_password",):
        data.get("settings", {}).pop(k, None)           # a password doesn't go into a file you may share
    return {"kind": BACKUP_KIND, "version": 1, "made": time.strftime("%Y-%m-%d %H:%M"), "data": data}


def write_backup(store, path: str):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(backup_data(store), fh, ensure_ascii=False, indent=1)


def read_backup(path: str) -> dict:
    """The data in a backup file; ValueError if it isn't one."""
    with open(path, encoding="utf-8") as fh:
        b = json.load(fh)
    if not isinstance(b, dict) or b.get("kind") != BACKUP_KIND or not isinstance(b.get("data"), dict):
        raise ValueError("This isn't a Pylon backup")
    return b["data"]


def restore(store, data: dict):
    """Put a backup's data in place of the current one (keeping the current OpenSubtitles password)."""
    keep = store.setting("opensubtitles_password")
    for k in list(store.data):
        if k in data and k != "settings":
            store.data[k] = type(store.data[k])()
    store._merge(data)
    store.data["settings"]["opensubtitles_password"] = keep
    store.save_now()


def export_backup(dlg):
    name = f"Pylon backup {time.strftime('%Y-%m-%d')}.json"
    path, _ = QFileDialog.getSaveFileName(dlg, "Back up settings and history", os.path.join(os.path.expanduser("~"), name),
                                          "Pylon backup (*.json)")
    if not path:
        return
    try:
        write_backup(dlg.store, path)
    except OSError as e:
        QMessageBox.warning(dlg, "Back up", f"Couldn't save the backup:\n{e}")
        return
    dlg.win.toast("Backup saved")


def import_backup(dlg):
    path, _ = QFileDialog.getOpenFileName(dlg, "Restore from a backup", os.path.expanduser("~"), "Pylon backup (*.json)")
    if not path:
        return
    try:
        data = read_backup(path)
    except (OSError, ValueError) as e:
        QMessageBox.warning(dlg, "Restore", f"Couldn't read the backup:\n{e}")
        return
    if QMessageBox.question(dlg, "Restore", "Replace your settings and history with the ones in this backup?"
                            "\n\nSome settings take effect the next time Pylon starts.") != QMessageBox.Yes:
        return
    restore(dlg.store, data)
    win = dlg.win
    win.apply_theme()
    win.install_shortcuts()
    win.library.refresh_library()
    win.library.refresh_streams()
    win.library.refresh_playlists()
    win.home.refresh()
    dlg.accept()
    win.toast("Backup restored")
