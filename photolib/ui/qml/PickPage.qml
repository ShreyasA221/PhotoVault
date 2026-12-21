import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Pick mode (CLAUDE.md §13): full screen, keyboard only.
// P = add to / take out of the print queue, Left/Right = previous/next photo, Esc = exit.
Rectangle {
    id: pick
    property int index: 0
    property var info: ({})
    signal closed()

    color: "#000000"
    focus: true

    function refresh() { info = library.details(index) }
    // next photo in a direction (videos can't be printed, so they are skipped)
    function step(dir) {
        for (var i = index + dir; i >= 0 && i < library.count; i += dir) {
            if (library.kindAt(i) !== "video") { index = i; return }
        }
    }

    Connections {
        target: library
        function onPrintsChanged() { pick.refresh() }
    }
    onIndexChanged: refresh()
    Component.onCompleted: {
        if (index < 0 || index >= library.count) index = 0
        refresh()
        if (library.kindAt(index) === "video") step(1)
        forceActiveFocus()
    }

    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left) { step(-1); event.accepted = true }
        else if (event.key === Qt.Key_Right) { step(1); event.accepted = true }
        else if (event.key === Qt.Key_Escape) { closed(); event.accepted = true }
        else if (event.key === Qt.Key_P) { library.togglePrint(index); event.accepted = true }
    }

    Image {
        id: photo
        anchors.fill: parent
        anchors.margins: 24
        anchors.bottomMargin: 72
        source: pick.info.id !== undefined ? "image://full/" + pick.info.id : ""
        fillMode: Image.PreserveAspectFit
        asynchronous: true
        cache: false
        sourceSize: Qt.size(2560, 2560)
    }
    BusyIndicator { anchors.centerIn: photo; running: photo.status === Image.Loading }

    // queued / printed marker on the photo
    Rectangle {
        objectName: "pickState"
        visible: pick.info.printState !== undefined && pick.info.printState !== "none"
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.margins: 24
        width: stateRow.implicitWidth + 24
        height: 40
        radius: 20
        color: pick.info.printState === "printed" ? Qt.rgba(0, 0, 0, 0.7) : Theme.accent
        Row {
            id: stateRow
            anchors.centerIn: parent
            spacing: 8
            Icon {
                anchors.verticalCenter: parent.verticalCenter
                path: pick.info.printState === "printed" ? Icons.printerFilled : Icons.printer
                filled: pick.info.printState === "printed"
                color: pick.info.printState === "printed" ? "white" : Theme.accentInk
                size: 18
            }
            Label {
                anchors.verticalCenter: parent.verticalCenter
                text: pick.info.printText || ""
                font.pixelSize: 14
                font.weight: Font.DemiBold
                color: pick.info.printState === "printed" ? "white" : Theme.accentInk
            }
        }
    }

    // bottom bar: where you are and the keys
    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 24
        height: 32
        spacing: 16
        Label {
            text: "Pick prints · " + (pick.index + 1) + " of " + library.count
            font.pixelSize: 13
            color: Theme.textMuted
        }
        Label {
            Layout.fillWidth: true
            text: (pick.info.filename || "") + "  ·  " + (pick.info.takenShort || "")
            font.pixelSize: 13
            color: Theme.textDim
            elide: Text.ElideRight
        }
        Label {
            text: library.printQueueCount + " in the print queue"
            font.pixelSize: 13
            color: Theme.accent
        }
        Label {
            text: "P add or remove   ←  →  move   Esc exit"
            font.pixelSize: 13
            color: Theme.textDim
        }
    }
}
