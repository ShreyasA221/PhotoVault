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
    title: "Photo Library – " + library.libraryName
    color: Theme.bg
    font.family: Theme.fontFamily
    font.pixelSize: 14

    palette.accent: Theme.accent
    palette.highlight: Theme.accent
    palette.window: Theme.bg
    palette.windowText: Theme.text

    // timeline | videos | albums | people | places | tags | backup | import | prints
    property string section: "timeline"
    // index into library.items while the viewer is open, else -1
    property int viewerIndex: -1
    // index into library.items while pick mode (full-screen print picking) is open, else -1
    property int pickIndex: -1

    readonly property bool onTimeline: section === "timeline" || section === "videos"
    readonly property bool onAlbums: section === "albums" || section === "people" || section === "places"
    readonly property bool typing: activeFocusItem !== null && activeFocusItem.hasOwnProperty("cursorPosition")

    function openViewer(index) { viewerIndex = index }
    function closeViewer() {
        var back = viewerIndex
        viewerIndex = -1
        timelinePage.reveal(back)
    }
    function openPick(index) {
        if (section !== "timeline" && section !== "videos") selectSection("timeline")
        pickIndex = Math.max(0, index)
    }
    function closePick() {
        var back = pickIndex
        pickIndex = -1
        timelinePage.reveal(back)
    }
    function showToast(text) { toast.text = text; toast.opacity = 1; toastTimer.restart() }
    // An album opened from Albums / People / Places: the timeline shows just that album, titled
    // with its name and with a way back.
    property string albumName: ""
    property string albumFrom: "albums"
    readonly property bool inAlbum: albumName !== "" && section === "timeline"
                                    && library.searchTags.length === 1 && library.searchTags[0] === albumName
    function openAlbum(name) {
        albumFrom = section
        selectSection("timeline")
        library.openTag(name)
        albumName = name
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
        visible: win.viewerIndex < 0 && win.pickIndex < 0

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
            heading: win.section === "videos" ? "Videos" : win.inAlbum ? win.albumName : "Timeline"
            backLabel: win.inAlbum ? (win.albumFrom === "people" ? "People" : win.albumFrom === "places" ? "Places" : "Albums") : ""
            onBack: { library.clearSearch(); win.albumName = ""; win.selectSection(win.albumFrom) }
            onOpen: (index) => win.openViewer(index)
            onAddTags: bulkTag.open()
            onAddToAlbum: albumPicker.open()
            onPick: (index) => win.openPick(index)
        }

        AlbumsPage {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.onAlbums
            heading: win.section === "people" ? "People" : win.section === "places" ? "Places" : "Albums"
            onOpenAlbum: (name) => win.openAlbum(name)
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

        PrintQueuePage {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.section === "prints"
            onPick: { win.selectSection("timeline"); win.openPick(timelinePage.firstVisibleItem()) }
            onOpenItem: (itemId) => {
                var i = library.indexOfItem(itemId)
                if (i < 0) { library.clearSearch(); i = library.indexOfItem(itemId) }
                if (i >= 0) win.openViewer(i)
            }
        }

        ImportPage {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.section === "import"
            onShowTimeline: win.selectSection("timeline")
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

    // Print queue (CLAUDE.md §13): "Printed on <date>. Add again?" and short notices.
    Connections {
        target: library
        function onPrintAgainAsked(ids, question) {
            printAgain.ids = ids
            printAgain.question = question
            printAgain.open()
        }
        function onPrintNotice(text) { win.showToast(text) }
    }
    Dialog {
        id: printAgain
        objectName: "printAgain"
        property var ids: []
        property string question: ""
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: 440
        title: "Already printed"
        Label {
            width: printAgain.availableWidth
            wrapMode: Text.WordWrap
            text: printAgain.question + " Extra copies are fine; each print is remembered."
        }
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        background: Rectangle { color: Theme.field; radius: 8; border.color: "#3d3d3d" }
        footer: DialogButtonBox {
            FlatButton { variant: "accent"; text: "Add again"; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
            FlatButton { variant: "field"; text: "Cancel"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: library.printAgain(ids)
        // give the keyboard back to pick mode / the viewer
        onClosed: if (pickLoader.item) pickLoader.item.forceActiveFocus(); else if (viewerLoader.item) viewerLoader.item.forceActiveFocus()
    }

    BulkTagPopup { id: bulkTag; objectName: "bulkTag" }
    AlbumPickerPopup { id: albumPicker; objectName: "albumPicker" }

    // T: tag the selection (CLAUDE.md §6). Ctrl+A: select everything shown.
    Shortcut {
        sequence: "T"
        enabled: win.onTimeline && win.viewerIndex < 0 && library.selectedCount > 0 && !win.typing
        onActivated: bulkTag.open()
    }
    // P: add the selection (or the photo under the mouse) to the print queue, or take it out
    Shortcut {
        sequence: "P"
        enabled: win.onTimeline && win.viewerIndex < 0 && win.pickIndex < 0 && !win.typing
        onActivated: timelinePage.togglePrint()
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
        id: pickLoader
        anchors.fill: parent
        active: win.pickIndex >= 0
        sourceComponent: PickPage {
            index: win.pickIndex
            onIndexChanged: win.pickIndex = index
            onClosed: win.closePick()
        }
    }

    Loader {
        id: viewerLoader
        anchors.fill: parent
        active: win.viewerIndex >= 0
        sourceComponent: ViewerPage {
            index: win.viewerIndex
            onIndexChanged: win.viewerIndex = index
            onClosed: win.closeViewer()
        }
    }

    // Toast: short notices (print queue changes)
    Rectangle {
        id: toast
        objectName: "toast"
        property alias text: toastLabel.text
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 84
        width: toastLabel.implicitWidth + 32
        height: 40
        radius: 8
        color: "#2c2c2c"
        border.color: "#3d3d3d"
        opacity: 0
        visible: opacity > 0
        z: 10
        Behavior on opacity { NumberAnimation { duration: 150 } }
        Accessible.role: Accessible.AlertMessage
        Accessible.name: toastLabel.text
        Label { id: toastLabel; anchors.centerIn: parent; color: Theme.text }
        Timer { id: toastTimer; interval: 2500; onTriggered: toast.opacity = 0 }
    }
}
