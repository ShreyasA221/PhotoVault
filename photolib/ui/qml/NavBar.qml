import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Above every page: Back / Forward, where you are (each step clickable), and Go to.
Rectangle {
    id: bar
    property var crumbs: []      // [{label, target}]; target "" = not a link
    property bool canBack: false
    property bool canForward: false
    signal back()
    signal forward()
    signal crumb(string target)
    signal goTo()
    signal shortcuts()

    implicitHeight: 48
    color: Theme.bg
    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.borderSoft }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        spacing: 4

        FlatButton {
            objectName: "navBack"
            iconPath: Icons.back
            enabled: bar.canBack
            opacity: enabled ? 1 : 0.35
            tip: "Back (Alt+←)"
            onClicked: bar.back()
        }
        FlatButton {
            objectName: "navForward"
            iconPath: Icons.next
            enabled: bar.canForward
            opacity: enabled ? 1 : 0.35
            tip: "Forward (Alt+→)"
            onClicked: bar.forward()
        }
        Item { implicitWidth: 8 }

        // breadcrumb: Home › People › Aai
        Flickable {
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: crumbRow.implicitWidth
            clip: true
            interactive: contentWidth > width
            boundsBehavior: Flickable.StopAtBounds
            Row {
                id: crumbRow
                objectName: "breadcrumb"
                height: parent.height
                spacing: 2
                Repeater {
                    model: bar.crumbs
                    delegate: Row {
                        id: step
                        required property var modelData
                        required property int index
                        height: crumbRow.height
                        spacing: 2
                        Label {
                            visible: step.index > 0
                            anchors.verticalCenter: parent.verticalCenter
                            text: "›"
                            color: Theme.off
                            font.pixelSize: 16
                            rightPadding: 2
                        }
                        AbstractButton {
                            id: link
                            objectName: "crumb_" + step.index
                            anchors.verticalCenter: parent.verticalCenter
                            readonly property bool last: step.index === bar.crumbs.length - 1
                            enabled: step.modelData.target !== ""
                            hoverEnabled: true
                            implicitHeight: 30
                            implicitWidth: crumbLabel.implicitWidth + 14
                            Accessible.name: step.modelData.label
                            onClicked: bar.crumb(step.modelData.target)
                            background: Rectangle { radius: 4; color: link.hovered && link.enabled ? Theme.hover : "transparent"
                                                    border.width: link.visualFocus ? 2 : 0; border.color: Theme.accent }
                            contentItem: Label {
                                id: crumbLabel
                                text: step.modelData.label
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                font.pixelSize: 14
                                font.weight: link.last ? Font.DemiBold : Font.Normal
                                color: link.last ? Theme.text : link.hovered ? Theme.accent : Theme.textDim
                            }
                        }
                    }
                }
            }
        }

        FlatButton {
            objectName: "goToButton"
            variant: "field"
            iconPath: Icons.search
            text: "Go to…   Ctrl+K"
            implicitHeight: 32
            tip: "Jump to any page, album, person, year or month"
            onClicked: bar.goTo()
        }
        FlatButton {
            iconPath: Icons.keyboard
            implicitHeight: 32
            tip: "Keyboard shortcuts (F1)"
            onClicked: bar.shortcuts()
        }
    }
}
