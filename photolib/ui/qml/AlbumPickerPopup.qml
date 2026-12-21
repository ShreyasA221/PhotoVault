import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// "Add to album": pick an existing album (tag) for the selection.
Popup {
    id: popup
    property string query: ""
    readonly property var matches: library.tagNames.filter(n => n.toLowerCase().indexOf(query.toLowerCase()) >= 0)

    modal: true
    focus: true
    anchors.centerIn: Overlay.overlay
    width: 360
    height: Math.min(480, Overlay.overlay ? Overlay.overlay.height - 80 : 480)
    padding: 20
    onOpened: { query = ""; filter.text = ""; filter.forceActiveFocus() }
    background: Rectangle { radius: 8; color: "#2c2c2c"; border.color: "#3d3d3d" }

    contentItem: ColumnLayout {
        spacing: 12
        Label {
            text: "Add " + library.selectedCount + (library.selectedCount === 1 ? " item" : " items") + " to an album"
            font.pixelSize: 16
            font.weight: Font.DemiBold
        }
        TextField {
            id: filter
            Layout.fillWidth: true
            placeholderText: "Find an album"
            onTextEdited: popup.query = text
            onAccepted: if (popup.matches.length) { library.tagSelection([popup.matches[0]], "other"); popup.close() }
        }
        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: popup.matches
            delegate: ItemDelegate {
                required property string modelData
                width: ListView.view ? ListView.view.width : 0
                text: modelData
                onClicked: { library.tagSelection([modelData], "other"); popup.close() }
            }
            Label {
                anchors.centerIn: parent
                visible: parent.count === 0
                text: "No album by that name. Use Add tags to make a new one."
                color: Theme.textDim
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            FlatButton { variant: "field"; text: "Cancel"; onClicked: popup.close() }
        }
    }
}
