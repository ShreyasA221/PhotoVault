import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A rounded tag chip, optionally with a remove (×) button.
Rectangle {
    id: chip
    property string text
    property bool removable: false
    property bool clickable: false  // clicking the name does something (e.g. opens the album)
    property int fontSize: 12
    signal removed()
    signal clicked()

    implicitHeight: fontSize > 12 ? 28 : 24
    implicitWidth: row.implicitWidth + 16
    radius: height / 2
    color: clickable && nameArea.containsMouse ? "#4a4a4a" : Theme.chip
    border.color: fontSize > 12 ? Theme.fieldBorder : "transparent"

    MouseArea {
        id: nameArea
        anchors.fill: parent
        enabled: chip.clickable
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: chip.clicked()
    }

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: 6
        Label { text: chip.text; font.pixelSize: chip.fontSize; color: Theme.text }
        AbstractButton {
            visible: chip.removable
            implicitWidth: 16
            implicitHeight: 16
            hoverEnabled: true
            Accessible.name: "Remove " + chip.text
            onClicked: chip.removed()
            contentItem: Label {
                text: "×"
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                color: parent.hovered ? Theme.text : Theme.textDim
                font.pixelSize: chip.fontSize + 2
            }
            background: Rectangle { radius: 8; color: parent.hovered ? "#4a4a4a" : "transparent" }
        }
    }
}
