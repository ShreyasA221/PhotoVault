import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

Item {
    id: page
    property string heading: "Timeline"
    signal open(int index)

    // Scroll so the item at `itemIndex` is on screen (after closing the viewer).
    function reveal(itemIndex) {
        var row = library.rowForItem(itemIndex)
        if (row >= 0) grid.positionViewAtIndex(row, ListView.Contain)
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ---------------------------------------------------------- top bar
        Item {
            Layout.fillWidth: true
            implicitHeight: 68
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 24
                anchors.rightMargin: 24
                spacing: 12

                Label {
                    Layout.rightMargin: 8
                    text: page.heading
                    font.pixelSize: 20
                    font.weight: Font.DemiBold
                    Accessible.role: Accessible.Heading
                }

                // Tag search: milestone 3
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 180
                    implicitHeight: 36
                    radius: 6
                    color: Theme.field
                    border.color: Theme.fieldBorder
                    opacity: 0.7
                    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 2; radius: 1; color: "#4a4a4a" }
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        spacing: 8
                        Icon { path: Icons.search; size: 16; color: Theme.textMuted; strokeWidth: 1.8 }
                        Label {
                            Layout.fillWidth: true
                            text: "Tag search arrives in milestone 3"
                            color: Theme.textDim
                            elide: Text.ElideRight
                        }
                    }
                }

                // All / Photos / Videos
                Rectangle {
                    implicitWidth: seg.implicitWidth + 2
                    implicitHeight: 36
                    radius: 6
                    color: "transparent"
                    border.color: Theme.fieldBorder
                    clip: true
                    Row {
                        id: seg
                        anchors.centerIn: parent
                        Repeater {
                            model: [{ key: "all", label: "All" }, { key: "photo", label: "Photos" }, { key: "video", label: "Videos" }]
                            delegate: FlatButton {
                                required property var modelData
                                text: modelData.label
                                checkedLook: library.kind === modelData.key
                                background: Rectangle { color: parent.checkedLook ? Theme.chip : parent.hovered ? "#2a2a2a" : "transparent" }
                                onClicked: library.kind = modelData.key
                            }
                        }
                    }
                }

                FlatButton {
                    variant: "field"
                    text: library.hideWhatsApp ? "Source: all · WhatsApp hidden" : "Source: all · WhatsApp shown"
                    tip: library.hideWhatsApp ? "Show WhatsApp photos and videos" : "Hide WhatsApp photos and videos"
                    onClicked: library.hideWhatsApp = !library.hideWhatsApp
                }

                FlatButton {
                    id: sortButton
                    variant: "field"
                    text: library.sortLabel
                    onClicked: sortMenu.popup(sortButton, 0, sortButton.height + 4)
                    Menu {
                        id: sortMenu
                        Repeater {
                            model: library.sortOptions
                            delegate: MenuItem {
                                required property var modelData
                                text: modelData.label
                                checkable: true
                                checked: library.sort === modelData.key
                                onTriggered: library.sort = modelData.key
                            }
                        }
                    }
                }
            }
        }

        // ---------------------------------------------------------- grid + year scrubber
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                ListView {
                    id: grid
                    anchors.fill: parent
                    anchors.leftMargin: 24
                    anchors.rightMargin: 24
                    clip: true
                    model: library.timeline
                    topMargin: 8
                    bottomMargin: 96
                    cacheBuffer: 1600
                    reuseItems: true
                    boundsBehavior: Flickable.StopAtBounds
                    focus: true
                    Keys.onPressed: (event) => {
                        if (event.key === Qt.Key_Escape && library.selectedCount > 0) { library.clearSelection(); event.accepted = true }
                    }
                    ScrollBar.vertical: ScrollBar { }

                    readonly property real tileSize: (width - (library.columns - 1) * Theme.tileGap) / library.columns
                    onWidthChanged: library.columns = Math.max(1, Math.floor((width + Theme.tileGap) / (Theme.tileMin + Theme.tileGap)))
                    Component.onCompleted: library.columns = Math.max(1, Math.floor((width + Theme.tileGap) / (Theme.tileMin + Theme.tileGap)))

                    readonly property int currentYear: {
                        contentY  // re-evaluate while scrolling
                        var row = indexAt(10, contentY + 30)
                        return row >= 0 ? library.rowYear(row) : -2
                    }

                    delegate: Item {
                        id: row
                        required property string rowType
                        required property string title
                        required property string meta
                        required property var tiles
                        width: ListView.view.width
                        height: rowType === "header" ? 52 : grid.tileSize + Theme.tileGap

                        RowLayout {
                            visible: row.rowType === "header"
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 12
                            spacing: 12
                            Label {
                                text: row.title
                                font.pixelSize: 16
                                font.weight: Font.DemiBold
                                Accessible.role: Accessible.Heading
                            }
                            Label {
                                Layout.fillWidth: true
                                text: row.meta
                                font.pixelSize: 12
                                color: Theme.textDim
                                elide: Text.ElideRight
                            }
                        }

                        Row {
                            visible: row.rowType === "tiles"
                            spacing: Theme.tileGap
                            Repeater {
                                model: row.tiles
                                delegate: Tile {
                                    required property var modelData
                                    tile: modelData
                                    size: grid.tileSize
                                    onOpen: (index) => page.open(index)
                                    onToggle: (index) => library.toggleSelected(index)
                                }
                            }
                        }
                    }

                    Label {
                        anchors.centerIn: parent
                        visible: grid.count === 0
                        text: library.count === 0 && library.kind === "all" && !library.hideWhatsApp
                              ? "The library is empty. Import a dump folder with: photolib import <dump> --library " + library.libraryRoot
                              : "Nothing matches these filters."
                        color: Theme.textDim
                        wrapMode: Text.WordWrap
                        width: Math.min(parent.width - 48, 520)
                        horizontalAlignment: Text.AlignHCenter
                    }
                }

                // Floating selection bar
                Rectangle {
                    visible: library.selectedCount > 0
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 24
                    width: barRow.implicitWidth + 12
                    height: 44
                    radius: 8
                    color: "#2c2c2c"
                    border.color: "#3d3d3d"

                    RowLayout {
                        id: barRow
                        anchors.centerIn: parent
                        spacing: 4
                        Label {
                            Layout.leftMargin: 12
                            Layout.rightMargin: 12
                            text: library.selectedCount + " selected"
                            font.pixelSize: 13
                            color: Theme.textStrong
                        }
                        FlatButton { variant: "accent"; text: "Add tags"; implicitHeight: 32; enabled: false; tip: "Bulk tagging comes in milestone 3" }
                        FlatButton { text: "Add to album"; implicitHeight: 32; enabled: false; tip: "Albums come in milestone 3" }
                        FlatButton { text: "Show in folder"; implicitHeight: 32; onClicked: library.showInFolder(-1) }
                        FlatButton { text: "Clear"; implicitHeight: 32; onClicked: library.clearSelection() }
                    }
                }
            }

            // Year scrubber
            Item {
                Layout.preferredWidth: 56
                Layout.fillHeight: true
                Rectangle { width: 1; height: parent.height; color: Theme.borderSoft }

                ListView {
                    id: years
                    anchors.fill: parent
                    anchors.topMargin: 24
                    anchors.bottomMargin: 24
                    clip: true
                    spacing: 6
                    model: library.years
                    interactive: contentHeight > height
                    delegate: AbstractButton {
                        id: yearButton
                        required property var modelData
                        readonly property bool current: grid.currentYear === modelData.year
                        width: ListView.view.width
                        height: 22
                        hoverEnabled: true
                        Accessible.name: "Jump to " + modelData.label
                        onClicked: grid.positionViewAtIndex(modelData.row, ListView.Beginning)
                        background: Rectangle {
                            anchors.centerIn: parent
                            width: yearLabel.implicitWidth + 12
                            height: 20
                            radius: 4
                            color: yearButton.current ? Theme.chip : "transparent"
                            border.width: yearButton.visualFocus ? 2 : 0
                            border.color: Theme.accent
                        }
                        contentItem: Label {
                            id: yearLabel
                            text: yearButton.modelData.label === "Undated" ? "–" : yearButton.modelData.label
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            font.pixelSize: 12
                            font.weight: yearButton.current ? Font.DemiBold : Font.Normal
                            color: yearButton.current || yearButton.hovered ? Theme.text : Theme.textDim
                        }
                        ToolTip.visible: hovered && modelData.label === "Undated"
                        ToolTip.text: "Undated"
                    }
                }
            }
        }

        // ---------------------------------------------------------- status bar
        Item {
            Layout.fillWidth: true
            implicitHeight: 32
            Rectangle { width: parent.width; height: 1; color: Theme.border }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 24
                anchors.rightMargin: 24
                spacing: 24
                Label { text: library.count + (library.count === 1 ? " item" : " items"); font.pixelSize: 12; color: Theme.textDim }
                Label { text: "Library on " + library.libraryRoot; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle; Layout.fillWidth: true }
            }
        }
    }
}
