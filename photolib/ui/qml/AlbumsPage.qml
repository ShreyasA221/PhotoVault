import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Albums are tags: Events, People, Places, Other (and automatic Source tags under All).
Item {
    id: page
    property string heading: "Albums"
    signal openAlbum(string name)
    signal manageTags()
    signal newSmartAlbum()

    readonly property var tabs: [
        { key: "all", label: "All" }, { key: "event", label: "Events" }, { key: "people", label: "People" },
        { key: "place", label: "Places" }, { key: "other", label: "Other" }
    ]

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 32
        anchors.rightMargin: 32
        anchors.topMargin: 24
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            spacing: 16
            Label {
                Layout.fillWidth: true
                text: page.heading
                font.pixelSize: 28
                font.weight: Font.DemiBold
                Accessible.role: Accessible.Heading
            }
            Rectangle {
                implicitWidth: 280
                implicitHeight: 36
                radius: 6
                color: Theme.field
                border.color: Theme.fieldBorder
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 8
                    spacing: 8
                    Icon { path: Icons.search; size: 16; color: Theme.textMuted; strokeWidth: 1.8 }
                    TextField {
                        Layout.fillWidth: true
                        background: Item { }
                        leftPadding: 0
                        placeholderText: "Find an album"
                        Accessible.name: "Find an album"
                        text: library.albumQuery
                        onTextEdited: library.albumQuery = text
                    }
                }
            }
            FlatButton { variant: "field"; text: "Manage tags"; onClicked: page.manageTags() }
            FlatButton { variant: "accent"; text: "New smart album"; onClicked: page.newSmartAlbum() }
        }

        // Tabs
        Item {
            Layout.fillWidth: true
            Layout.topMargin: 24
            Layout.bottomMargin: 20
            implicitHeight: 34
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
            Row {
                spacing: 24
                Repeater {
                    model: page.tabs
                    delegate: AbstractButton {
                        id: tab
                        required property var modelData
                        readonly property bool current: library.albumKind === modelData.key
                        height: 34
                        hoverEnabled: true
                        Accessible.role: Accessible.PageTab
                        Accessible.name: tabLabel.text
                        onClicked: library.albumKind = modelData.key
                        contentItem: Label {
                            id: tabLabel
                            text: tab.modelData.label + " · " + (library.albumCounts[tab.modelData.key] || 0)
                            font.weight: tab.current ? Font.DemiBold : Font.Normal
                            color: tab.current || tab.hovered ? Theme.text : Theme.textMuted
                            verticalAlignment: Text.AlignTop
                        }
                        background: Rectangle {
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: 3
                            radius: 1
                            color: tab.current ? Theme.accent : tab.visualFocus ? Theme.textDim : "transparent"
                        }
                    }
                }
            }
        }

        GridView {
            id: grid
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: library.albums
            readonly property int columns: Math.max(1, Math.floor((width + 20) / (220 + 20)))
            cellWidth: width / columns
            cellHeight: (cellWidth - 20) * 3 / 4 + 80
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }

            delegate: AbstractButton {
                id: card
                required property string name
                required property string kindLabel
                required property string countText
                required property var covers
                width: grid.cellWidth - 20
                height: grid.cellHeight - 4
                hoverEnabled: true
                Accessible.name: name + ", " + countText + " items"
                onClicked: page.openAlbum(name)

                contentItem: ColumnLayout {
                    spacing: 6
                    // 3-photo cover: one large, two small
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: width * 3 / 4
                        radius: 8
                        color: "transparent"
                        border.width: card.visualFocus ? 2 : 0
                        border.color: Theme.accent
                        clip: true
                        GridLayout {
                            anchors.fill: parent
                            columns: 2
                            rowSpacing: 2
                            columnSpacing: 2
                            Repeater {
                                model: 3
                                delegate: Rectangle {
                                    required property int index
                                    Layout.row: index === 0 ? 0 : index - 1
                                    Layout.column: index === 0 ? 0 : 1
                                    Layout.rowSpan: index === 0 ? 2 : 1
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    Layout.preferredWidth: index === 0 ? 2 : 1
                                    color: Theme.tilePlaceholder
                                    clip: true
                                    Image {
                                        anchors.fill: parent
                                        visible: card.covers.length > index
                                        source: card.covers.length > index ? "image://thumb/" + card.covers[index] : ""
                                        asynchronous: true
                                        fillMode: Image.PreserveAspectCrop
                                        sourceSize: Qt.size(320, 320)
                                        opacity: card.hovered ? 0.85 : 1
                                    }
                                }
                            }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: 4
                        spacing: 8
                        Label { Layout.fillWidth: true; text: card.name; font.pixelSize: 15; font.weight: Font.DemiBold; elide: Text.ElideRight }
                        Label { text: card.countText; font.pixelSize: 12; color: Theme.textDim }
                    }
                    Label { text: card.kindLabel; font.pixelSize: 12; color: Theme.textDim }
                    Item { Layout.fillHeight: true }
                }
                background: Item { }
            }

            Label {
                anchors.centerIn: parent
                visible: grid.count === 0
                width: Math.min(parent.width, 460)
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: Theme.textDim
                text: library.albumQuery ? "No album matches “" + library.albumQuery + "”."
                    : library.albumKind === "people" ? "No people yet. Select photos, press T, and add a tag as a Person."
                    : library.albumKind === "place" ? "No places yet. Mark a tag as a Place in Manage tags."
                    : library.albumKind === "event" ? "No events yet. Mark a tag as an Event in Manage tags."
                    : "No albums yet. Tags from folder names and your own tags appear here."
            }
        }
    }
}
