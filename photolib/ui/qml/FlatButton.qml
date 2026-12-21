import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Button in the mockups' style: "accent" (filled), "field" (bordered) or plain.
AbstractButton {
    id: root
    property string variant: "plain"  // accent | field | plain | round
    property string iconPath: ""
    property bool iconFilled: false
    property bool checkedLook: false
    property int fontSize: 13
    property string tip: ""

    implicitHeight: variant === "round" ? 40 : 34
    padding: 0
    leftPadding: variant === "round" || !text ? 0 : 12
    rightPadding: leftPadding
    implicitWidth: variant === "round" ? 40
                   : !text ? implicitHeight
                   : leftPadding + rightPadding + contentItem.implicitWidth
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.name: text || tip

    ToolTip.visible: tip !== "" && hovered
    ToolTip.text: tip
    ToolTip.delay: 500

    background: Rectangle {
        radius: root.variant === "round" ? root.height / 2 : root.variant === "plain" ? 4 : 6
        color: {
            if (root.variant === "accent") return root.enabled ? (root.down ? "#4fb8e8" : Theme.accent) : "#3a4a52"
            if (root.variant === "field") return root.checkedLook ? Theme.chip : (root.hovered ? "#333333" : Theme.field)
            if (root.variant === "round") return root.hovered ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(1, 1, 1, 0.08)
            return root.checkedLook ? Theme.hover : root.hovered ? Qt.rgba(1, 1, 1, 0.06) : "transparent"
        }
        border.width: root.visualFocus ? 2 : root.variant === "field" ? 1 : 0
        border.color: root.visualFocus ? Theme.accent : Theme.fieldBorder
    }
    contentItem: RowLayout {
        spacing: 8
        Item { Layout.fillWidth: true }
        Icon {
            visible: root.iconPath !== ""
            path: root.iconPath
            filled: root.iconFilled
            strokeWidth: 1.8
            color: label.color
        }
        Label {
            id: label
            visible: root.text !== ""
            text: root.text
            font.pixelSize: root.fontSize
            font.weight: root.variant === "accent" ? Font.DemiBold : Font.Normal
            color: !root.enabled ? Theme.off
                   : root.variant === "accent" ? Theme.accentInk
                   : root.checkedLook ? Theme.text : Theme.textSoft
        }
        Item { Layout.fillWidth: true }
    }
}
