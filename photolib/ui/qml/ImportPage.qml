import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "Icons.js" as Icons

// Import from the dump folder (CLAUDE.md §5, mockup "Import review"): Scan -> Review -> Move.
Item {
    id: page
    RenamePopup {
        id: reviewRename
        objectName: "reviewRename"
        property string oldName: ""
        hint: "For this import. The new name is remembered as a folder-name rule for future imports."
        saver: function (t) {
            var err = importer.renameTag(oldName, t)
            if (err === "") library.notify("Renamed “" + oldName + "” to “" + t.trim() + "”")
            return err
        }
    }
    signal showTimeline()
    property var dismissed: []   // clock suggestions the user chose to leave as they are
    property string dumpError: ""

    FolderDialog {
        id: dumpDialog
        title: "Choose the Inbox folder"
        onAccepted: page.dumpError = importer.setDumpPath(selectedFolder.toString())
    }

    readonly property var s: importer.summary
    readonly property int stepNo: importer.step === "review" ? 2 : importer.step === "moving" || importer.step === "done" ? 3 : 1

    function n(v) { return (v || 0).toLocaleString(Qt.locale(), "f", 0) }

    Connections {
        target: importer
        function onFinished() { resultDialog.open() }
    }

    ScrollView {
        id: scroller
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: statusBar.visible ? statusBar.top : parent.bottom
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: Math.min(scroller.availableWidth, 1160)
            x: Math.max(0, (scroller.availableWidth - width) / 2)
            spacing: 24

            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 32
                Layout.rightMargin: 32
                Layout.topMargin: 28
                Layout.bottomMargin: 32
                spacing: 24

                // ------------------------------------------------ heading + steps
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 16
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Label {
                            text: importer.step === "review" ? "Review before moving"
                                : importer.step === "scanning" ? "Scanning the Inbox"
                                : importer.step === "moving" ? "Moving files"
                                : importer.step === "done" ? "Import finished" : "Import from Inbox"
                            font.pixelSize: 28
                            font.weight: Font.DemiBold
                            Accessible.role: Accessible.Heading
                        }
                        Label {
                            Layout.fillWidth: true
                            text: importer.step === "review" ? "Nothing has moved yet. Check the dates and tags, then move the files into your library."
                                : importer.step === "moving" ? "You can pause at any time; scanning again picks up where it stopped."
                                : importer.step === "done" ? "The photos are in the timeline now; their thumbnails are being made in the background."
                                : "Drop folders into the Inbox, then scan. Nothing moves until you approve the review."
                            color: Theme.textMuted
                            wrapMode: Text.WordWrap
                        }
                    }
                    Repeater {
                        model: ["Scan", "Review", "Move"]
                        delegate: RowLayout {
                            required property string modelData
                            required property int index
                            spacing: 8
                            Rectangle {
                                visible: index > 0
                                width: 24; height: 1; color: "#444444"
                            }
                            Rectangle {
                                readonly property bool done: index + 1 < page.stepNo || importer.step === "done"
                                readonly property bool current: index + 1 === page.stepNo && importer.step !== "done"
                                width: 22; height: 22; radius: 11
                                color: current ? Theme.accent : done ? Theme.chip : "transparent"
                                border.color: current || done ? "transparent" : "#555555"
                                Label {
                                    anchors.centerIn: parent
                                    text: parent.done ? "✓" : (index + 1)
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    color: parent.current ? Theme.accentInk : Theme.text
                                }
                            }
                            Label {
                                text: modelData
                                font.pixelSize: 13
                                font.weight: index + 1 === page.stepNo ? Font.DemiBold : Font.Normal
                                color: index + 1 === page.stepNo ? Theme.text : Theme.textMuted
                            }
                        }
                    }
                }

                // ------------------------------------------------ message (any step)
                Rectangle {
                    visible: importer.message !== ""
                    Layout.fillWidth: true
                    implicitHeight: msgLabel.implicitHeight + 28
                    radius: 8
                    color: "#2a2a2a"
                    border.color: "#353535"
                    Label {
                        id: msgLabel
                        anchors.fill: parent
                        anchors.margins: 14
                        text: importer.message
                        wrapMode: Text.WordWrap
                    }
                }

                // ------------------------------------------------ start
                Rectangle {
                    visible: importer.step === "start" || importer.step === "done"
                    Layout.fillWidth: true
                    implicitHeight: startRow.implicitHeight + 40
                    radius: 8
                    color: Theme.card
                    border.color: "#333333"
                    RowLayout {
                        id: startRow
                        anchors.fill: parent
                        anchors.margins: 20
                        spacing: 16
                        Icon { path: Icons.folder; color: Theme.accent; size: 24 }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Label { text: "Inbox folder"; font.pixelSize: 12; color: Theme.textDim }
                            Label { Layout.fillWidth: true; text: importer.dumpPath; font.pixelSize: 15; elide: Text.ElideMiddle }
                            Label {
                                text: importer.dumpEntries === 0 ? "No photos or videos waiting"
                                    : (importer.dumpEntries >= importer.dumpCountCap ? page.n(importer.dumpCountCap) + "+" : page.n(importer.dumpEntries))
                                      + (importer.dumpEntries === 1 ? " photo or video waiting" : " photos and videos waiting")
                                font.pixelSize: 12
                                color: Theme.textDim
                            }
                        }
                        FlatButton {
                            visible: importer.step === "start"
                            variant: "field"
                            text: "Change…"
                            tip: "Choose another Inbox folder"
                            onClicked: dumpDialog.open()
                        }
                        FlatButton {
                            visible: importer.step === "done"
                            variant: "field"
                            text: "View in timeline"
                            onClicked: { importer.startOver(); page.showTimeline() }
                        }
                        FlatButton {
                            variant: "accent"
                            text: "Scan"
                            implicitHeight: 36
                            enabled: importer.dumpEntries > 0
                            onClicked: { page.dismissed = []; importer.scan() }
                        }
                    }
                }

                Label {
                    visible: page.dumpError !== "" && importer.step === "start"
                    text: page.dumpError
                    color: Theme.warn
                }

                // ------------------------------------------------ scanning
                ColumnLayout {
                    objectName: "scanProgress"
                    visible: importer.step === "scanning"
                    Layout.fillWidth: true
                    Layout.maximumWidth: 760
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        Label { Layout.fillWidth: true; text: importer.stage + "…"; font.weight: Font.DemiBold }
                        Label {
                            visible: importer.progress > 0
                            text: Math.floor(importer.progress * 100) + "%"
                            color: Theme.accent
                        }
                    }
                    // a real bar while reading dates and checking duplicates; it only moves back and
                    // forth while the folder is still being counted
                    ProgressBar { Layout.fillWidth: true; value: importer.progress; indeterminate: importer.phase === 0 || importer.progress === 0 }
                    Label { text: importer.progressText; visible: text !== ""; font.pixelSize: 12; color: Theme.textDim }
                }

                // ------------------------------------------------ review: summary cards
                GridLayout {
                    visible: importer.step === "review"
                    Layout.fillWidth: true
                    columns: Math.max(1, Math.floor(width / 190))
                    columnSpacing: 12
                    rowSpacing: 12
                    Repeater {
                        model: [
                            { value: page.s.found, text: "files found in the Inbox", color: Theme.text },
                            { value: page.s.toMove, text: "will move into " + page.n(page.s.months) + (page.s.months === 1 ? " month" : " months"), color: Theme.accent },
                            { value: page.s.duplicates, text: "exact duplicates, set aside", color: Theme.text },
                            { value: page.s.lowConfidence, text: "dates guessed from file time", color: page.s.lowConfidence ? Theme.warn : Theme.text },
                            { value: page.s.undated, text: "no date, go to Undated", color: Theme.text }
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            implicitHeight: cardCol.implicitHeight + 32
                            radius: 8
                            color: Theme.field
                            border.color: "#353535"
                            ColumnLayout {
                                id: cardCol
                                anchors.fill: parent
                                anchors.margins: 16
                                spacing: 4
                                Label { text: page.n(modelData.value); font.pixelSize: 26; font.weight: Font.DemiBold; color: modelData.color }
                                Label { Layout.fillWidth: true; text: modelData.text; font.pixelSize: 13; color: Theme.textMuted; wrapMode: Text.WordWrap }
                            }
                        }
                    }
                }

                // ------------------------------------------------ review: tags | ignore list + clock
                GridLayout {
                    visible: importer.step === "review"
                    Layout.fillWidth: true
                    columns: width > 860 ? 2 : 1
                    columnSpacing: 20
                    rowSpacing: 20

                    // Tags from folder names
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 3
                        Layout.alignment: Qt.AlignTop
                        implicitHeight: tagCol.implicitHeight + 40
                        radius: 8
                        color: Theme.card
                        border.color: "#333333"
                        ColumnLayout {
                            id: tagCol
                            anchors.fill: parent
                            anchors.margins: 20
                            spacing: 0
                            RowLayout {
                                Layout.bottomMargin: 6
                                Label { Layout.fillWidth: true; text: "Tags from folder names"; font.pixelSize: 16; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                                Label { text: importer.tagCount + " tags · click a name to rename"; font.pixelSize: 12; color: Theme.textDim }
                            }
                            Label {
                                visible: importer.tagCount === 0
                                Layout.topMargin: 8
                                text: "No folder names to turn into tags."
                                color: Theme.textDim
                            }
                            Repeater {
                                model: importer.tags
                                delegate: Item {
                                    id: tagRow
                                    required property string name
                                    required property int count
                                    required property string kind
                                    required property string kindLabel
                                    required property bool on
                                    required property bool existing
                                    required property string folders
                                    Layout.fillWidth: true
                                    implicitHeight: 44
                                    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#303030" }
                                    RowLayout {
                                        anchors.fill: parent
                                        spacing: 12
                                        CheckBox {
                                            implicitWidth: 28
                                            checked: tagRow.on
                                            onToggled: importer.setTagOn(tagRow.name, checked)
                                            Accessible.name: "Use the tag " + tagRow.name
                                        }
                                        Item {
                                            Layout.preferredWidth: 150
                                            implicitHeight: 32
                                            Label {
                                                anchors.verticalCenter: parent.verticalCenter
                                                width: parent.width
                                                text: tagRow.name
                                                font.weight: Font.DemiBold
                                                color: tagRow.on ? Theme.text : Theme.textDim
                                                elide: Text.ElideRight
                                                MouseArea {
                                                    anchors.fill: parent
                                                    cursorShape: Qt.IBeamCursor
                                                    onClicked: { reviewRename.oldName = tagRow.name; reviewRename.title = "Rename “" + tagRow.name + "”"; reviewRename.openFor(tagRow.name) }
                                                }
                                            }
                                        }
                                        Item {
                                            Layout.preferredWidth: 110
                                            implicitHeight: 32
                                            ComboBox {
                                                anchors.fill: parent
                                                visible: !tagRow.existing
                                                model: library.tagKinds
                                                textRole: "label"
                                                valueRole: "key"
                                                font.pixelSize: 12
                                                currentIndex: library.tagKinds.findIndex(k => k.key === tagRow.kind)
                                                onActivated: { importer.setTagKind(tagRow.name, currentValue); library.notify("“" + tagRow.name + "” will be " + ({ event: "an event", people: "a person", place: "a place" }[currentValue] || "an other tag")) }
                                                Accessible.name: "Kind of " + tagRow.name
                                            }
                                            Label {
                                                anchors.verticalCenter: parent.verticalCenter
                                                visible: tagRow.existing
                                                text: tagRow.kindLabel + " · in library"
                                                font.pixelSize: 12
                                                color: Theme.textMuted
                                            }
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: tagRow.folders
                                            font.pixelSize: 12
                                            color: Theme.textDim
                                            elide: Text.ElideRight
                                        }
                                        Label {
                                            Layout.preferredWidth: 64
                                            horizontalAlignment: Text.AlignRight
                                            text: page.n(tagRow.count)
                                            font.pixelSize: 13
                                            color: Theme.textSoft
                                        }
                                    }
                                }
                            }
                            Repeater {
                                model: importer.mergeSuggestions
                                delegate: Rectangle {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    Layout.topMargin: 16
                                    implicitHeight: 52
                                    radius: 6
                                    color: "#2f2f2f"
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 14
                                        anchors.rightMargin: 10
                                        spacing: 12
                                        Label {
                                            Layout.fillWidth: true
                                            textFormat: Text.StyledText
                                            text: "Looks like one tag: " + modelData.map(t => "<b>" + t + "</b>").join(", ")
                                            font.pixelSize: 13
                                            color: Theme.textSoft
                                            elide: Text.ElideRight
                                        }
                                        FlatButton {
                                            variant: "field"
                                            text: "Merge into " + modelData[0]
                                            onClicked: importer.mergeTags(modelData, modelData[0])
                                        }
                                    }
                                }
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 2
                        Layout.alignment: Qt.AlignTop
                        spacing: 20

                        // Folder names ignored
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: ignoreCol.implicitHeight + 40
                            radius: 8
                            color: Theme.card
                            border.color: "#333333"
                            ColumnLayout {
                                id: ignoreCol
                                anchors.fill: parent
                                anchors.margins: 20
                                spacing: 6
                                Label { text: "Folder names ignored"; font.pixelSize: 16; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                                Label { text: "These never become tags."; font.pixelSize: 13; color: Theme.textMuted; Layout.bottomMargin: 6 }
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Repeater {
                                        model: library.tagIgnore
                                        delegate: Chip {
                                            required property string modelData
                                            text: modelData
                                            removable: true
                                            onRemoved: library.removeIgnore(modelData)
                                        }
                                    }
                                }
                                SaveField {
                                    objectName: "reviewIgnoreField"
                                    Layout.fillWidth: true
                                    Layout.topMargin: 4
                                    fieldWidth: 150
                                    placeholderText: "Folder name"
                                    buttonText: "Add"
                                    savedText: "Added"
                                    clearAfterSave: true
                                    saver: function (t) { return library.addIgnore(t) }
                                }
                            }
                        }

                        // Camera clock
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: clockCol.implicitHeight + 40
                            radius: 8
                            color: Theme.card
                            border.color: "#333333"
                            ColumnLayout {
                                id: clockCol
                                anchors.fill: parent
                                anchors.margins: 20
                                spacing: 10
                                Label { text: "Camera clock"; font.pixelSize: 16; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                                Label {
                                    visible: importer.clockSuggestions.filter(c => c.applied || page.dismissed.indexOf(c.folder) < 0).length === 0
                                    Layout.fillWidth: true
                                    text: "Camera and phone times agree in every folder."
                                    font.pixelSize: 13
                                    color: Theme.textMuted
                                    wrapMode: Text.WordWrap
                                }
                                Repeater {
                                    model: importer.clockSuggestions.filter(c => c.applied || page.dismissed.indexOf(c.folder) < 0)
                                    delegate: ColumnLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        spacing: 10
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.text
                                            font.pixelSize: 13
                                            color: Theme.textMuted
                                            wrapMode: Text.WordWrap
                                        }
                                        RowLayout {
                                            spacing: 8
                                            FlatButton {
                                                visible: !modelData.applied
                                                variant: "field"
                                                text: "Shift by " + modelData.label
                                                onClicked: importer.applyShift(modelData.folder)
                                            }
                                            FlatButton {
                                                visible: !modelData.applied
                                                text: "Leave as is"
                                                onClicked: page.dismissed = page.dismissed.concat([modelData.folder])
                                            }
                                            FlatButton {
                                                visible: modelData.applied
                                                variant: "field"
                                                text: "Undo shift"
                                                onClicked: importer.clearShift(modelData.folder)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // ------------------------------------------------ review footer
                RowLayout {
                    visible: importer.step === "review"
                    Layout.fillWidth: true
                    spacing: 12
                    Label {
                        Layout.fillWidth: true
                        text: "Every move is logged, so this whole import can be undone. Videos stay on the laptop until both backup drives have them."
                        font.pixelSize: 13
                        color: Theme.textMuted
                        wrapMode: Text.WordWrap
                    }
                    FlatButton { variant: "field"; text: "Cancel"; implicitHeight: 36; onClicked: importer.cancel() }
                    FlatButton {
                        variant: "accent"
                        implicitHeight: 36
                        text: "Move " + page.n(page.s.toMove) + (page.s.toMove === 1 ? " file" : " files") + " (" + (page.s.size || "") + ")"
                        onClicked: importer.move()
                    }
                }

                // ------------------------------------------------ moving
                Rectangle {
                    visible: importer.step === "moving"
                    Layout.fillWidth: true
                    implicitHeight: movingCol.implicitHeight + 32
                    radius: 8
                    color: "#2a2a2a"
                    ColumnLayout {
                        id: movingCol
                        anchors.fill: parent
                        anchors.margins: 16
                        spacing: 8
                        RowLayout {
                            Label { Layout.fillWidth: true; text: importer.stage || "Moving files into the library"; font.weight: Font.DemiBold }
                            FlatButton {
                                visible: importer.stage === ""
                                variant: "field"
                                text: "Pause"
                                tip: "Stops after the current file; scan again to continue"
                                onClicked: importer.stop()
                            }
                        }
                        ProgressBar { Layout.fillWidth: true; value: importer.progress; indeterminate: importer.progress === 0 }
                        Label { Layout.fillWidth: true; text: importer.progressText; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle }
                    }
                }

                // ------------------------------------------------ problems
                ColumnLayout {
                    visible: importer.errors.length > 0 && importer.step !== "review"
                    Layout.fillWidth: true
                    spacing: 4
                    Label { text: importer.errors.length + " files were left where they are"; font.weight: Font.DemiBold; color: Theme.warn }
                    Repeater {
                        model: importer.errors.slice(0, 20)
                        delegate: Label {
                            required property string modelData
                            Layout.fillWidth: true
                            text: modelData
                            font.pixelSize: 12
                            color: Theme.textMuted
                            elide: Text.ElideMiddle
                        }
                    }
                }

                // ------------------------------------------------ past imports
                ColumnLayout {
                    visible: (importer.step === "start" || importer.step === "done") && importer.imports.length > 0
                    Layout.fillWidth: true
                    Layout.topMargin: 8
                    spacing: 0
                    Label { text: "Past imports"; font.pixelSize: 16; font.weight: Font.DemiBold; Layout.bottomMargin: 8; Accessible.role: Accessible.Heading }
                    Repeater {
                        model: importer.imports
                        delegate: Item {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: 44
                            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#303030" }
                            RowLayout {
                                anchors.fill: parent
                                spacing: 16
                                Label { text: "#" + modelData.id; font.pixelSize: 13; color: Theme.textDim; Layout.preferredWidth: 40 }
                                Label { text: modelData.when; font.pixelSize: 13; Layout.preferredWidth: 140 }
                                Label { text: page.n(modelData.files) + " files"; font.pixelSize: 13; Layout.preferredWidth: 90 }
                                Label {
                                    text: modelData.status
                                    font.pixelSize: 13
                                    color: modelData.status === "done" ? Theme.good : modelData.status === "undone" ? Theme.textDim : Theme.warn
                                    Layout.preferredWidth: 110
                                }
                                Label { Layout.fillWidth: true; text: modelData.dump; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle }
                                FlatButton {
                                    visible: modelData.canUndo
                                    text: "Undo…"
                                    tip: "Move this import's files back to the Inbox"
                                    onClicked: { undoConfirm.importId = modelData.id; undoConfirm.files = modelData.files; undoConfirm.open() }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Dialog {
        id: undoConfirm
        objectName: "undoConfirm"
        property int importId: -1
        property int files: 0
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: 460
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        background: Rectangle { color: Theme.field; radius: 8; border.color: "#3d3d3d" }
        title: "Undo import #" + importId + "?"
        standardButtons: Dialog.Cancel | Dialog.Ok
        Label {
            width: undoConfirm.availableWidth
            wrapMode: Text.WordWrap
            text: "Its " + page.n(undoConfirm.files) + " files move back to the Inbox folder they came from, and leave the library. "
                  + "Videos that are only on the backup drives cannot move back."
        }
        onAccepted: importer.undoImport(importId)
    }

    // ---------------------------------------------------------- status bar while an import runs
    Rectangle {
        id: statusBar
        objectName: "importStatusBar"
        visible: importer.busy && importer.phase >= 0
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 56
        color: Theme.chrome
        Rectangle { width: parent.width; height: 1; color: Theme.border }
        // thin progress line along the top edge while moving
        Rectangle {
            visible: importer.step === "moving"
            y: 0
            height: 2
            width: parent.width * importer.progress
            color: Theme.accent
        }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 24
            anchors.rightMargin: 24
            spacing: 6
            Repeater {
                model: importer.phases
                delegate: RowLayout {
                    id: ph
                    required property string modelData
                    required property int index
                    readonly property bool done: index < importer.phase
                    readonly property bool current: index === importer.phase
                    spacing: 6
                    Rectangle {
                        width: 16; height: 16; radius: 8
                        color: ph.done ? Theme.good : ph.current ? Theme.accent : "transparent"
                        border.width: ph.done || ph.current ? 0 : 1.5
                        border.color: Theme.off
                        Icon { anchors.centerIn: parent; visible: ph.done; path: "M5 12l5 5 9-10"; size: 10; strokeWidth: 3; color: "#102010" }
                    }
                    Label {
                        text: modelData
                        font.pixelSize: 12
                        font.weight: ph.current ? Font.DemiBold : Font.Normal
                        color: ph.current ? Theme.text : ph.done ? Theme.textMuted : Theme.off
                    }
                    Label { visible: index < importer.phases.length - 1; text: "›"; color: Theme.off; Layout.leftMargin: 4; Layout.rightMargin: 4 }
                }
            }
            Item { Layout.fillWidth: true }
            Label {
                objectName: "importCounts"
                font.pixelSize: 12
                color: Theme.textMuted
                text: {
                    var c = importer.counts
                    if (importer.step === "scanning")
                        return c.found > 0 ? page.n(c.found) + " found" : importer.stage
                    var parts = [page.n(c.found) + " found", page.n(c.imported) + " imported",
                                 page.n(c.duplicates) + " duplicates set aside"]
                    if (c.problems > 0) parts.push(page.n(c.problems) + " left in the Inbox")
                    return parts.join("  ·  ")
                }
            }
        }
    }

    // ---------------------------------------------------------- result of an import
    Dialog {
        id: resultDialog
        objectName: "importResult"
        readonly property var r: importer.result
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: 520
        title: r.paused ? "Import #" + r.importId + " paused" : "Import #" + r.importId + " finished"
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        background: Rectangle { color: Theme.field; radius: 8; border.color: "#3d3d3d" }

        ColumnLayout {
            width: resultDialog.availableWidth
            spacing: 12
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 24
                rowSpacing: 6
                Repeater {
                    model: [
                        { label: "Files found", value: resultDialog.r.found },
                        { label: "Imported into the library", value: resultDialog.r.imported,
                          note: (resultDialog.r.photos || 0) + " photos, " + (resultDialog.r.videos || 0) + " videos" },
                        { label: "Duplicates set aside", value: resultDialog.r.duplicates, note: "in Inbox\\Duplicates" },
                        { label: "Left in the Inbox", value: resultDialog.r.left, warn: resultDialog.r.left > 0 && !resultDialog.r.paused },
                        { label: "Skipped (not photos or videos)", value: resultDialog.r.skipped },
                        { label: "Undated (in Library\\Undated)", value: resultDialog.r.undated },
                        { label: "Dates with low confidence", value: resultDialog.r.lowConfidence }
                    ]
                    delegate: RowLayout {
                        required property var modelData
                        Layout.columnSpan: 2
                        Layout.fillWidth: true
                        Label { Layout.fillWidth: true; text: modelData.label; color: Theme.textMuted }
                        Label { visible: !!modelData.note; text: modelData.note || ""; font.pixelSize: 12; color: Theme.textDim }
                        Label {
                            Layout.preferredWidth: 70
                            horizontalAlignment: Text.AlignRight
                            text: page.n(modelData.value)
                            font.weight: Font.DemiBold
                            color: modelData.warn ? Theme.warn : Theme.text
                        }
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: checkLabel.implicitHeight + 20
                radius: 6
                visible: resultDialog.r.checkText !== undefined && resultDialog.r.checkText !== ""
                color: resultDialog.r.checkOk ? "#1e3320" : "#3a3410"
                border.color: resultDialog.r.checkOk ? "#2f5a33" : "#5c5214"
                Label {
                    id: checkLabel
                    objectName: "checkText"
                    anchors.fill: parent
                    anchors.margins: 10
                    wrapMode: Text.WordWrap
                    text: resultDialog.r.checkText || ""
                    color: Theme.text
                }
            }
            Label {
                visible: resultDialog.r.paused === true
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "The rest is still in the Inbox. Press Scan to continue; it joins the same import."
                color: Theme.textMuted
            }
            ColumnLayout {
                visible: (resultDialog.r.problemCount || 0) > 0
                Layout.fillWidth: true
                spacing: 2
                Label {
                    text: resultDialog.r.problemCount === 1 ? "1 problem" : resultDialog.r.problemCount + " problems"
                    font.weight: Font.DemiBold
                    color: Theme.warn
                }
                Repeater {
                    model: (resultDialog.r.problems || []).slice(0, 6)
                    delegate: Label {
                        required property string modelData
                        Layout.fillWidth: true
                        text: modelData
                        font.pixelSize: 12
                        color: Theme.textMuted
                        elide: Text.ElideMiddle
                    }
                }
                Label {
                    visible: resultDialog.r.problemCount > 6
                    text: "The full list is on the Import page."
                    font.pixelSize: 12
                    color: Theme.textDim
                }
            }
        }
        footer: DialogButtonBox {
            FlatButton {
                visible: !resultDialog.r.paused
                variant: "accent"; text: "Show in timeline"
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            FlatButton { variant: "field"; text: "Close"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: page.showTimeline()
    }
}
