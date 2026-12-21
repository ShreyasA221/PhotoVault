import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

Rectangle {
    id: root
    property string section: "timeline"
    signal navigate(string name)
    signal openSmartAlbum(int searchId)

    color: Theme.chrome
    Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.border }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        anchors.topMargin: 16
        anchors.bottomMargin: 16
        spacing: 4

        // Which library this is, and the way back to the library picker
        AbstractButton {
            id: libSwitch
            objectName: "switchLibrary"
            Layout.fillWidth: true
            Layout.bottomMargin: 10
            implicitHeight: 48
            hoverEnabled: true
            Accessible.name: "Library " + library.libraryName + ". Switch library"
            onClicked: appSettings.switchLibrary()
            ToolTip.visible: hovered
            ToolTip.delay: 500
            ToolTip.text: "Switch to another library"
            background: Rectangle {
                radius: 6
                color: libSwitch.hovered ? Theme.hover : "transparent"
                border.width: libSwitch.visualFocus ? 2 : 0
                border.color: Theme.accent
            }
            contentItem: RowLayout {
                spacing: 10
                Icon { Layout.leftMargin: 8; path: library.readOnly ? Icons.drive : Icons.logo; size: 20; color: Theme.accent }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    Label { text: library.libraryName; font.pixelSize: 15; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
                    Label {
                        text: library.readOnly ? "Backup copy · view only" : "Switch library"
                        font.pixelSize: 11
                        color: library.readOnly ? Theme.warn : Theme.textDim
                        Layout.fillWidth: true
                    }
                }
                Icon { Layout.rightMargin: 6; path: Icons.chevronDown; size: 14; color: Theme.textDim; strokeWidth: 2 }
            }
        }

        NavItem { text: "Timeline"; iconPath: Icons.timeline; active: root.section === "timeline"; onClicked: root.navigate("timeline") }
        NavItem { text: "Albums"; iconPath: Icons.albums; active: root.section === "albums"; onClicked: root.navigate("albums") }
        NavItem { text: "People"; iconPath: Icons.people; active: root.section === "people"; onClicked: root.navigate("people") }
        NavItem { text: "Places"; iconPath: Icons.places; active: root.section === "places"; onClicked: root.navigate("places") }
        NavItem { text: "Videos"; iconPath: Icons.videos; active: root.section === "videos"; onClicked: root.navigate("videos") }
        NavItem {
            text: "Print queue"
            iconPath: Icons.printer
            active: root.section === "prints"
            badge: library.printQueueCount
            Accessible.name: "Print queue, " + library.printQueueCount + " photos"
            onClicked: root.navigate("prints")
        }

        Label {
            Layout.topMargin: 20
            Layout.leftMargin: 12
            Layout.bottomMargin: 6
            text: "Smart albums"
            font.pixelSize: 12
            font.weight: Font.DemiBold
            color: Theme.textDim
        }
        Repeater {
            model: library.savedSearches
            delegate: NavItem {
                id: smart
                required property var modelData
                text: modelData.name
                active: root.section === "timeline" && library.activeSavedSearch === modelData.id
                ToolTip.visible: hovered && modelData.description !== ""
                ToolTip.text: modelData.description
                ToolTip.delay: 600
                onClicked: root.openSmartAlbum(modelData.id)
                TapHandler {
                    acceptedButtons: Qt.RightButton
                    onTapped: smartMenu.popup()
                }
                Keys.onMenuPressed: smartMenu.popup(smart, 0, smart.height)
                Menu {
                    id: smartMenu
                    MenuItem {
                        text: "Rename…"
                        onTriggered: { renameDialog.searchId = smart.modelData.id; renameField.text = smart.modelData.name; renameDialog.open() }
                    }
                    MenuItem { text: "Delete"; onTriggered: library.deleteSavedSearch(smart.modelData.id) }
                }
            }
        }
        Label {
            visible: library.savedSearches.length === 0
            Layout.leftMargin: 12
            Layout.fillWidth: true
            text: "Search, then Save as smart album"
            font.pixelSize: 12
            color: Theme.off
            wrapMode: Text.WordWrap
        }

        Item { Layout.fillHeight: true; Layout.minimumHeight: 24 }

        FlatButton {
            visible: !library.readOnly  // a backup copy on a drive is view only
            Layout.fillWidth: true
            implicitHeight: 40
            variant: "accent"
            text: importer.busy && importer.step === "moving" ? "Importing…" : "Import from Inbox"
            iconPath: Icons.importIcon
            tip: importer.dumpEntries > 0 ? "Photos and videos are waiting in " + importer.dumpPath
                                          : "Drop folders into " + importer.dumpPath + ", then import them"
            onClicked: { importer.refreshDump(); root.navigate("import") }
        }

        // Backup status card: click for the Backup page
        AbstractButton {
            id: backupCard
            Layout.fillWidth: true
            Layout.topMargin: 12
            implicitHeight: backupCol.implicitHeight + 24
            hoverEnabled: true
            Accessible.name: "Backup status. Open backup settings"
            onClicked: root.navigate("backup")
            background: Rectangle {
                radius: 8
                color: root.section === "backup" || backupCard.hovered ? "#2c2c2c" : Theme.card
                border.color: backupCard.visualFocus ? Theme.accent : "#333333"
            }

            contentItem: ColumnLayout {
                id: backupCol
                spacing: 10
                anchors.fill: parent
                anchors.margins: 12
                RowLayout {
                    Label { Layout.fillWidth: true; text: "Backup"; font.pixelSize: 12; font.weight: Font.DemiBold; color: Theme.textStrong }
                    Label { visible: backup.busy; text: Math.round(backup.progress * 100) + "%"; font.pixelSize: 12; color: Theme.accent }
                }
                Repeater {
                    model: backup.drives
                    delegate: RowLayout {
                        required property var modelData
                        spacing: 8
                        Rectangle {
                            width: 8; height: 8; radius: 4
                            color: modelData.stale ? Theme.warn : modelData.connected ? Theme.good : Theme.off
                        }
                        Label { Layout.fillWidth: true; text: modelData.label; font.pixelSize: 12; elide: Text.ElideRight }
                        Label {
                            text: modelData.lastSync === "Never synced" ? "Never synced" : "Synced " + modelData.lastSync.toLowerCase()
                            font.pixelSize: 12
                            color: modelData.stale ? Theme.warn : Theme.textDim
                        }
                    }
                }
                Label {
                    visible: backup.drives.length === 0
                    Layout.fillWidth: true
                    text: "No backup drives set up yet"
                    font.pixelSize: 12
                    color: Theme.textDim
                    wrapMode: Text.WordWrap
                }
                Label {
                    visible: backup.anyStale && backup.drives.length > 0
                    Layout.fillWidth: true
                    text: "A drive is out of date (never synced, or over 60 days). Plug it in and sync."
                    font.pixelSize: 11
                    color: Theme.warn
                    wrapMode: Text.WordWrap
                }
            }
        }
    }

    Dialog {
        id: renameDialog
        property int searchId: -1
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        background: Rectangle { color: Theme.field; radius: 8; border.color: "#3d3d3d" }
        title: "Rename smart album"
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: { renameField.selectAll(); renameField.forceActiveFocus() }
        TextField { id: renameField; width: 300; onAccepted: renameDialog.accept() }
        onAccepted: library.renameSavedSearch(searchId, renameField.text)
    }
}
