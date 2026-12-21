import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "Icons.js" as Icons

// Shown when the app starts without --library: which library to open.
ApplicationWindow {
    id: win
    width: 640
    height: 560
    minimumWidth: 520
    minimumHeight: 420
    visible: true
    title: "Photo Library – choose a library"
    color: Theme.bg
    font.family: Theme.fontFamily
    font.pixelSize: 14
    palette.accent: Theme.accent
    palette.highlight: Theme.accent
    palette.window: Theme.bg
    palette.windowText: Theme.text

    property string newFolder: ""

    FolderDialog {
        id: existingDialog
        title: "Choose a library folder"
        onAccepted: picker.addExisting(selectedFolder.toString())
    }
    FolderDialog {
        id: newDialog
        title: "Choose an empty folder for the new library"
        onAccepted: { win.newFolder = selectedFolder.toString(); newName.text = ""; newPopup.open() }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 28
        spacing: 16

        RowLayout {
            spacing: 12
            Icon { path: Icons.logo; size: 28; color: Theme.accent }
            Label { text: "Choose a library"; font.pixelSize: 24; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
        }
        Label {
            Layout.fillWidth: true
            text: "Each library has its own photos, tags, albums, print queue and backup drives."
            color: Theme.textDim
            wrapMode: Text.WordWrap
        }

        ListView {
            id: list
            objectName: "libraryList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            model: picker.libraries
            focus: true
            keyNavigationEnabled: true
            ScrollBar.vertical: ScrollBar { }
            Keys.onReturnPressed: if (currentItem) currentItem.clicked()

            delegate: AbstractButton {
                id: card
                required property var modelData
                required property int index
                width: ListView.view ? ListView.view.width - 4 : 0
                height: 68
                hoverEnabled: true
                enabled: modelData.available
                Accessible.name: "Open " + modelData.name
                onClicked: picker.open(modelData.path)
                background: Rectangle {
                    radius: 8
                    color: card.hovered || card.ListView.isCurrentItem ? Theme.hover : Theme.card
                    border.color: card.visualFocus || card.ListView.isCurrentItem ? Theme.accent : Theme.border
                }
                contentItem: RowLayout {
                    spacing: 14
                    Icon { Layout.leftMargin: 6; path: Icons.albums; size: 22; color: card.enabled ? Theme.accent : Theme.off }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Label { text: card.modelData.name; font.pixelSize: 16; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: card.modelData.path; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle; Layout.fillWidth: true }
                    }
                    Label { text: card.modelData.detail; font.pixelSize: 12; color: Theme.textDim }
                    FlatButton {
                        id: more
                        text: "…"
                        tip: "Rename or remove from this list"
                        enabled: true
                        onClicked: menu.popup(more, 0, more.height)
                        Menu {
                            id: menu
                            MenuItem {
                                text: "Rename…"
                                enabled: card.modelData.available
                                onTriggered: { renamePopup.path = card.modelData.path; renameField.text = card.modelData.name; renamePopup.open() }
                            }
                            MenuItem {
                                text: "Remove from this list"
                                onTriggered: picker.forget(card.modelData.path)
                            }
                        }
                    }
                }
            }

            Label {
                anchors.centerIn: parent
                visible: list.count === 0
                width: parent.width - 40
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: Theme.textDim
                text: "No libraries yet. Make a new one in an empty folder, or add a library folder you already have."
            }
        }

        Label {
            objectName: "pickerError"
            Layout.fillWidth: true
            visible: picker.error !== ""
            text: picker.error
            color: Theme.warn
            wrapMode: Text.WordWrap
        }

        RowLayout {
            spacing: 8
            FlatButton { variant: "accent"; text: "New library…"; onClicked: newDialog.open() }
            FlatButton { variant: "field"; text: "Add existing library…"; onClicked: existingDialog.open() }
            Item { Layout.fillWidth: true }
            Label { text: "Removing a library from the list never touches its files."; font.pixelSize: 12; color: Theme.off }
        }
    }

    Popup {
        id: newPopup
        objectName: "newLibraryPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: 420
        padding: 20
        onOpened: newName.forceActiveFocus()
        background: Rectangle { radius: 8; color: "#2c2c2c"; border.color: "#3d3d3d" }
        contentItem: ColumnLayout {
            spacing: 10
            Label { text: "Name the new library"; font.pixelSize: 16; font.weight: Font.DemiBold }
            Label { text: win.newFolder.replace(/^file:\/\/\//, ""); font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle; Layout.fillWidth: true }
            TextField { id: newName; Layout.fillWidth: true; placeholderText: "e.g. Prajakta"; onAccepted: newPopup.createIt() }
            RowLayout {
                Item { Layout.fillWidth: true }
                FlatButton { variant: "field"; text: "Cancel"; onClicked: newPopup.close() }
                FlatButton { variant: "accent"; text: "Create"; onClicked: newPopup.createIt() }
            }
        }
        function createIt() { if (picker.create(win.newFolder, newName.text) === "") newPopup.close() }
    }

    Popup {
        id: renamePopup
        property string path: ""
        modal: true
        anchors.centerIn: Overlay.overlay
        width: 380
        padding: 20
        onOpened: { renameField.selectAll(); renameField.forceActiveFocus() }
        background: Rectangle { radius: 8; color: "#2c2c2c"; border.color: "#3d3d3d" }
        contentItem: ColumnLayout {
            spacing: 10
            Label { text: "Library name"; font.pixelSize: 16; font.weight: Font.DemiBold }
            TextField { id: renameField; Layout.fillWidth: true; onAccepted: renamePopup.save() }
            RowLayout {
                Item { Layout.fillWidth: true }
                FlatButton { variant: "field"; text: "Cancel"; onClicked: renamePopup.close() }
                FlatButton { variant: "accent"; text: "Save"; onClicked: renamePopup.save() }
            }
        }
        function save() { if (picker.rename(path, renameField.text) === "") close() }
    }
}
