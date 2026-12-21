import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 1440
    height: 900
    minimumWidth: 900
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

    // "timeline" | "videos" | "albums" | "people" | "places"
    property string section: "timeline"
    // index into library.items while the viewer is open, else -1
    property int viewerIndex: -1

    function openViewer(index) { viewerIndex = index }
    function closeViewer() {
        var back = viewerIndex
        viewerIndex = -1
        timelinePage.reveal(back)
    }
    function selectSection(name) {
        section = name
        if (name === "videos") library.kind = "video"
        else if (name === "timeline" && library.kind === "video") library.kind = "all"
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
        }

        TimelinePage {
            id: timelinePage
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: win.section === "timeline" || win.section === "videos"
            heading: win.section === "videos" ? "Videos" : "Timeline"
            onOpen: (index) => win.openViewer(index)
        }

        ComingLater {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !timelinePage.visible
            heading: win.section.charAt(0).toUpperCase() + win.section.slice(1)
        }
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
