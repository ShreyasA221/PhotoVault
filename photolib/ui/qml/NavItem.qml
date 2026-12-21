import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Sidebar entry: icon + label, filled with an accent marker when active.
AbstractButton {
    id: root
    property string iconPath: ""
    property bool active: false

    implicitHeight: iconPath ? 40 : 34
    Layout.fillWidth: true
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.name: text

    background: Rectangle {
        radius: 6
        color: root.active ? Theme.hover : root.hovered ? "#252525" : "transparent"
        border.width: root.visualFocus ? 2 : 0
        border.color: Theme.accent
        Rectangle {
            visible: root.active
            x: 0; y: (parent.height - 16) / 2
            width: 3; height: 16; radius: 2
            color: Theme.accent
        }
    }
    contentItem: RowLayout {
        spacing: 12
        Item { Layout.preferredWidth: 0 }
        Icon {
            visible: root.iconPath !== ""
            path: root.iconPath
            color: root.active ? Theme.text : Theme.textSoft
        }
        Label {
            Layout.fillWidth: true
            text: root.text
            color: root.enabled ? (root.active ? Theme.text : Theme.textSoft) : Theme.off
            elide: Text.ElideRight
        }
    }
}
