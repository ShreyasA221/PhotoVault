import QtQml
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

    // timeline | videos | albums | people | places | tags | progress | backup | import | prints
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
    function showToast(text, ok) {
        toast.ok = ok === undefined ? true : ok
        toast.text = text
        toast.opacity = 1
        toastTimer.interval = toast.ok ? 3000 : 5000
        toastTimer.restart()
    }
    // An album opened from Albums / People / Places: the timeline shows just that album, titled
    // with its name and with a way back.
    property string albumName: ""
    property string albumFrom: "albums"
    readonly property bool inAlbum: albumName !== "" && section === "timeline"
                                    && library.searchTags.length === 1 && library.searchTags[0] === albumName
    function openAlbum(name) {
        navigate(function () {
            albumFrom = onAlbums ? section : "albums"
            selectSection("timeline")
            library.openTag(name)
            albumName = name
        })
    }

    // ------------------------------------------------------------ navigation
    // Every move between places goes through navigate(), so Back and Forward can return to it:
    // a place is the page, the search and filters, and the open album.
    property var history: []
    property int histIndex: -1
    property bool restoring: false
    readonly property bool canBack: viewerIndex >= 0 || histIndex > 0
    readonly property bool canForward: histIndex >= 0 && histIndex < history.length - 1
    readonly property var sectionNames: ({
        timeline: "Timeline", videos: "Videos", albums: "Albums", people: "People", places: "Places",
        tags: "Manage tags", progress: "Progress", prints: "Print queue", import: "Import from Inbox",
        backup: "Backup", settings: "Settings" })

    function currentPlace() {
        return { section: section, filter: library.filterState(), album: albumName, albumFrom: albumFrom }
    }
    function samePlace(a, b) { return !!a && !!b && a.section === b.section && a.filter === b.filter && a.album === b.album }
    function navigate(action) {
        if (restoring) { action(); return }
        if (histIndex >= 0) history[histIndex] = currentPlace()  // remember how the page was left
        action()
        var here = currentPlace()
        if (histIndex >= 0 && samePlace(history[histIndex], here)) return
        var h = history.slice(0, histIndex + 1)
        h.push(here)
        if (h.length > 100) h.shift()
        history = h
        histIndex = h.length - 1
    }
    function restorePlace(p) {
        restoring = true
        library.restoreFilter(p.filter)
        if (p.section === "albums") library.albumKind = "all"
        else if (p.section === "people") library.albumKind = "people"
        else if (p.section === "places") library.albumKind = "place"
        section = p.section
        albumName = p.album
        albumFrom = p.albumFrom
        restoring = false
    }
    function goBack() {
        if (pickIndex >= 0) { closePick(); return }
        if (viewerIndex >= 0) { closeViewer(); return }
        if (histIndex <= 0) return
        history[histIndex] = currentPlace()
        histIndex--
        restorePlace(history[histIndex])
    }
    function goForward() {
        if (!canForward || viewerIndex >= 0 || pickIndex >= 0) return
        history[histIndex] = currentPlace()
        histIndex++
        restorePlace(history[histIndex])
    }
    function leaveOverlays() {
        if (pickIndex >= 0) pickIndex = -1
        if (viewerIndex >= 0) viewerIndex = -1
    }
    // a page from the sidebar, Ctrl+1..9 or Go to. Timeline from inside an album shows everything.
    function goSection(name) {
        leaveOverlays()
        navigate(function () {
            // leaving an album closes it; Timeline while on the timeline shows everything again
            if (inAlbum || (name === "timeline" && section === "timeline")) { library.clearSearch(); albumName = "" }
            selectSection(name)
        })
    }
    function goHome() {
        leaveOverlays()
        navigate(function () { albumName = ""; library.clearSearch(); selectSection("timeline") })
    }
    function goFiltered(tags, year, untagged) {
        leaveOverlays()
        navigate(function () { albumName = ""; selectSection("timeline"); library.openFiltered(tags, year, untagged) })
    }
    function goSmartAlbum(id) {
        leaveOverlays()
        navigate(function () { albumName = ""; selectSection("timeline"); library.openSavedSearch(id) })
    }
    // the timeline with nothing filtered, scrolled to a month ("2019-10") or one item
    function goMonth(month) {
        leaveOverlays()
        navigate(function () { albumName = ""; library.clearSearch(); selectSection("timeline") })
        Qt.callLater(function () { timelinePage.reveal(library.firstIndexOfMonth(month)) })
    }
    function goItem(itemId) {
        leaveOverlays()
        navigate(function () { albumName = ""; library.clearSearch(); selectSection("timeline") })
        Qt.callLater(function () { timelinePage.reveal(library.indexOfItem(itemId)) })
    }
    function goTarget(t) {
        if (t.kind === "section") goSection(t.key)
        else if (t.kind === "album") { leaveOverlays(); openAlbum(t.key) }
        else if (t.kind === "year") goFiltered([], parseInt(t.key), false)
        else if (t.kind === "month") goMonth(t.key)
        else if (t.kind === "smart") goSmartAlbum(parseInt(t.key))
        else if (t.key === "untagged") goFiltered([], 0, true)
        else if (t.key === "switch") appSettings.switchLibrary()
        else if (t.key === "shortcuts") shortcutsPopup.open()
    }
    // where you are, as clickable steps: Home › People › Aai
    readonly property var crumbs: {
        var label = library.filterLabel
        var c = [{ label: library.libraryName, target: section === "timeline" && label === "" && !inAlbum ? "" : "home" }]
        if (inAlbum) {
            c.push({ label: sectionNames[albumFrom] || "Albums", target: "section:" + albumFrom })
            c.push({ label: albumName, target: "" })
        } else if (section === "tags") {
            c.push({ label: "Albums", target: "section:albums" })
            c.push({ label: "Manage tags", target: "" })
        } else if (section !== "timeline" || label !== "") {
            if (section === "videos") label = label.split(" · ").filter(function (p) { return p !== "videos" }).join(" · ")
            var filtered = onTimeline && label !== ""
            c.push({ label: sectionNames[section] || section, target: filtered ? "clear:" + section : "" })
            if (filtered) c.push({ label: label, target: "" })
        }
        return c
    }
    function followCrumb(target) {
        if (target === "home") goHome()
        else if (target.indexOf("section:") === 0) goSection(target.substring(8))
        else if (target.indexOf("clear:") === 0) {
            navigate(function () { albumName = ""; library.clearSearch(); selectSection(target.substring(6)) })
        }
    }
    Component.onCompleted: { history = [currentPlace()]; histIndex = 0 }

    function selectSection(name) {
        if (name === "videos") library.kind = "video"
        else if (section === "videos") library.kind = "all"  // leaving Videos
        if (name === "albums") library.albumKind = "all"
        else if (name === "people") library.albumKind = "people"
        else if (name === "places") library.albumKind = "place"
        section = name
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        visible: win.viewerIndex < 0 && win.pickIndex < 0

        // the mouse's Back / Forward side buttons
        TapHandler {
            acceptedButtons: Qt.BackButton | Qt.ForwardButton
            onTapped: (point, button) => button === Qt.BackButton ? win.goBack() : win.goForward()
        }

        Sidebar {
            Layout.fillHeight: true
            Layout.preferredWidth: 248
            section: win.section
            onNavigate: (name) => win.goSection(name)
            onOpenSmartAlbum: (id) => win.goSmartAlbum(id)
        }

        ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: 0

        NavBar {
            objectName: "navBar"
            Layout.fillWidth: true
            crumbs: win.crumbs
            canBack: win.canBack
            canForward: win.canForward
            onBack: win.goBack()
            onForward: win.goForward()
            onCrumb: (target) => win.followCrumb(target)
            onGoTo: goTo.open()
            onShortcuts: shortcutsPopup.open()
        }

        Item {
        Layout.fillWidth: true
        Layout.fillHeight: true

        TimelinePage {
            id: timelinePage
            anchors.fill: parent
            visible: win.onTimeline
            heading: win.section === "videos" ? "Videos" : win.inAlbum ? win.albumName : "Timeline"
            backLabel: ""  // the breadcrumb above leads back
            inAlbum: win.inAlbum
            onBack: win.goSection(win.albumFrom)
            onOpen: (index) => win.openViewer(index)
            onAddTags: bulkTag.open()
            onAddToAlbum: albumPicker.open()
            onPick: (index) => win.openPick(index)
        }

        AlbumsPage {
            anchors.fill: parent
            visible: win.onAlbums
            heading: win.section === "people" ? "People" : win.section === "places" ? "Places" : "Albums"
            onOpenAlbum: (name) => win.openAlbum(name)
            onManageTags: win.goSection("tags")
            onNewSmartAlbum: {
                win.goHome()
                timelinePage.smartAlbumHint = true
                timelinePage.focusSearch()
            }
        }

        ManageTagsPage {
            anchors.fill: parent
            visible: win.section === "tags"
            onBack: win.goSection("albums")
        }

        ProgressPage {
            objectName: "progressPage"
            anchors.fill: parent
            visible: win.section === "progress"
            onOpenFiltered: (tags, year, untagged) => win.goFiltered(tags, year, untagged)
            onOpenAlbum: (name) => win.openAlbum(name)
            onNavigate: (name) => win.goSection(name)
        }

        BackupPage {
            anchors.fill: parent
            visible: win.section === "backup"
        }
        SettingsPage {
            objectName: "settingsPage"
            anchors.fill: parent
            visible: win.section === "settings"
        }

        PrintQueuePage {
            anchors.fill: parent
            visible: win.section === "prints"
            onPick: { win.goSection("timeline"); win.openPick(timelinePage.firstVisibleItem()) }
            onOpenItem: (itemId) => {
                var i = library.indexOfItem(itemId)
                if (i < 0) { win.goHome(); i = library.indexOfItem(itemId) }
                if (i >= 0) win.openViewer(i)
            }
        }

        ImportPage {
            anchors.fill: parent
            visible: win.section === "import"
            onShowTimeline: win.goHome()
        }
        }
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
        onAccepted: { backup.syncNow(targetId); win.goSection("backup") }
    }

    // Print queue (CLAUDE.md §13): "Printed on <date>. Add again?" and short notices.
    Connections {
        target: library
        // the open album was renamed or merged into another: stay in it, under its new name
        function onTagRenamed(oldName, newName) {
            if (win.albumName.toLowerCase() === oldName.toLowerCase()) win.albumName = newName
        }
        function onPrintAgainAsked(ids, question) {
            printAgain.ids = ids
            printAgain.question = question
            printAgain.open()
        }
        function onPrintNotice(text) { win.showToast(text) }
        // a setting or a tag change was saved (ok) or refused (not ok)
        function onNotice(text, ok) { win.showToast(text, ok) }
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
    GoToPopup { id: goTo; objectName: "goTo"; onChosen: (target) => win.goTarget(target) }
    ShortcutsPopup { id: shortcutsPopup; objectName: "shortcutsPopup" }

    // Getting around: Ctrl+K, Back / Forward, Ctrl+1..9 for the pages, F1 for the list of keys
    Shortcut { sequence: "Ctrl+K"; enabled: win.pickIndex < 0; onActivated: goTo.open() }
    // (not StandardKey.Back: on Windows that includes Backspace, which would jump away while tidying tags)
    Shortcut { sequence: "Alt+Left"; onActivated: win.goBack() }
    Shortcut { sequence: "Alt+Right"; onActivated: win.goForward() }
    Shortcut { sequence: "F1"; onActivated: shortcutsPopup.open() }
    Shortcut { sequence: "Ctrl+,"; enabled: win.pickIndex < 0; onActivated: win.goSection("settings") }
    Instantiator {
        model: ["timeline", "albums", "people", "places", "videos", "progress", "prints", "import", "backup"]
        delegate: Shortcut {
            required property string modelData
            required property int index
            sequence: "Ctrl+" + (index + 1)
            enabled: win.pickIndex < 0
            onActivated: win.goSection(modelData)
        }
    }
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
        onActivated: { if (!win.onTimeline) win.goSection("timeline"); timelinePage.focusSearch() }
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
            onOpenAlbum: (name) => { win.viewerIndex = -1; win.openAlbum(name) }
            onShowInTimeline: (itemId) => win.goItem(itemId)
        }
        TapHandler {
            acceptedButtons: Qt.BackButton
            onTapped: win.goBack()
        }
    }

    // Toast: short notices at the bottom: what was just saved (✓), or what went wrong
    Rectangle {
        id: toast
        objectName: "toast"
        property alias text: toastLabel.text
        property bool ok: true
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 84
        width: Math.min(toastRow.implicitWidth + 32, parent.width - 80)
        height: 40
        radius: 8
        color: "#2c2c2c"
        border.color: ok ? "#3d3d3d" : Theme.warn
        opacity: 0
        visible: opacity > 0
        z: 10
        Behavior on opacity { NumberAnimation { duration: 150 } }
        Accessible.role: Accessible.AlertMessage
        Accessible.name: toastLabel.text
        Row {
            id: toastRow
            anchors.centerIn: parent
            spacing: 8
            Label { text: toast.ok ? "✓" : "!"; color: toast.ok ? Theme.good : Theme.warn; font.weight: Font.Bold }
            Label { id: toastLabel; color: Theme.text; width: Math.min(implicitWidth, toast.parent.width - 140); elide: Text.ElideRight }
        }
        Timer { id: toastTimer; interval: 2500; onTriggered: toast.opacity = 0 }
    }
}
