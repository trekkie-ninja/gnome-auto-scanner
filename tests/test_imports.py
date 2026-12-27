def test_tray_stack_imports_without_gi():
    import gnome_auto_scanner.tray as tray
    import gnome_auto_scanner.notify as notify
    import gnome_auto_scanner.sni as sni
    import gnome_auto_scanner.dbusmenu as dbusmenu

    assert tray.APP_ID == "gnome-auto-scanner"
    assert notify.NOTIFY_NAME == "org.freedesktop.Notifications"
    assert sni.SNI_INTERFACE == "org.kde.StatusNotifierItem"
    assert dbusmenu.DBUSMENU_INTERFACE == "com.canonical.dbusmenu"
