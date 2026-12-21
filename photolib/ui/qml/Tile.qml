import QtQuick
import QtQuick.Controls
import "Icons.js" as Icons

// One grid thumbnail. Click opens the viewer; Ctrl+click (or the check circle,
// or any click while something is selected) toggles selection.
Item {
    id: root
    property var tile: ({})
    property real size: 150
    signal open(int index)
    signal toggle(int index)
    signal hover(int index, bool on)

    width: size
    height: size
    Accessible.role: Accessible.Graphic
    Accessible.name: (tile.video ? "Video " : "Photo ") + (tile.selected ? "(selected) " : "")
                     + (tile.print === "queued" ? "(in print queue)" : tile.print === "printed" ? "(printed)" : "")

    Rectangle {
        anchors.fill: parent
        radius: 4
        color: Theme.tilePlaceholder
        clip: true

        Image {
            id: img
            anchors.fill: parent
            source: root.tile.itemId !== undefined ? "image://thumb/" + root.tile.itemId : ""
            asynchronous: true
            cache: true
            fillMode: Image.PreserveAspectCrop
            sourceSize: Qt.size(320, 320)
            opacity: status === Image.Ready ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 120 } }
        }
        Icon {
            // no thumbnail (e.g. a video without ffmpeg installed)
            anchors.centerIn: parent
            visible: img.status === Image.Error || (img.status === Image.Ready && img.implicitWidth === 0)
            path: root.tile.video ? Icons.videos : Icons.logo
            color: Theme.off
            size: 28
        }
    }

    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onContainsMouseChanged: root.hover(root.tile.index, containsMouse)
        onClicked: (mouse) => {
            if ((mouse.modifiers & Qt.ControlModifier) || library.selectedCount > 0)
                root.toggle(root.tile.index)
            else
                root.open(root.tile.index)
        }
    }

    // Selection ring
    Rectangle {
        anchors.fill: parent
        radius: 4
        color: "transparent"
        border.width: 3
        border.color: Theme.accent
        visible: root.tile.selected === true
    }

    // Check circle
    Rectangle {
        x: 8; y: 8
        width: 20; height: 20; radius: 10
        visible: root.tile.selected === true || area.containsMouse || checkArea.containsMouse
        color: root.tile.selected ? Theme.accent : Qt.rgba(0, 0, 0, 0.45)
        border.width: root.tile.selected ? 0 : 1.5
        border.color: "white"
        Icon {
            anchors.centerIn: parent
            visible: root.tile.selected === true
            path: Icons.check
            size: 12
            strokeWidth: 3
            color: Theme.accentInk
        }
        MouseArea {
            id: checkArea
            anchors.fill: parent
            anchors.margins: -6
            hoverEnabled: true
            onClicked: root.toggle(root.tile.index)
        }
    }

    // RAW badge
    Rectangle {
        visible: root.tile.hasRaw === true
        anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 6
        width: rawLabel.implicitWidth + 10; height: 18; radius: 4
        color: Qt.rgba(0, 0, 0, 0.6)
        Label { id: rawLabel; anchors.centerIn: parent; text: "RAW"; font.pixelSize: 10; font.weight: Font.DemiBold; color: "white" }
    }

    // Video duration badge
    Rectangle {
        visible: root.tile.video === true
        anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 6
        width: durRow.implicitWidth + 12; height: 20; radius: 4
        color: Qt.rgba(0, 0, 0, 0.6)
        Row {
            id: durRow
            anchors.centerIn: parent
            spacing: 4
            Icon { anchors.verticalCenter: parent.verticalCenter; path: Icons.play; filled: true; color: "white"; size: 11 }
            Label { text: root.tile.duration || ""; font.pixelSize: 11; color: "white" }
        }
    }

    // Print badge (CLAUDE.md §13): outline = in the queue, filled = printed
    Rectangle {
        objectName: "printBadge"
        visible: root.tile.print === "queued" || root.tile.print === "printed"
        anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 6
        width: 22; height: 22; radius: 4
        color: Qt.rgba(0, 0, 0, 0.6)
        Icon {
            anchors.centerIn: parent
            path: root.tile.print === "printed" ? Icons.printerFilled : Icons.printer
            filled: root.tile.print === "printed"
            color: root.tile.print === "printed" ? "white" : Theme.accent
            size: 15
            strokeWidth: 1.8
        }
        ToolTip.visible: printHover.hovered
        ToolTip.text: root.tile.print === "printed" ? "Printed" : "In the print queue (P to remove)"
        HoverHandler { id: printHover }
    }

    // Only on the backup drives (offloaded video)
    Rectangle {
        visible: root.tile.onLaptop === false
        anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 6
        width: 18; height: 18; radius: 4
        color: Qt.rgba(0, 0, 0, 0.6)
        Icon { anchors.centerIn: parent; path: Icons.drive; color: "white"; size: 12; strokeWidth: 2 }
        ToolTip.visible: driveHover.hovered
        ToolTip.text: "On backup drives"
        HoverHandler { id: driveHover }
    }
}
