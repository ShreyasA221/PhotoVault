import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Print queue (CLAUDE.md §13): queued photos, Export for the lab, Mark exported as printed.
Item {
    id: page
    signal pick()
    signal openItem(int itemId)

    Connections {
        target: prints
        function onOfferClear(count) {
            clearDialog.count = count
            clearDialog.open()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ---------------------------------------------------------- top bar
        Item {
            Layout.fillWidth: true
            implicitHeight: 68
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 24
                anchors.rightMargin: 24
                spacing: 12
                ColumnLayout {
                    spacing: 2
                    Label { text: "Print queue"; font.pixelSize: 20; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                    Label {
                        text: {
                            var parts = []
                            parts.push(prints.queuedCount === 1 ? "1 photo to export" : prints.queuedCount + " photos to export")
                            if (prints.exportedCount > 0)
                                parts.push(prints.exportedCount + " exported, waiting for the lab")
                            return parts.join(" · ")
                        }
                        font.pixelSize: 12
                        color: Theme.textDim
                    }
                }
                Item { Layout.fillWidth: true }
                FlatButton { visible: !library.readOnly; variant: "field"; iconPath: Icons.printer; text: "Pick prints"; tip: "Go through photos full screen, P to add"; onClicked: page.pick() }
                FlatButton { variant: "field"; iconPath: Icons.folder; text: "Open folder"; tip: prints.printFolder; onClicked: prints.openFolder() }
                FlatButton {
                    objectName: "markPrinted"
                    visible: prints.exportedCount > 0 && !library.readOnly
                    enabled: !prints.busy
                    variant: "field"
                    text: "Mark exported as printed"
                    tip: "Do this after collecting the prints from the lab"
                    onClicked: prints.markPrinted()
                }
                FlatButton {
                    visible: prints.busy
                    variant: "field"
                    text: "Stop"
                    onClicked: prints.stop()
                }
                FlatButton {
                    objectName: "exportButton"
                    visible: !library.readOnly
                    variant: "accent"
                    enabled: prints.queuedCount > 0 && !prints.busy
                    text: prints.busy ? "Exporting…" : "Export " + prints.queuedCount + (prints.queuedCount === 1 ? " photo" : " photos")
                    tip: "Copies print-ready JPEGs to " + prints.printFolder + ". The originals are not touched."
                    onClicked: prints.exportQueue()
                }
            }
        }

        // ---------------------------------------------------------- notes
        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 24
            Layout.rightMargin: 24
            Layout.topMargin: 12
            spacing: 8

            ColumnLayout {
                visible: prints.busy
                Layout.fillWidth: true
                spacing: 4
                ProgressBar { Layout.fillWidth: true; value: prints.progress }
                Label { text: prints.progressText; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle; Layout.fillWidth: true }
            }
            Label {
                visible: prints.message !== ""
                Layout.fillWidth: true
                text: prints.message
                wrapMode: Text.WordWrap
                color: prints.errors.length ? Theme.warn : Theme.textSoft
            }
            Repeater {
                model: prints.errors.slice(0, 10)
                delegate: Label {
                    required property string modelData
                    Layout.fillWidth: true
                    text: "• " + modelData
                    font.pixelSize: 12
                    color: Theme.textDim
                    elide: Text.ElideRight
                }
            }
            Rectangle {
                visible: prints.lowResCount > 0
                Layout.fillWidth: true
                implicitHeight: lowRow.implicitHeight + 16
                radius: 6
                color: "#3a3410"
                border.color: "#5c5214"
                RowLayout {
                    id: lowRow
                    anchors.fill: parent
                    anchors.margins: 8
                    anchors.leftMargin: 12
                    Label {
                        Layout.fillWidth: true
                        text: (prints.lowResCount === 1 ? "1 photo is" : prints.lowResCount + " photos are")
                              + " under " + prints.lowResLimit + " px on the long side and may print soft (often old WhatsApp images). They are marked below."
                        wrapMode: Text.WordWrap
                        font.pixelSize: 13
                        color: Theme.text
                    }
                }
            }
            Label {
                Layout.fillWidth: true
                text: "Exports go to " + prints.printFolder + " (change it in Backup and settings). Choose the print size at the lab."
                font.pixelSize: 12
                color: Theme.textDim
                elide: Text.ElideMiddle
            }
        }

        // ---------------------------------------------------------- photos
        GridView {
            id: grid
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: 24
            Layout.rightMargin: 8
            Layout.topMargin: 12
            clip: true
            model: prints.entries
            cellWidth: 196
            cellHeight: 232
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }

            delegate: Item {
                id: cell
                required property int itemId
                required property string status
                required property string filename
                required property string taken
                required property bool lowRes
                required property string sizeText
                width: grid.cellWidth
                height: grid.cellHeight

                ColumnLayout {
                    anchors.fill: parent
                    anchors.rightMargin: 12
                    anchors.bottomMargin: 12
                    spacing: 6

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 160
                        radius: 4
                        color: Theme.tilePlaceholder
                        clip: true
                        border.width: cell.lowRes ? 2 : 0
                        border.color: Theme.warn
                        Image {
                            anchors.fill: parent
                            anchors.margins: cell.lowRes ? 2 : 0
                            source: "image://thumb/" + cell.itemId
                            asynchronous: true
                            fillMode: Image.PreserveAspectCrop
                            sourceSize: Qt.size(320, 320)
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: page.openItem(cell.itemId)
                        }
                        Rectangle {
                            visible: cell.status === "exported"
                            anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 6
                            width: expLabel.implicitWidth + 12; height: 20; radius: 4
                            color: Qt.rgba(0, 0, 0, 0.65)
                            Label { id: expLabel; anchors.centerIn: parent; text: "Exported"; font.pixelSize: 11; color: "white" }
                        }
                        Rectangle {
                            visible: cell.lowRes
                            anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 6
                            width: lowLabel.implicitWidth + 12; height: 20; radius: 4
                            color: Theme.warn
                            Label { id: lowLabel; anchors.centerIn: parent; text: "Low resolution"; font.pixelSize: 11; font.weight: Font.DemiBold; color: "#1a1a1a" }
                        }
                        AbstractButton {
                            id: removeButton
                            visible: cell.status === "queued"
                            anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 6
                            width: 26; height: 26
                            hoverEnabled: true
                            Accessible.name: "Take " + cell.filename + " out of the print queue"
                            ToolTip.visible: hovered
                            ToolTip.text: "Take out of the queue"
                            ToolTip.delay: 500
                            background: Rectangle {
                                radius: 13
                                color: removeButton.hovered ? Qt.rgba(0, 0, 0, 0.85) : Qt.rgba(0, 0, 0, 0.55)
                                border.width: removeButton.visualFocus ? 2 : 0
                                border.color: Theme.accent
                            }
                            contentItem: Item {
                                Icon { anchors.centerIn: parent; path: "M6 6l12 12 M18 6L6 18"; color: "white"; size: 12; strokeWidth: 2 }
                            }
                            onClicked: prints.removeFromQueue(cell.itemId)
                        }
                    }
                    Label { Layout.fillWidth: true; text: cell.filename; font.pixelSize: 13; elide: Text.ElideMiddle }
                    Label {
                        Layout.fillWidth: true
                        text: cell.taken + " · " + cell.sizeText
                        font.pixelSize: 11
                        color: cell.lowRes ? Theme.warn : Theme.textDim
                        elide: Text.ElideRight
                    }
                }
            }

            Label {
                anchors.centerIn: parent
                visible: grid.count === 0
                width: Math.min(parent.width - 48, 480)
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: Theme.textDim
                text: "The print queue is empty. Press P on a photo in the timeline or the viewer, or use Pick prints to go through photos full screen."
            }
        }
    }

    Dialog {
        id: clearDialog
        objectName: "clearCopies"
        property int count: 0
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: 480
        title: "Empty the print folder?"
        Label {
            width: clearDialog.availableWidth
            wrapMode: Text.WordWrap
            text: "Remove the " + (clearDialog.count === 1 ? "copy" : clearDialog.count + " copies")
                  + " of the printed photos from " + prints.printFolder + "? They are copies only; the originals stay in the library. Other files in the folder are left alone."
        }
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        background: Rectangle { color: Theme.field; radius: 8; border.color: "#3d3d3d" }
        footer: DialogButtonBox {
            FlatButton { variant: "accent"; text: "Remove copies"; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            FlatButton { variant: "field"; text: "Keep them"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: prints.clearCopies()
    }
}
