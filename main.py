"""课序 · CourseDeck 的 Windows 桌面入口。"""

import hashlib
import os
import sys

from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, QSettings, QTranslator
from PySide6.QtGui import QAction
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QMenu, QMessageBox, QSystemTrayIcon,
)

from i18n import DEFAULT_LANGUAGE, set_language, tr
from storage import DEFAULT_PATH, import_backup, load_schedule, save_schedule
from ui.main_window import MainWindow
from ui.theme import DEFAULT_THEME, THEME_KEY, apply_application_theme
from ui.widgets import brand_icon


def open_data():
    try:
        return load_schedule()
    except (ValueError, OSError) as error:
        choice = QMessageBox.question(None, tr("app.read_failed"),
            tr("app.recover_prompt", error=error, path=DEFAULT_PATH),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if choice == QMessageBox.StandardButton.Yes:
            path, _ = QFileDialog.getOpenFileName(None, tr("app.select_backup"), "", tr("app.backup_filter"))
            if path:
                try:
                    data = import_backup(path)
                    save_schedule(data)
                    return data
                except (OSError, ValueError) as recovery_error:
                    QMessageBox.critical(None, tr("app.recovery_failed"), str(recovery_error))
        return None


def apply_language(app, translator, language):
    set_language(language)
    locale = QLocale(language)
    QLocale.setDefault(locale)
    if language == DEFAULT_LANGUAGE and not translator.isEmpty():
        app.installTranslator(translator)
    else:
        app.removeTranslator(translator)
    app.setApplicationDisplayName(tr("app.name"))
    return locale


class Tray:
    def __init__(self, app, window):
        self.app = app
        self.window = window
        self.icon = QSystemTrayIcon(brand_icon(), window)
        window.windowIconChanged.connect(self.icon.setIcon)
        window.windowIconChanged.connect(app.setWindowIcon)
        self.menu = QMenu()
        self.toggle_action = QAction(self.menu)
        self.toggle_action.triggered.connect(self.toggle_visible)
        self.menu.addAction(self.toggle_action)
        self.mode_action = self.menu.addAction("", window.toggle_widget)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("", self.quit)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.activate)
        self.menu.aboutToShow.connect(self.update_labels)
        self.update_labels()
        self.notified = False
        window.trayHidden.connect(self.notify)
        window.tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        if window.tray_available:
            self.icon.show()
            app.setQuitOnLastWindowClosed(False)

    def update_labels(self):
        visible = self.window.isVisible() and not self.window.isMinimized()
        self.icon.setToolTip(tr("app.title"))
        self.toggle_action.setText(tr("tray.hide" if visible else "tray.show"))
        self.mode_action.setText(tr("widget.return" if self.window.widget_mode else "tray.widget"))
        self.quit_action.setText(tr("tray.quit"))

    def toggle_visible(self):
        if self.window.isVisible() and not self.window.isMinimized():
            self.window.hide()
        else:
            self.window.show_from_tray()

    def activate(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_visible()

    def notify(self):
        if not self.notified and self.icon.supportsMessages():
            self.icon.showMessage(tr("tray.hidden_title"), tr("tray.hidden_body"),
                                  QSystemTrayIcon.MessageIcon.Information, 2200)
            self.notified = True

    def quit(self):
        self.window.exiting = True
        self.icon.hide()
        self.app.quit()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("CourseDeck")
    settings = QSettings(str(DEFAULT_PATH.with_name("window.ini")), QSettings.Format.IniFormat)
    apply_application_theme(app, settings.value(THEME_KEY, DEFAULT_THEME, type=str))
    translator = QTranslator(app)
    translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    locale = apply_language(app, translator, DEFAULT_LANGUAGE)
    app.setWindowIcon(brand_icon())
    try:
        DEFAULT_PATH.parent.mkdir(exist_ok=True, parents=True)
    except OSError as error:
        QMessageBox.critical(None, tr("app.cannot_write"), str(error))
        return 1
    # 同一数据目录只允许一个编辑进程。再次启动时唤回已有窗口。
    key = hashlib.sha256(os.path.normcase(str(DEFAULT_PATH)).encode()).hexdigest()[:24]
    server_name = "CourseDeck-" + key
    lock = QLockFile(str(DEFAULT_PATH.with_suffix(".lock")))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        socket = QLocalSocket()
        socket.connectToServer(server_name)
        if socket.waitForConnected(1200):
            socket.disconnectFromServer()
            return 0
        QMessageBox.warning(None, tr("app.start_failed"), tr("app.lock_failed"))
        return 1
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    QLocalServer.removeServer(server_name)
    server.listen(server_name)
    try:
        data = open_data()
        if data is None:
            return 1
        if data.settings.language != DEFAULT_LANGUAGE:
            locale = apply_language(app, translator, data.settings.language)
        window = MainWindow(data)
        window.setLocale(locale)
        tray = Tray(app, window)

        def update_language(language):
            window.setLocale(apply_language(app, translator, language))
            tray.update_labels()

        def activate_existing():
            while server.hasPendingConnections():
                peer = server.nextPendingConnection()
                peer.disconnectFromServer()
                peer.deleteLater()
            window.activate_from_launch()

        window.languageChanged.connect(update_language)
        server.newConnection.connect(activate_existing)
        app.aboutToQuit.connect(tray.icon.hide)
        app.aboutToQuit.connect(window.save_window_geometry)
        app.aboutToQuit.connect(window.layer.detach)
        window.show_at_startup()
        tray.update_labels()
        return app.exec()
    finally:
        server.close()
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
