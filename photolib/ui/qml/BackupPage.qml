import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "Icons.js" as Icons

// Backup drives: sync, verify, add, rename (CLAUDE.md §7). Settings have their own page.
Item {
    id: page

    FolderDialog {
        id: folderDialog
        title: "Choose the backup drive (or a folder on it)"
        onAccepted: page.addError = backup.addDrive(selectedFolder.toString(), "")
    }
    property string addError: ""
    RenamePopup {
        id: renameDrive
        objectName: "renameDrive"
        property int driveId: -1
        title: "Rename drive"
        hint: "The name is only a label; the drive is recognised by its ID file, not its name or letter."
        saver: function (t) {
            var err = backup.renameDrive(driveId, t)
            if (err === "") library.notify("Drive renamed to “" + t.trim() + "”")
            return err
        }
    }

    ScrollView {
        id: scroller
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroller.availableWidth
            spacing: 16

            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 32
                Layout.rightMargin: 32
                Layout.topMargin: 24
                Layout.bottomMargin: 32
                spacing: 16

                Label { text: "Backup"; font.pixelSize: 28; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                Label {
                    Layout.fillWidth: true
                    Layout.maximumWidth: 760
                    text: "Each drive keeps a full copy of the library, and every copy is checked against its SHA-1. "
                          + "Every photo and video also stays on this laptop. Nothing is ever deleted from a drive: files "
                          + "the library no longer has move to PhotosLibrary\\" + library.libraryName + "\\Removed on that drive."
                    wrapMode: Text.WordWrap
                    color: Theme.textMuted
                    lineHeight: 1.15
                }

                // ------------------------------------------------ drive cards
                Flow {
                    Layout.fillWidth: true
                    Layout.topMargin: 8
                    spacing: 16

                    Repeater {
                        model: backup.drives
                        delegate: Rectangle {
                            id: card
                            required property var modelData
                            width: 360
                            height: cardCol.implicitHeight + 40
                            radius: 8
                            color: Theme.card
                            border.color: "#333333"

                            ColumnLayout {
                                id: cardCol
                                anchors.fill: parent
                                anchors.margins: 20
                                spacing: 10

                                RowLayout {
                                    spacing: 10
                                    Icon { path: card.modelData.connected ? Icons.drive : Icons.driveOff; color: card.modelData.connected ? Theme.accent : Theme.textDim; size: 22 }
                                    Label {
                                        Layout.fillWidth: true
                                        text: card.modelData.label
                                        font.pixelSize: 18
                                        font.weight: Font.DemiBold
                                        elide: Text.ElideRight
                                    }
                                    FlatButton {
                                        objectName: "renameDriveButton"
                                        visible: !library.readOnly
                                        implicitHeight: 28
                                        text: "Rename"
                                        onClicked: { renameDrive.driveId = card.modelData.id; renameDrive.openFor(card.modelData.label) }
                                    }
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: card.modelData.connected ? "Plugged in · " + card.modelData.path : "Not plugged in"
                                    font.pixelSize: 12
                                    color: card.modelData.connected ? Theme.good : Theme.textDim
                                    elide: Text.ElideMiddle
                                }
                                GridLayout {
                                    columns: 2
                                    columnSpacing: 16
                                    rowSpacing: 6
                                    Label { text: "Last sync"; font.pixelSize: 13; color: Theme.textDim }
                                    Label {
                                        text: card.modelData.lastSync + (card.modelData.stale && card.modelData.days > 0 ? " · sync soon" : "")
                                        font.pixelSize: 13
                                        color: card.modelData.stale ? Theme.warn : Theme.text
                                    }
                                    Label { text: "Verified copies"; font.pixelSize: 13; color: Theme.textDim }
                                    Label {
                                        text: card.modelData.copies.toLocaleString(Qt.locale(), "f", 0) + " of "
                                              + card.modelData.total.toLocaleString(Qt.locale(), "f", 0) + " items"
                                        font.pixelSize: 13
                                    }
                                }
                                Rectangle {
                                    Layout.fillWidth: true
                                    height: 4
                                    radius: 2
                                    color: "#3a3a3a"
                                    Rectangle {
                                        width: card.modelData.total ? parent.width * card.modelData.copies / card.modelData.total : 0
                                        height: parent.height
                                        radius: 2
                                        color: card.modelData.copies === card.modelData.total ? Theme.good : Theme.accent
                                    }
                                }
                                RowLayout {
                                    visible: !library.readOnly  // syncing runs from the laptop's library
                                    Layout.topMargin: 6
                                    spacing: 8
                                    FlatButton {
                                        variant: "accent"
                                        text: "Sync now"
                                        enabled: card.modelData.connected && !backup.busy
                                        onClicked: backup.syncNow(card.modelData.id)
                                    }
                                    FlatButton {
                                        variant: "field"
                                        text: "Verify backup"
                                        tip: "Re-read every file on the drive and check its SHA-1"
                                        enabled: card.modelData.connected && !backup.busy
                                        onClicked: backup.verify(card.modelData.id)
                                    }
                                }
                            }
                        }
                    }

                    // Add a drive
                    AbstractButton {
                        id: addCard
                        visible: backup.canAdd && !library.readOnly
                        width: 360
                        height: Math.max(160, addCol.implicitHeight + 40)
                        hoverEnabled: true
                        Accessible.name: "Add a backup drive"
                        onClicked: { page.addError = ""; folderDialog.open() }
                        background: Rectangle {
                            radius: 8
                            color: addCard.hovered ? "#262626" : "transparent"
                            border.color: addCard.visualFocus ? Theme.accent : "#4a4a4a"
                            border.width: addCard.visualFocus ? 2 : 1
                        }
                        contentItem: ColumnLayout {
                            id: addCol
                            spacing: 6
                            Item { Layout.fillHeight: true }
                            Label { Layout.alignment: Qt.AlignHCenter; text: "+ Add a backup drive"; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.accent }
                            Label {
                                Layout.alignment: Qt.AlignHCenter
                                Layout.maximumWidth: 300
                                text: backup.drives.length === 0 ? "Pick an external drive. You can add a second one later."
                                                                 : "Pick the second external drive."
                                font.pixelSize: 12
                                color: Theme.textDim
                                wrapMode: Text.WordWrap
                                horizontalAlignment: Text.AlignHCenter
                            }
                            Item { Layout.fillHeight: true }
                        }
                    }
                }
                Label {
                    visible: page.addError !== ""
                    Layout.fillWidth: true
                    text: page.addError
                    color: Theme.warn
                    wrapMode: Text.WordWrap
                }

                // ------------------------------------------------ progress / result
                Rectangle {
                    visible: backup.busy
                    Layout.fillWidth: true
                    Layout.maximumWidth: 760
                    implicitHeight: busyCol.implicitHeight + 32
                    radius: 8
                    color: "#2a2a2a"
                    ColumnLayout {
                        id: busyCol
                        anchors.fill: parent
                        anchors.margins: 16
                        spacing: 8
                        RowLayout {
                            Label { Layout.fillWidth: true; text: backup.busyLabel; font.weight: Font.DemiBold }
                            FlatButton { variant: "field"; text: "Stop"; tip: "Stops after the current file; sync again to continue"; onClicked: backup.stop() }
                        }
                        ProgressBar { Layout.fillWidth: true; value: backup.progress; indeterminate: backup.progress === 0 }
                        Label { Layout.fillWidth: true; text: backup.progressText; font.pixelSize: 12; color: Theme.textDim; elide: Text.ElideMiddle }
                    }
                }
                Rectangle {
                    visible: !backup.busy && backup.message !== ""
                    Layout.fillWidth: true
                    Layout.maximumWidth: 760
                    implicitHeight: msg.implicitHeight + 28
                    radius: 8
                    color: "#2a2a2a"
                    Label {
                        id: msg
                        anchors.fill: parent
                        anchors.margins: 14
                        text: backup.message
                        wrapMode: Text.WordWrap
                        lineHeight: 1.4
                    }
                }
            }
        }
    }
}
