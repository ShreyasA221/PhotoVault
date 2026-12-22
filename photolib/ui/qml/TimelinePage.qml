import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

Item {
    id: page
    property string heading: "Timeline"
    property bool smartAlbumHint: false
    property string backLabel: ""  // inside an album: "Albums" / "People" / "Places"
    property bool inAlbum: false  // an album is open: it is already saved, no "Save as smart album"
    signal back()
    signal open(int index)
    signal addTags()
    signal addToAlbum()
    signal pick(int index)  // full-screen pick mode for prints, starting at an item
    // the tile under the mouse (P with nothing selected acts on it), else -1
    property int hoverIndex: -1

    // P: the selection, else the photo under the mouse
    function togglePrint() {
        if (library.selectedCount > 0) library.togglePrint(-1)
        else if (hoverIndex >= 0) library.togglePrint(hoverIndex)
    }
    // the first item on screen, for starting pick mode where the user is looking
    function firstVisibleItem() {
        for (var y = grid.contentY + 10; y < grid.contentY + grid.height; y += 40) {
            var first = library.firstItemInRow(grid.indexAt(10, y))
            if (first >= 0) return first
        }
        return 0
    }

    function focusSearch() { search.focusInput() }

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

                FlatButton {
                    objectName: "backButton"
                    visible: page.backLabel !== ""
                    iconPath: Icons.back
                    text: page.backLabel
                    tip: "Back to " + page.backLabel
                    onClicked: page.back()
                }

                Label {
                    Layout.rightMargin: 8
                    Layout.maximumWidth: 260
                    elide: Text.ElideRight
                    text: page.heading
                    font.pixelSize: 20
                    font.weight: Font.DemiBold
                    Accessible.role: Accessible.Heading
                }

                SearchBar {
                    id: search
                    Layout.fillWidth: true
                    Layout.minimumWidth: 220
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
                    id: sourceButton
                    variant: "field"
                    text: library.sourceLabel
                    tip: "Choose which sources to show"
                    onClicked: sourceMenu.popup(sourceButton, 0, sourceButton.height + 4)
                    Menu {
                        id: sourceMenu
                        Repeater {
                            model: library.sourceOptions
                            delegate: MenuItem {
                                required property var modelData
                                text: modelData.label
                                checkable: true
                                checked: library.hiddenSources.indexOf(modelData.key) < 0
                                onTriggered: library.toggleSource(modelData.key)
                            }
                        }
                    }
                }

                FlatButton {
                    id: filtersButton
                    variant: "field"
                    text: library.extraFilterCount ? "Filters · " + library.extraFilterCount : "Filters"
                    checkedLook: library.extraFilterCount > 0
                    onClicked: filtersPopup.open()
                    FiltersPopup { id: filtersPopup; y: filtersButton.height + 4 }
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

                FlatButton {
                    objectName: "pickButton"
                    variant: "field"
                    iconPath: Icons.printer
                    text: "Pick prints"
                    tip: "Full screen, keyboard only: P adds to the print queue, arrows move, Esc exits"
                    enabled: library.count > 0
                    onClicked: page.pick(page.firstVisibleItem())
                }

                FlatButton {
                    id: saveButton
                    visible: library.isSearch && library.activeSavedSearch < 0 && !page.inAlbum
                    variant: "accent"
                    text: "Save as smart album"
                    onClicked: savePopup.open()
                    Popup {
                        id: savePopup
                        y: saveButton.height + 4
                        x: saveButton.width - width
                        width: 300
                        padding: 16
                        focus: true
                        onOpened: { nameField.text = library.searchTags.join(" + ") || library.searchText; nameField.selectAll(); nameField.forceActiveFocus() }
                        background: Rectangle { radius: 8; color: "#2c2c2c"; border.color: "#3d3d3d" }
                        contentItem: ColumnLayout {
                            spacing: 10
                            Label { text: "Smart album name"; font.pixelSize: 13; font.weight: Font.DemiBold }
                            TextField {
                                id: nameField
                                Layout.fillWidth: true
                                onAccepted: saveIt()
                                function saveIt() { if (library.saveSearch(text)) { savePopup.close(); page.smartAlbumHint = false } }
                            }
                            Label {
                                Layout.fillWidth: true
                                text: "It keeps the search (" + library.statusText.replace(/^.* for /, "") + ") and updates as photos are added."
                                font.pixelSize: 12
                                color: Theme.textDim
                                wrapMode: Text.WordWrap
                            }
                            RowLayout {
                                Item { Layout.fillWidth: true }
                                FlatButton { variant: "field"; text: "Cancel"; onClicked: savePopup.close() }
                                FlatButton { variant: "accent"; text: "Save"; onClicked: nameField.saveIt() }
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            visible: page.smartAlbumHint
            Layout.fillWidth: true
            implicitHeight: 40
            color: "#1f3a47"
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 24
                anchors.rightMargin: 16
                Label {
                    Layout.fillWidth: true
                    text: "New smart album: search for what it should hold (tags, a year, Untagged in Filters…), then choose Save as smart album."
                    color: Theme.text
                    elide: Text.ElideRight
                }
                FlatButton { text: "Dismiss"; onClicked: page.smartAlbumHint = false }
            }
        }

        // ---------------------------------------------------------- selection / folding row
        Item {
            Layout.fillWidth: true
            implicitHeight: 44
            visible: library.count > 0
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 24
                anchors.rightMargin: 24
                spacing: 8
                FlatButton {
                    objectName: "selectAllButton"
                    variant: "plain"
                    iconPath: Icons.selectAll
                    text: library.selectedCount > 0 && library.selectedCount === library.count ? "Select none" : "Select all"
                    tip: "Select every photo and video shown (Ctrl+A); Esc clears"
                    enabled: library.count > 0
                    onClicked: library.selectedCount > 0 && library.selectedCount === library.count
                               ? library.clearSelection() : library.selectAll()
                }

                FlatButton {
                    objectName: "collapseAllButton"
                    visible: library.hasMonths
                    variant: "plain"
                    iconPath: library.allCollapsed ? Icons.expand : Icons.collapse
                    text: library.allCollapsed ? "Expand all" : "Collapse all"
                    tip: "Fold every month to its heading, or open them all. Click a month's heading to fold just that one."
                    onClicked: library.setAllCollapsed(!library.allCollapsed)
                }

                Item { Layout.fillWidth: true }
                Label {
                    visible: library.selectedCount > 0
                    text: library.selectedCount + " of " + library.count + " selected · Esc clears"
                    font.pixelSize: 12
                    color: Theme.textDim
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
                    ScrollBar.vertical: gridBar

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
                        required property int index
                        required property string rowType
                        required property string title
                        required property string meta
                        required property var tiles
                        required property bool collapsed
                        width: ListView.view ? ListView.view.width : 0
                        height: rowType === "header" ? 52 : grid.tileSize + Theme.tileGap

                        // Month heading: click to fold / unfold the month
                        AbstractButton {
                            id: header
                            objectName: "monthHeader"
                            visible: row.rowType === "header"
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            height: 40
                            hoverEnabled: true
                            Accessible.role: Accessible.Heading
                            Accessible.name: row.title + (row.collapsed ? ", folded" : "")
                            onClicked: library.toggleMonth(row.index)
                            background: Rectangle {
                                radius: 6
                                color: header.hovered ? "#262626" : "transparent"
                                border.width: header.visualFocus ? 2 : 0
                                border.color: Theme.accent
                            }
                            contentItem: RowLayout {
                                spacing: 10
                                Icon {
                                    Layout.leftMargin: 4
                                    path: row.collapsed ? Icons.chevronRight : Icons.chevronDown
                                    size: 16
                                    color: header.hovered ? Theme.text : Theme.textDim
                                    strokeWidth: 2
                                }
                                Label {
                                    text: row.title
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: row.meta
                                    font.pixelSize: 12
                                    color: Theme.textDim
                                    elide: Text.ElideRight
                                }
                                FlatButton {
                                    id: selectMonth
                                    readonly property bool all: {
                                        library.selectedCount  // re-evaluate when the selection changes
                                        return row.rowType === "header" && library.monthSelected(row.index)
                                    }
                                    objectName: "selectMonth"
                                    implicitHeight: 28
                                    opacity: header.hovered || all ? 1 : 0.55
                                    text: all ? "Unselect month" : "Select month"
                                    tip: "Select every item in " + row.title + " (Shift+click a photo to select a range)"
                                    onClicked: library.selectMonth(row.index)
                                }
                                FlatButton {
                                    objectName: "tagMonth"
                                    implicitHeight: 28
                                    opacity: header.hovered ? 1 : 0.55
                                    text: "Tag month…"
                                    tip: "Select every item in " + row.title + " and tag them"
                                    visible: !library.readOnly
                                    onClicked: {
                                        if (!selectMonth.all) library.selectMonth(row.index)
                                        page.addTags()
                                    }
                                }
                            }
                        }

                        Row {
                            visible: row.rowType === "tiles"
                            spacing: Theme.tileGap
                            // A count, not the tiles array: when a row's data changes (selection,
                            // print badge) the tiles update in place instead of being rebuilt, so
                            // their thumbnails stay on screen.
                            Repeater {
                                model: row.tiles.length
                                delegate: Tile {
                                    required property int index
                                    tile: row.tiles[index] || ({})
                                    size: grid.tileSize
                                    onOpen: (index) => page.open(index)
                                    onToggle: (index) => library.toggleSelected(index)
                                    onExtend: (index) => library.extendSelection(index)
                                    onHover: (index, on) => {
                                        if (on) page.hoverIndex = index
                                        else if (page.hoverIndex === index) page.hoverIndex = -1
                                    }
                                }
                            }
                        }
                    }

                    Label {
                        anchors.centerIn: parent
                        visible: grid.count === 0
                        text: library.count === 0 && library.kind === "all" && !library.isSearch
                              ? "The library is empty. Drop folders into the Inbox and choose Import from Inbox, or run: photolib import <folder> --library " + library.libraryRoot
                              : "Nothing matches these filters."
                        color: Theme.textDim
                        wrapMode: Text.WordWrap
                        width: Math.min(parent.width - 48, 520)
                        horizontalAlignment: Text.AlignHCenter
                    }
                }

                // Always shown and wide enough to grab: the style's default hides it until hovered.
                ScrollBar {
                    id: gridBar
                    objectName: "gridScrollBar"
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    anchors.right: parent.right
                    anchors.rightMargin: 4
                    width: 14
                    policy: ScrollBar.AlwaysOn
                    minimumSize: 0.04
                    visible: grid.contentHeight > grid.height
                    contentItem: Item {
                        implicitWidth: 14
                        implicitHeight: 40
                        Rectangle {
                            // thinner until the mouse is near, like Windows 11, but always visible
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: gridBar.hovered || gridBar.pressed ? 10 : 6
                            height: parent.height
                            radius: width / 2
                            color: gridBar.pressed ? Theme.accent : gridBar.hovered ? "#9a9a9a" : "#6b6b6b"
                            Behavior on width { NumberAnimation { duration: 100 } }
                        }
                    }
                    background: Rectangle {
                        radius: 7
                        color: gridBar.hovered || gridBar.pressed ? "#2a2a2a" : "transparent"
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
                        FlatButton { variant: "accent"; text: "Add tags"; implicitHeight: 32; tip: "Add tags (T)"; onClicked: page.addTags() }
                        FlatButton { text: "Add to album"; implicitHeight: 32; onClicked: page.addToAlbum() }
                        FlatButton { text: "Add to print"; implicitHeight: 32; tip: "Add to the print queue, or take out if all are in it (P)"; onClicked: library.togglePrint(-1) }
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
                        width: ListView.view ? ListView.view.width : 0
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
                Label { text: library.statusText; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideRight; Layout.maximumWidth: parent.width * 0.6 }
                Label { text: "Library on " + library.libraryRoot; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle; Layout.fillWidth: true }
            }
        }
    }
}
