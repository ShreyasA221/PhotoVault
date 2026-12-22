import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "Icons.js" as Icons

// Settings (CLAUDE.md §8): the library, its folders, the folder names that never become tags,
// and the folder-name rules. Every change is saved the moment it is made, and says so: a line
// beside the setting ("✓ Saved") plus a short notice at the bottom of the window.
Item {
    id: page

    // one status line per section: { text, ok }
    property string foldersStatus: ""
    property bool foldersOk: true

    function folderResult(err, what) {
        foldersOk = err === ""
        foldersStatus = foldersOk ? "✓ " + what : err
        if (foldersOk) { library.notify(what); foldersTimer.restart() }
    }
    Timer { id: foldersTimer; interval: 4000; onTriggered: if (page.foldersOk) page.foldersStatus = "" }

    FolderDialog {
        id: dumpDialog
        title: "Choose the Inbox folder (where you drop folders to import)"
        onAccepted: page.folderResult(importer.setDumpPath(selectedFolder.toString()), "Inbox folder saved")
    }
    FolderDialog {
        id: printDialog
        title: "Choose the folder for lab prints"
        onAccepted: page.folderResult(prints.setPrintFolder(selectedFolder.toString()), "Print folder saved")
    }
    function openFolder(path) { Qt.openUrlExternally("file:///" + path.replace(/\\/g, "/")) }

    component SectionTitle: Label {
        Layout.topMargin: 12
        font.pixelSize: 20
        font.weight: Font.DemiBold
        Accessible.role: Accessible.Heading
    }
    component Note: Label {
        Layout.fillWidth: true
        Layout.maximumWidth: 760
        font.pixelSize: 12
        color: Theme.textDim
        wrapMode: Text.WordWrap
    }
    component Card: Rectangle {
        default property alias content: inner.data
        Layout.fillWidth: true
        Layout.maximumWidth: 900
        implicitHeight: inner.implicitHeight + 36
        radius: 8
        color: Theme.card
        border.color: "#333333"
        ColumnLayout { id: inner; anchors.fill: parent; anchors.margins: 18; spacing: 10 }
    }

    ScrollView {
        id: scroller
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroller.availableWidth
            spacing: 0

            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 32
                Layout.rightMargin: 32
                Layout.topMargin: 24
                Layout.bottomMargin: 32
                spacing: 12

                Label { text: "Settings"; font.pixelSize: 28; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                Note {
                    text: library.readOnly
                          ? "This is a backup copy, opened view only: settings can be read here but not changed."
                          : "Changes are saved as soon as you press Save, Add or choose a folder; a ✓ appears next to what was saved."
                }

                // ------------------------------------------------ library
                SectionTitle { text: "Library" }
                Card {
                    GridLayout {
                        columns: 3
                        columnSpacing: 16
                        rowSpacing: 12
                        Label { text: "Name"; font.pixelSize: 13; color: Theme.textDim }
                        Label { text: library.libraryName; font.pixelSize: 14; font.weight: Font.DemiBold }
                        FlatButton {
                            variant: "field"; text: "Switch library…"
                            tip: "Close this library and choose another (or make a new one)"
                            onClicked: appSettings.switchLibrary()
                        }
                        Label { text: "Location"; font.pixelSize: 13; color: Theme.textDim }
                        Label { text: library.libraryRoot; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideMiddle }
                        FlatButton { variant: "field"; text: "Open folder"; onClicked: page.openFolder(library.libraryRoot) }
                    }
                }

                // ------------------------------------------------ folders
                SectionTitle { text: "Folders" }
                Card {
                    GridLayout {
                        Layout.fillWidth: true
                        columns: 3
                        columnSpacing: 16
                        rowSpacing: 12
                        Label { text: "Inbox folder"; font.pixelSize: 13; color: Theme.textDim }
                        Label { objectName: "inboxPath"; text: importer.dumpPath; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideMiddle }
                        RowLayout {
                            spacing: 8
                            FlatButton { objectName: "changeInbox"; variant: "field"; text: "Change…"; enabled: !library.readOnly; onClicked: dumpDialog.open() }
                            FlatButton { variant: "field"; text: "Open"; onClicked: page.openFolder(importer.dumpPath) }
                        }
                        Label { text: "Print folder"; font.pixelSize: 13; color: Theme.textDim }
                        Label { objectName: "printPath"; text: prints.printFolder; font.pixelSize: 13; Layout.fillWidth: true; elide: Text.ElideMiddle }
                        RowLayout {
                            spacing: 8
                            FlatButton { variant: "field"; text: "Change…"; enabled: !library.readOnly; onClicked: printDialog.open() }
                            FlatButton {
                                objectName: "printDefault"
                                visible: !prints.printFolderIsDefault && !library.readOnly
                                variant: "field"; text: "Use default"
                                tip: "Prints go to the Prints folder inside the library"
                                onClicked: page.folderResult(prints.setPrintFolder(""), "Print folder set back to the default")
                            }
                            FlatButton { variant: "field"; text: "Open"; onClicked: page.openFolder(prints.printFolder) }
                        }
                    }
                    Label {
                        objectName: "foldersStatus"
                        visible: page.foldersStatus !== ""
                        text: page.foldersStatus
                        color: page.foldersOk ? Theme.good : Theme.warn
                        font.pixelSize: 12
                    }
                }

                // ------------------------------------------------ ignore list
                SectionTitle { text: "Folder names that never become tags" }
                Note { text: "Used by the next import. Camera folders like DCIM are always skipped. Click × on a name to take it off the list." }
                Card {
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: library.tagIgnore
                            delegate: Chip {
                                required property string modelData
                                text: modelData
                                fontSize: 13
                                removable: !library.readOnly
                                onRemoved: library.removeIgnore(modelData)
                            }
                        }
                    }
                    SaveField {
                        objectName: "ignoreField"
                        visible: !library.readOnly
                        Layout.fillWidth: true
                        placeholderText: "Folder name, e.g. Misc"
                        buttonText: "Add"
                        savedText: "Added"
                        clearAfterSave: true
                        saver: function (t) { return library.addIgnore(t) }
                    }
                }

                // ------------------------------------------------ rules
                SectionTitle { objectName: "rulesHeading"; text: "Folder-name rules" }
                Note {
                    text: "A folder whose name makes the tag on the left gets the tag on the right instead, in every future import. "
                          + "Renaming or merging a tag (in Manage tags, or on the import review) adds a rule here."
                }
                Card {
                    Repeater {
                        model: library.tagRules
                        delegate: RowLayout {
                            required property var modelData
                            spacing: 10
                            Label { text: modelData.name; font.pixelSize: 14; Layout.preferredWidth: 240; elide: Text.ElideRight }
                            Label { text: "→"; color: Theme.textDim }
                            Label { text: modelData.tag; font.pixelSize: 14; font.weight: Font.DemiBold; Layout.preferredWidth: 240; elide: Text.ElideRight }
                            FlatButton { implicitHeight: 28; text: "Remove"; tip: "Folders called " + modelData.name + " make that tag again"
                                         visible: !library.readOnly; onClicked: library.removeTagRule(modelData.name) }
                        }
                    }
                    Label {
                        visible: library.tagRules.length === 0
                        text: "No rules yet."
                        font.pixelSize: 13
                        color: Theme.off
                    }
                    RowLayout {
                        id: ruleRow
                        visible: !library.readOnly
                        spacing: 8
                        property string status: ""
                        property bool ok: true
                        function add() {
                            var err = library.addTagRule(ruleFrom.text, ruleTo.text)
                            ok = err === ""
                            status = ok ? "✓ Rule saved" : err
                            if (ok) { ruleFrom.text = ""; ruleTo.text = ""; ruleTimer.restart() }
                        }
                        TextField { id: ruleFrom; objectName: "ruleFrom"; implicitWidth: 220; placeholderText: "Folder name, e.g. Diwali pics"
                                    onTextEdited: ruleRow.status = ""; onAccepted: ruleTo.forceActiveFocus() }
                        Label { text: "→"; color: Theme.textDim }
                        TextField { id: ruleTo; objectName: "ruleTo"; implicitWidth: 220; placeholderText: "Tag, e.g. Diwali"
                                    onTextEdited: ruleRow.status = ""; onAccepted: ruleRow.add() }
                        FlatButton {
                            id: addRule
                            objectName: "addRule"
                            variant: "accent"
                            implicitHeight: 32
                            text: "Add rule"
                            enabled: ruleFrom.text.trim() !== "" && ruleTo.text.trim() !== ""
                            onClicked: ruleRow.add()
                        }
                        Label { id: ruleError; objectName: "ruleStatus"; text: ruleRow.status; visible: text !== ""
                                color: ruleRow.ok ? Theme.good : Theme.warn; font.pixelSize: 12 }
                        Timer { id: ruleTimer; interval: 4000; onTriggered: if (ruleRow.ok) ruleRow.status = "" }
                    }
                }
            }
        }
    }
}
