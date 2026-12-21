import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia
import "Icons.js" as Icons

Rectangle {
    id: viewer
    property int index: 0
    property var info: ({})
    property bool showInfo: true
    readonly property bool isVideo: info.kind === "video"
    // offloaded videos play straight from a plugged-in backup drive
    readonly property bool playable: isVideo && (info.onLaptop === true || info.onDrive === true)
    readonly property string driveNames: {
        var names = backup.drives.map(d => d.label)
        return names.length === 0 ? "a backup drive" : names.join(" or ")
    }
    signal closed()

    color: Theme.viewerBg
    focus: true

    function refresh() { info = library.details(index) }
    // After a tag edit the list may have changed (e.g. the item left a tag search): follow the item.
    function afterEdit(itemId) {
        var i = library.indexOfItem(itemId)
        if (i >= 0) { if (i !== index) index = i; else refresh() }
        else if (library.count === 0) closed()
        else { index = Math.min(index, library.count - 1); refresh() }
    }
    function go(i) { if (i >= 0 && i < library.count) index = i }

    Connections {
        target: backup
        function onDrivesChanged() { if (viewer.isVideo && !viewer.info.onLaptop) viewer.refresh() }
    }
    Connections {
        target: library
        function onPrintsChanged() { viewer.refresh() }
    }
    readonly property bool inQueue: info.printState === "queued" || info.printState === "exported"

    onIndexChanged: { refresh(); strip.positionViewAtIndex(index, ListView.Center) }
    Component.onCompleted: { refresh(); strip.positionViewAtIndex(index, ListView.Center); forceActiveFocus() }

    Keys.onPressed: (event) => {
        if (tagInput.activeFocus) return
        if (event.key === Qt.Key_Left) { go(index - 1); event.accepted = true }
        else if (event.key === Qt.Key_Right) { go(index + 1); event.accepted = true }
        else if (event.key === Qt.Key_Escape) { closed(); event.accepted = true }
        else if (event.key === Qt.Key_I) { showInfo = !showInfo; event.accepted = true }
        else if (event.key === Qt.Key_P) { library.togglePrint(index); event.accepted = true }
        else if (event.key === Qt.Key_Space && videoLoader.item) { videoLoader.item.toggle(); event.accepted = true }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ---------------------------------------------------------- top bar
        Item {
            Layout.fillWidth: true
            implicitHeight: 48
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#222222" }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 12
                spacing: 8
                FlatButton { iconPath: Icons.back; implicitWidth: 36; implicitHeight: 36; tip: "Back to timeline (Esc)"; onClicked: viewer.closed() }
                Label { text: viewer.info.filename || ""; font.pixelSize: 14; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                Label { text: viewer.info.takenShort || ""; font.pixelSize: 12; color: Theme.textDim }
                Item { Layout.fillWidth: true }
                FlatButton {
                    objectName: "viewerPrint"
                    visible: !viewer.isVideo
                    iconPath: Icons.printer; implicitWidth: 36; implicitHeight: 36
                    checkedLook: viewer.inQueue
                    tip: viewer.inQueue ? "Take out of the print queue (P)" : "Add to the print queue (P)"
                    onClicked: library.togglePrint(viewer.index)
                }
                FlatButton { iconPath: Icons.folder; implicitWidth: 36; implicitHeight: 36; tip: "Show in folder"; onClicked: library.showInFolder(viewer.index) }
                FlatButton {
                    iconPath: Icons.info; implicitWidth: 36; implicitHeight: 36
                    checkedLook: viewer.showInfo
                    tip: viewer.showInfo ? "Hide info panel (I)" : "Show info panel (I)"
                    onClicked: viewer.showInfo = !viewer.showInfo
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            // ------------------------------------------------------ stage + filmstrip
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0

                Item {
                    id: stage
                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    Image {
                        id: photo
                        anchors.fill: parent
                        anchors.margins: 32
                        visible: !viewer.playable
                        source: viewer.info.id !== undefined ? "image://full/" + viewer.info.id : ""
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        cache: false
                        sourceSize: Qt.size(2560, 2560)
                    }
                    BusyIndicator { anchors.centerIn: parent; running: photo.visible && photo.status === Image.Loading }
                    Label {
                        anchors.centerIn: parent
                        visible: photo.visible && photo.status === Image.Error && !(viewer.isVideo && !viewer.info.onLaptop)
                        text: viewer.isVideo ? "No preview for this video (ffmpeg is not installed)." : "This file could not be shown."
                        color: Theme.textDim
                    }

                    Loader {
                        id: videoLoader
                        anchors.fill: parent
                        anchors.margins: 32
                        active: viewer.playable
                        sourceComponent: VideoPlayer { source: library.videoUrl(viewer.index) }
                    }

                    // Video only on the backup drives
                    Rectangle {
                        visible: viewer.isVideo && viewer.info.onLaptop === false && !viewer.playable
                        anchors.fill: photo
                        radius: 8
                        color: Qt.rgba(10 / 255, 10 / 255, 10 / 255, 0.72)

                        Rectangle {
                            anchors.centerIn: parent
                            width: 400
                            height: offCol.implicitHeight + 52
                            radius: 12
                            color: Theme.field
                            border.color: "#3d3d3d"
                            Accessible.role: Accessible.AlertMessage

                            ColumnLayout {
                                id: offCol
                                anchors.fill: parent
                                anchors.margins: 28
                                anchors.bottomMargin: 24
                                spacing: 12
                                Rectangle {
                                    Layout.alignment: Qt.AlignHCenter
                                    width: 56; height: 56; radius: 28
                                    color: Theme.chip
                                    Icon { anchors.centerIn: parent; path: Icons.driveOff; color: Theme.accent; size: 28 }
                                }
                                Label {
                                    Layout.fillWidth: true
                                    Layout.topMargin: 4
                                    text: "This video is on your backup drive"
                                    font.pixelSize: 18; font.weight: Font.DemiBold
                                    horizontalAlignment: Text.AlignHCenter
                                    wrapMode: Text.WordWrap
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: "Connect " + viewer.driveNames + " to play it. It will start playing as soon as a drive is plugged in."
                                    color: Theme.textMuted
                                    lineHeight: 1.5
                                    horizontalAlignment: Text.AlignHCenter
                                    wrapMode: Text.WordWrap
                                }
                                RowLayout {
                                    Layout.alignment: Qt.AlignHCenter
                                    spacing: 8
                                    Rectangle { width: 8; height: 8; radius: 4; color: Theme.textDim }
                                    Label { text: "Waiting for a backup drive"; font.pixelSize: 12; color: Theme.textDim }
                                }
                                RowLayout {
                                    Layout.alignment: Qt.AlignHCenter
                                    Layout.topMargin: 8
                                    spacing: 8
                                    FlatButton { variant: "field"; text: "Show which drives have it"; onClicked: viewer.showInfo = true }
                                    FlatButton { variant: "accent"; text: "OK"; onClicked: viewer.closed() }
                                }
                            }
                        }
                    }

                    FlatButton {
                        variant: "round"
                        iconPath: Icons.back
                        tip: "Previous (Left arrow)"
                        anchors.left: parent.left; anchors.leftMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        enabled: viewer.index > 0
                        opacity: enabled ? 1 : 0.3
                        onClicked: viewer.go(viewer.index - 1)
                    }
                    FlatButton {
                        variant: "round"
                        iconPath: Icons.next
                        tip: "Next (Right arrow)"
                        anchors.right: parent.right; anchors.rightMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        enabled: viewer.index < library.count - 1
                        opacity: enabled ? 1 : 0.3
                        onClicked: viewer.go(viewer.index + 1)
                    }
                }

                // Filmstrip
                ListView {
                    id: strip
                    Layout.fillWidth: true
                    Layout.preferredHeight: 76
                    Layout.leftMargin: 16
                    Layout.rightMargin: 16
                    orientation: ListView.Horizontal
                    spacing: 4
                    clip: true
                    topMargin: 12
                    bottomMargin: 16
                    model: library.items
                    currentIndex: viewer.index
                    highlightFollowsCurrentItem: false
                    boundsBehavior: Flickable.StopAtBounds
                    delegate: Item {
                        id: frame
                        required property int index
                        required property int itemId
                        width: 64
                        height: 48
                        Rectangle {
                            anchors.fill: parent
                            radius: 4
                            color: Theme.tilePlaceholder
                            clip: true
                            Image {
                                anchors.fill: parent
                                source: "image://thumb/" + frame.itemId
                                asynchronous: true
                                fillMode: Image.PreserveAspectCrop
                                sourceSize: Qt.size(320, 320)
                            }
                        }
                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: -3
                            radius: 6
                            color: "transparent"
                            border.width: 2
                            border.color: Theme.accent
                            visible: frame.index === viewer.index
                        }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: viewer.go(frame.index) }
                    }
                }
            }

            // ------------------------------------------------------ info panel
            Rectangle {
                visible: viewer.showInfo
                Layout.preferredWidth: 320
                Layout.fillHeight: true
                color: Theme.panel
                Rectangle { width: 1; height: parent.height; color: "#262626" }

                ScrollView {
                    anchors.fill: parent
                    anchors.leftMargin: 1
                    contentWidth: availableWidth

                    ColumnLayout {
                        width: parent.width
                        spacing: 0

                        // Tags
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.margins: 20
                            spacing: 10
                            Label { text: "Tags"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.textMuted }
                            Flow {
                                Layout.fillWidth: true
                                spacing: 6
                                Repeater {
                                    model: viewer.info.tags || []
                                    delegate: Chip {
                                        required property string modelData
                                        text: modelData
                                        fontSize: 13
                                        removable: true
                                        onRemoved: { var id = viewer.info.id; library.removeTagFromItem(viewer.index, modelData); viewer.afterEdit(id) }
                                    }
                                }
                                AbstractButton {
                                    id: addTagButton
                                    visible: !tagInput.visible
                                    height: 28
                                    width: addLabel.implicitWidth + 20
                                    hoverEnabled: true
                                    Accessible.name: "Add tag"
                                    onClicked: { tagInput.visible = true; tagInput.forceActiveFocus() }
                                    background: Rectangle {
                                        radius: 14
                                        color: addTagButton.hovered ? "#252525" : "transparent"
                                        border.color: addTagButton.visualFocus ? Theme.accent : "#555555"
                                    }
                                    contentItem: Label { id: addLabel; text: "+ Add tag"; font.pixelSize: 13; color: Theme.textSoft; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                }
                                TagInput {
                                    id: tagInput
                                    visible: false
                                    width: 180
                                    height: 32
                                    placeholderText: "New tag"
                                    exclude: viewer.info.tags || []
                                    onPicked: (name) => { var id = viewer.info.id; library.addTag(viewer.index, name); viewer.afterEdit(id); forceActiveFocus() }
                                    Keys.onEscapePressed: (event) => { text = ""; visible = false; viewer.forceActiveFocus(); event.accepted = true }
                                    onActiveFocusChanged: if (!activeFocus) visible = false
                                }
                            }
                            Label {
                                visible: (viewer.info.fromFolder || "") !== ""
                                Layout.fillWidth: true
                                text: "From folder: " + (viewer.info.fromFolder || "")
                                font.pixelSize: 12
                                color: Theme.textDim
                                wrapMode: Text.Wrap
                            }
                        }

                        // Details
                        Rectangle { Layout.fillWidth: true; Layout.leftMargin: 20; Layout.rightMargin: 20; height: 1; color: Theme.borderSoft }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.margins: 20
                            Layout.topMargin: 16
                            spacing: 10
                            Label { text: "Details"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.textMuted }
                            GridLayout {
                                Layout.fillWidth: true
                                columns: 2
                                columnSpacing: 12
                                rowSpacing: 8
                                Repeater {
                                    model: viewer.info.details || []
                                    delegate: Label {
                                        required property var modelData
                                        required property int index
                                        Layout.preferredWidth: 84
                                        Layout.row: index
                                        Layout.column: 0
                                        Layout.alignment: Qt.AlignTop
                                        text: modelData.label
                                        font.pixelSize: 13
                                        color: Theme.textDim
                                    }
                                }
                                Repeater {
                                    model: viewer.info.details || []
                                    delegate: Label {
                                        required property var modelData
                                        required property int index
                                        Layout.fillWidth: true
                                        Layout.row: index
                                        Layout.column: 1
                                        text: modelData.value
                                        font.pixelSize: 13
                                        wrapMode: Text.WrapAnywhere
                                    }
                                }
                            }
                        }

                        // Print (CLAUDE.md §13)
                        Rectangle { visible: !viewer.isVideo; Layout.fillWidth: true; Layout.leftMargin: 20; Layout.rightMargin: 20; height: 1; color: Theme.borderSoft }
                        ColumnLayout {
                            visible: !viewer.isVideo
                            Layout.fillWidth: true
                            Layout.margins: 20
                            Layout.topMargin: 16
                            spacing: 10
                            Label { text: "Prints"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.textMuted }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Icon {
                                    path: viewer.info.printState === "printed" ? Icons.printerFilled : Icons.printer
                                    filled: viewer.info.printState === "printed"
                                    color: viewer.inQueue ? Theme.accent : Theme.textDim
                                    size: 16
                                }
                                Label { objectName: "printText"; Layout.fillWidth: true; text: viewer.info.printText || ""; font.pixelSize: 13; wrapMode: Text.WordWrap }
                            }
                            FlatButton {
                                variant: "field"
                                visible: viewer.info.printState !== "exported"
                                text: viewer.info.printState === "queued" ? "Take out of print queue" : "Add to print queue"
                                tip: "P"
                                onClicked: library.togglePrint(viewer.index)
                            }
                        }

                        // Stored on
                        Rectangle { Layout.fillWidth: true; Layout.leftMargin: 20; Layout.rightMargin: 20; height: 1; color: Theme.borderSoft }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.margins: 20
                            Layout.topMargin: 16
                            spacing: 10
                            Label { text: "Stored on"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.textMuted }
                            Repeater {
                                model: viewer.info.storedOn || []
                                delegate: RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Rectangle { width: 8; height: 8; radius: 4; color: modelData.ok ? Theme.good : Theme.off }
                                    Label { Layout.fillWidth: true; text: modelData.name; font.pixelSize: 13 }
                                    Label { text: modelData.status; font.pixelSize: 13; color: Theme.textDim }
                                }
                            }
                            Label {
                                visible: (viewer.info.storedOn || []).length < 2
                                Layout.fillWidth: true
                                text: "No backup drives yet. Add one on the Backup page (click Backup in the sidebar)."
                                font.pixelSize: 12
                                color: Theme.textDim
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }
            }
        }
    }
}
