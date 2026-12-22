import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Go to (Ctrl+K): type a few letters of any page, album, year, month or smart album; Enter goes there.
Popup {
    id: popup
    signal chosen(var target)  // {kind, key, label}
    property var results: []
    property int current: 0
    function refresh() { results = library.goToTargets(field.text); current = 0 }
    function go(i) { if (i >= 0 && i < results.length) { var t = results[i]; close(); chosen(t) } }

    modal: true
    focus: true
    parent: Overlay.overlay
    x: Math.round((parent.width - width) / 2)
    y: 90
    width: Math.min(640, parent.width - 80)
    height: Math.min(520, parent.height - 140)
    padding: 12
    onOpened: { field.text = ""; refresh(); field.forceActiveFocus() }
    Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.45) }
    background: Rectangle { radius: 10; color: "#2c2c2c"; border.color: "#3d3d3d" }

    contentItem: ColumnLayout {
        spacing: 8
        TextField {
            id: field
            objectName: "goToField"
            Layout.fillWidth: true
            font.pixelSize: 16
            placeholderText: "Go to… a page, album, person, year (2019), month (Oct 2019) or smart album"
            onTextEdited: popup.refresh()
            Keys.onDownPressed: popup.current = Math.min(popup.current + 1, popup.results.length - 1)
            Keys.onUpPressed: popup.current = Math.max(popup.current - 1, 0)
            Keys.onReturnPressed: popup.go(popup.current)
            Keys.onEnterPressed: popup.go(popup.current)
        }
        ListView {
            id: list
            objectName: "goToList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: popup.results
            currentIndex: popup.current
            onCurrentIndexChanged: positionViewAtIndex(currentIndex, ListView.Contain)
            delegate: ItemDelegate {
                id: d
                required property var modelData
                required property int index
                width: ListView.view ? ListView.view.width : 0
                height: 48
                highlighted: index === popup.current
                onClicked: popup.go(index)
                background: Rectangle { radius: 6; color: d.highlighted ? "#3a3a3a" : d.hovered ? "#333333" : "transparent" }
                contentItem: RowLayout {
                    spacing: 12
                    Icon {
                        Layout.leftMargin: 4
                        size: 18
                        color: d.highlighted ? Theme.accent : Theme.textDim
                        path: {
                            var k = d.modelData.kind, key = d.modelData.key
                            if (k === "album") return Icons.albums
                            if (k === "year" || k === "month") return Icons.timeline
                            if (k === "smart") return Icons.search
                            if (k === "action") return key === "shortcuts" ? Icons.keyboard : Icons.next
                            return ({ people: Icons.people, places: Icons.places, videos: Icons.videos, prints: Icons.printer,
                                      import: Icons.importIcon, backup: Icons.drive, progress: Icons.progress })[key] || Icons.timeline
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        Label { text: d.modelData.label; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: d.modelData.detail; font.pixelSize: 11; color: Theme.textDim; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                }
            }
            Label {
                anchors.centerIn: parent
                visible: list.count === 0
                text: "Nothing called that"
                color: Theme.textDim
            }
        }
        Label {
            text: "↑ ↓ to choose · Enter to go · Esc to close"
            font.pixelSize: 11
            color: Theme.off
        }
    }
}
