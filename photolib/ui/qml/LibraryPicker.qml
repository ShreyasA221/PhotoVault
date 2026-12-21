import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Shown when the app starts without --library: which library to open.
ApplicationWindow {
    id: win
    width: 640
    height: 560
    minimumWidth: 520
    minimumHeight: 420
    visible: true
    title: "Photos Library"
    color: Theme.bg
    font.family: Theme.fontFamily
    font.pixelSize: 14
    palette.accent: Theme.accent
    palette.highlight: Theme.accent
    palette.window: Theme.bg
    palette.windowText: Theme.text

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
            text: "Libraries in " + picker.collectionRoot + ". Each has its own photos, tags, albums, print queue and backup drives."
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
                height: 84
                hoverEnabled: true
                Accessible.name: "Open " + modelData.name
                onClicked: picker.open(modelData.path)
                background: Rectangle {
                    radius: 8
                    color: card.hovered ? Theme.hover : Theme.card
                    border.color: card.visualFocus || card.modelData.last ? Theme.accent : Theme.border
                }
                contentItem: RowLayout {
                    spacing: 14
                    Icon { Layout.leftMargin: 6; path: card.modelData.backupCopy ? Icons.drive : Icons.albums; size: 22; color: card.modelData.backupCopy ? Theme.textDim : Theme.accent }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Label { text: card.modelData.name; font.pixelSize: 16; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: card.modelData.path; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle; Layout.fillWidth: true }
                        Label { visible: text !== ""; text: card.modelData.detail; font.pixelSize: 12; color: card.modelData.backupCopy ? Theme.warn : Theme.textDim }
                    }
                    // photo and video counts, big enough to read at a glance
                    Repeater {
                        model: [{ n: card.modelData.photos, label: "photos", size: card.modelData.photoSize, icon: Icons.timeline },
                                { n: card.modelData.videos, label: "videos", size: card.modelData.videoSize, icon: Icons.videos }]
                        delegate: ColumnLayout {
                            required property var modelData
                            Layout.preferredWidth: 96
                            Layout.rightMargin: 6
                            spacing: 0
                            Label { Layout.alignment: Qt.AlignHCenter; text: modelData.n; font.pixelSize: 18; font.weight: Font.DemiBold }
                            RowLayout {
                                Layout.alignment: Qt.AlignHCenter
                                spacing: 4
                                Icon { path: modelData.icon; size: 12; color: Theme.textDim }
                                Label { text: modelData.label; font.pixelSize: 11; color: Theme.textDim }
                            }
                            Label { Layout.alignment: Qt.AlignHCenter; text: modelData.size; font.pixelSize: 11; color: Theme.textDim }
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
                text: "No libraries here yet. Make one with New library, e.g. Home or Prajakta Mobile."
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
            FlatButton { objectName: "newLibraryButton"; variant: "accent"; text: "New library…"; onClicked: { newName.text = ""; newPopup.open() } }
            FlatButton { variant: "field"; text: "Open folder"; onClicked: Qt.openUrlExternally("file:///" + picker.collectionRoot.replace(/\\/g, "/")) }
            Item { Layout.fillWidth: true }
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
            Label { text: "A folder with this name is made in " + picker.collectionRoot; font.pixelSize: 12; color: Theme.textDim; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            TextField { id: newName; Layout.fillWidth: true; placeholderText: "e.g. Prajakta Mobile"; onAccepted: newPopup.createIt() }
            RowLayout {
                Item { Layout.fillWidth: true }
                FlatButton { variant: "field"; text: "Cancel"; onClicked: newPopup.close() }
                FlatButton { variant: "accent"; text: "Create"; onClicked: newPopup.createIt() }
            }
        }
        function createIt() { if (picker.create(newName.text) === "") newPopup.close() }
    }
}
