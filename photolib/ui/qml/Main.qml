import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 1440
    height: 900
    minimumWidth: 1000
    minimumHeight: 600
    visible: true
    title: "Photo Library"
    color: Theme.bg
    font.family: Theme.fontFamily
    font.pixelSize: 14

    palette.accent: Theme.accent
    palette.highlight: Theme.accent
    palette.window: Theme.bg
    palette.windowText: Theme.text

    // timeline | videos | albums | people | places | tags | backup
    property string section: "timeline"
    // index into library.items while the viewer is open, else -1
    property int viewerIndex: -1

    readonly property bool onTimeline: section === "timeline" || section === "videos"
    readonly property bool onAlbums: section === "albums" || section === "people" || section === "places"
    readonly property bool typing: activeFocusItem !== null && activeFocusItem.hasOwnProperty("cursorPosition")

    function openViewer(index) { viewerIndex = index }
    function closeViewer() {
        var back = viewerIndex
        viewerIndex = -1
        timelinePage.reveal(back)
    }
    function selectSection(name) {
        if (name === "videos") library.kind = "video"
        else if (name === "timeline" && section === "videos") library.kind = "all"
        if (name === "albums") library.albumKind = "all"
        else if (name === "people") library.albumKind = "people"
        else if (name === "places") library.albumKind = "place"
        section = name
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        visible: win.viewerIndex < 0

        Sidebar {
            Layout.fillHeight: true
            Layout.preferredWidth: 248
            section: win.section
            onNavigate: (name) => win.selectSection(name)
            onOpenSmartAlbum: (id) => { win.selectSection("timeline"); library.openSavedSearch(id) }
        }

        TimelinePage {
            id: timelinePage
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.onTimeline
            heading: win.section === "videos" ? "Videos" : "Timeline"
            onOpen: (index) => win.openViewer(index)
            onAddTags: bulkTag.open()
            onAddToAlbum: albumPicker.open()
        }

        AlbumsPage {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.onAlbums
            heading: win.section === "people" ? "People" : win.section === "places" ? "Places" : "Albums"
            onOpenAlbum: (name) => { win.selectSection("timeline"); library.openTag(name) }
            onManageTags: win.section = "tags"
            onNewSmartAlbum: {
                win.selectSection("timeline")
                library.clearSearch()
                timelinePage.smartAlbumHint = true
                timelinePage.focusSearch()
            }
        }

        ManageTagsPage {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.section === "tags"
            onBack: win.section = "albums"
        }

        BackupPage {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.section === "backup"
        }
    }

    // A known backup drive was plugged in (CLAUDE.md §7): offer to sync.
    Connections {
        target: backup
        function onDrivePlugged(targetId, label, lastSync) {
            syncPrompt.targetId = targetId
            syncPrompt.label = label
            syncPrompt.lastSync = lastSync
            syncPrompt.open()
        }
    }
    Dialog {
        id: syncPrompt
        objectName: "syncPrompt"
        property int targetId: -1
        property string label: ""
        property string lastSync: ""
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: 460
        title: label + " is plugged in"
        Label {
            width: syncPrompt.availableWidth
            wrapMode: Text.WordWrap
            text: (syncPrompt.lastSync === "Never synced" ? "This drive has never been synced."
                                                          : "Last synced " + syncPrompt.lastSync.toLowerCase() + ".")
                  + " Sync now? New photos and videos are copied and checked; you can keep using the app."
        }
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        background: Rectangle { color: Theme.field; radius: 8; border.color: "#3d3d3d" }
        footer: DialogButtonBox {
            FlatButton { variant: "accent"; text: "Sync now"; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            FlatButton { variant: "field"; text: "Not now"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: { backup.syncNow(targetId); win.selectSection("backup") }
    }

    BulkTagPopup { id: bulkTag; objectName: "bulkTag" }
    AlbumPickerPopup { id: albumPicker; objectName: "albumPicker" }

    // T: tag the selection (CLAUDE.md §6). Ctrl+A: select everything shown.
    Shortcut {
        sequence: "T"
        enabled: win.onTimeline && win.viewerIndex < 0 && library.selectedCount > 0 && !win.typing
        onActivated: bulkTag.open()
    }
    Shortcut {
        sequences: [StandardKey.SelectAll]
        enabled: win.onTimeline && win.viewerIndex < 0 && !win.typing
        onActivated: library.selectAll()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: win.viewerIndex < 0
        onActivated: { win.selectSection(win.onTimeline ? win.section : "timeline"); timelinePage.focusSearch() }
    }

    Loader {
        anchors.fill: parent
        active: win.viewerIndex >= 0
        sourceComponent: ViewerPage {
            index: win.viewerIndex
            onIndexChanged: win.viewerIndex = index
            onClosed: win.closeViewer()
        }
    }
}
