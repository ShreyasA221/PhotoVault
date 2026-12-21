import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "Icons.js" as Icons

// Import from the dump folder (CLAUDE.md §5, mockup "Import review"): Scan -> Review -> Move.
Item {
    id: page
    signal showTimeline()
    property var dismissed: []   // clock suggestions the user chose to leave as they are
    property string dumpError: ""

    FolderDialog {
        id: dumpDialog
        title: "Choose the dump folder"
        onAccepted: page.dumpError = importer.setDumpPath(selectedFolder.toString())
    }

    readonly property var s: importer.summary
    readonly property int stepNo: importer.step === "review" ? 2 : importer.step === "moving" || importer.step === "done" ? 3 : 1

    function n(v) { return (v || 0).toLocaleString(Qt.locale(), "f", 0) }

    ScrollView {
        id: scroller
        anchors.fill: parent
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
                                : importer.step === "scanning" ? "Scanning the dump folder"
                                : importer.step === "moving" ? "Moving files"
                                : importer.step === "done" ? "Import finished" : "Import from dump"
                            font.pixelSize: 28
                            font.weight: Font.DemiBold
                            Accessible.role: Accessible.Heading
                        }
                        Label {
                            Layout.fillWidth: true
                            text: importer.step === "review" ? "Nothing has moved yet. Check the dates and tags, then move the files into your library."
                                : importer.step === "moving" ? "You can pause at any time; scanning again picks up where it stopped."
                                : importer.step === "done" ? "The photos are in the timeline now; their thumbnails are being made in the background."
                                : "Drop folders into the dump folder, then scan. Nothing moves until you approve the review."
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
                            Label { text: "Dump folder"; font.pixelSize: 12; color: Theme.textDim }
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
                            tip: "Choose another dump folder"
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
                RowLayout {
                    visible: importer.step === "scanning"
                    spacing: 12
                    BusyIndicator { running: importer.step === "scanning"; implicitWidth: 32; implicitHeight: 32 }
                    Label { text: importer.stage + "…"; color: Theme.textMuted }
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
                            { value: page.s.found, text: "files found in the dump", color: Theme.text },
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
                                                visible: !nameEdit.visible
                                                text: tagRow.name
                                                font.weight: Font.DemiBold
                                                color: tagRow.on ? Theme.text : Theme.textDim
                                                elide: Text.ElideRight
                                                MouseArea {
                                                    anchors.fill: parent
                                                    cursorShape: Qt.IBeamCursor
                                                    onClicked: { nameEdit.text = tagRow.name; nameEdit.visible = true; nameEdit.forceActiveFocus(); nameEdit.selectAll() }
                                                }
                                            }
                                            TextField {
                                                id: nameEdit
                                                anchors.fill: parent
                                                visible: false
                                                font.pixelSize: 13
                                                Accessible.name: "New name for " + tagRow.name
                                                onAccepted: { visible = false; importer.renameTag(tagRow.name, text) }
                                                Keys.onEscapePressed: visible = false
                                                onActiveFocusChanged: if (!activeFocus) visible = false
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
                                                onActivated: importer.setTagKind(tagRow.name, currentValue)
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
                                    TextField {
                                        width: 130
                                        height: 26
                                        font.pixelSize: 12
                                        placeholderText: "+ Add"
                                        Accessible.name: "Add a folder name to ignore"
                                        onAccepted: { library.addIgnore(text); text = "" }
                                    }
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
                                    tip: "Move this import's files back to the dump"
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
            text: "Its " + page.n(undoConfirm.files) + " files move back to the dump folder they came from, and leave the library. "
                  + "Videos that are only on the backup drives cannot move back."
        }
        onAccepted: importer.undoImport(importId)
    }
}
