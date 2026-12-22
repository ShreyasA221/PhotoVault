import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// "Add to album": pick an album (tag) for the selection, or make a new one. A photo can be in
// any number of albums; adding never takes it out of another.
Popup {
    id: popup
    property string query: ""
    readonly property var matches: library.albumNames.filter(n => n.toLowerCase().indexOf(query.toLowerCase()) >= 0)
    readonly property string newName: query.trim().split(/\s+/).join(" ")
    readonly property bool canCreate: newName !== "" && !library.isTag(newName)

    function add(name, kind) { library.tagSelection([name], kind); popup.close() }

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
            // Enter: the album with exactly this name, else a new one, else the best match
            onAccepted: {
                var exact = popup.matches.find(n => n.toLowerCase() === popup.newName.toLowerCase())
                if (exact !== undefined) popup.add(exact, "other")
                else if (popup.canCreate) popup.add(popup.newName, newKind.currentValue)
                else if (popup.matches.length) popup.add(popup.matches[0], "other")
            }
        }
        RowLayout {
            objectName: "newAlbumRow"
            Layout.fillWidth: true
            visible: popup.canCreate
            spacing: 8
            FlatButton {
                objectName: "newAlbumButton"
                Layout.fillWidth: true
                variant: "accent"
                text: "New album “" + popup.newName + "”"
                onClicked: popup.add(popup.newName, newKind.currentValue)
            }
            ComboBox {
                id: newKind
                objectName: "newAlbumKind"
                model: library.tagKinds
                textRole: "label"
                valueRole: "key"
                implicitWidth: 110
                Accessible.name: "Album kind"
                Component.onCompleted: currentIndex = indexOfValue("event")
            }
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
                onClicked: popup.add(modelData, "other")
            }
            Label {
                anchors.centerIn: parent
                visible: parent.count === 0
                text: popup.query.trim() === "" ? "No albums yet: type a name to make one." : "No album by that name yet."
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
