import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// F1: every keyboard shortcut in one place.
Popup {
    id: popup
    modal: true
    focus: true
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: 560
    padding: 24
    Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.5) }
    background: Rectangle { radius: 10; color: "#2c2c2c"; border.color: "#3d3d3d" }
    readonly property var keys: [
        ["Getting around", ""],
        ["Ctrl+K", "Go to any page, album, person, year or month"],
        ["Alt+← / Alt+→", "Back / forward (also the mouse's side buttons)"],
        ["Ctrl+1 … Ctrl+9", "Timeline, Albums, People, Places, Videos, Progress, Print queue, Import, Backup"],
        ["Ctrl+,", "Settings"],
        ["Ctrl+F", "Search"],
        ["Selecting and tagging", ""],
        ["Click / Ctrl+click", "Open / select a photo"],
        ["Shift+click", "Select everything from the last clicked photo (a day, a trip)"],
        ["Ctrl+A", "Select everything shown"],
        ["T", "Tag the selected photos"],
        ["P", "Add to (or take out of) the print queue"],
        ["In the viewer", ""],
        ["← / →", "Previous / next photo"],
        ["I", "Show or hide the info panel"],
        ["Typing in a box", ""],
        ["Enter / Save", "Save what you typed (a ✓ appears when it is saved)"],
        ["Esc / Cancel", "Leave it unchanged"],
        ["Esc", "Back to the grid"],
    ]
    contentItem: ColumnLayout {
        spacing: 6
        Label { text: "Keyboard shortcuts"; font.pixelSize: 20; font.weight: Font.DemiBold; Layout.bottomMargin: 6 }
        Repeater {
            model: popup.keys
            delegate: RowLayout {
                required property var modelData
                Layout.fillWidth: true
                Layout.topMargin: modelData[1] === "" ? 10 : 0
                spacing: 16
                Label {
                    Layout.preferredWidth: modelData[1] === "" ? -1 : 150
                    text: modelData[0]
                    font.pixelSize: modelData[1] === "" ? 13 : 13
                    font.weight: modelData[1] === "" ? Font.DemiBold : Font.Normal
                    color: modelData[1] === "" ? Theme.textDim : Theme.accent
                }
                Label { visible: modelData[1] !== ""; text: modelData[1]; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: Theme.text; font.pixelSize: 13 }
            }
        }
        FlatButton { Layout.alignment: Qt.AlignRight; Layout.topMargin: 10; variant: "field"; text: "Close"; onClicked: popup.close() }
    }
}
