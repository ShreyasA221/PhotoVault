import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// "Add tags" for the selection (press T). Each Enter adds one tag to every selected item.
Popup {
    id: popup
    property var added: []
    property string newKind: "other"

    modal: true
    focus: true
    anchors.centerIn: Overlay.overlay
    width: 420
    padding: 20
    onOpened: { added = []; input.forceActiveFocus() }
    background: Rectangle { radius: 8; color: "#2c2c2c"; border.color: "#3d3d3d" }

    contentItem: ColumnLayout {
        spacing: 12
        Label {
            text: "Add tags to " + library.selectedCount + (library.selectedCount === 1 ? " item" : " items")
            font.pixelSize: 16
            font.weight: Font.DemiBold
        }
        TagInput {
            id: input
            Layout.fillWidth: true
            placeholderText: "Type a tag and press Enter"
            exclude: popup.added
            onPicked: (name) => {
                var stored = library.tagSelection([name], popup.newKind)
                popup.added = popup.added.concat(stored)
            }
        }
        RowLayout {
            spacing: 8
            Label { text: "New tags are"; font.pixelSize: 12; color: Theme.textDim }
            ComboBox {
                id: kindBox
                model: library.tagKinds
                textRole: "label"
                valueRole: "key"
                implicitHeight: 30
                font.pixelSize: 12
                Component.onCompleted: currentIndex = indexOfValue(popup.newKind)
                onActivated: popup.newKind = currentValue
            }
            Label { text: "(existing tags keep their kind)"; font.pixelSize: 12; color: Theme.textDim }
        }
        Flow {
            Layout.fillWidth: true
            visible: popup.added.length > 0
            spacing: 6
            Label { text: "Added:"; font.pixelSize: 12; color: Theme.textDim; height: 24; verticalAlignment: Text.AlignVCenter }
            Repeater {
                model: popup.added
                delegate: Chip { required property string modelData; text: modelData }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            FlatButton { variant: "accent"; text: "Done"; onClicked: popup.close() }
        }
    }
}
