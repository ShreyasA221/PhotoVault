import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

Rectangle {
    id: root
    property string section: "timeline"
    signal navigate(string name)

    color: Theme.chrome
    Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.border }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        anchors.topMargin: 16
        anchors.bottomMargin: 16
        spacing: 4

        NavItem { text: "Timeline"; iconPath: Icons.timeline; active: root.section === "timeline"; onClicked: root.navigate("timeline") }
        NavItem { text: "Albums"; iconPath: Icons.albums; active: root.section === "albums"; onClicked: root.navigate("albums") }
        NavItem { text: "People"; iconPath: Icons.people; active: root.section === "people"; onClicked: root.navigate("people") }
        NavItem { text: "Places"; iconPath: Icons.places; active: root.section === "places"; onClicked: root.navigate("places") }
        NavItem { text: "Videos"; iconPath: Icons.videos; active: root.section === "videos"; onClicked: root.navigate("videos") }

        Label {
            Layout.topMargin: 20
            Layout.leftMargin: 12
            Layout.bottomMargin: 6
            text: "Smart albums"
            font.pixelSize: 12
            font.weight: Font.DemiBold
            color: Theme.textDim
        }
        Label {
            Layout.leftMargin: 12
            text: "Saved searches appear here"
            font.pixelSize: 12
            color: Theme.off
        }

        Item { Layout.fillHeight: true; Layout.minimumHeight: 24 }

        FlatButton {
            Layout.fillWidth: true
            implicitHeight: 40
            variant: "accent"
            text: "Import from dump"
            iconPath: Icons.importIcon
            enabled: false
            tip: "The import screen comes in milestone 5. For now use: photolib import <dump> --library <root>"
        }

        // Backup status card
        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: 12
            implicitHeight: backupCol.implicitHeight + 24
            radius: 8
            color: Theme.card
            border.color: "#333333"

            ColumnLayout {
                id: backupCol
                anchors.fill: parent
                anchors.margins: 12
                spacing: 10
                Label { text: "Backup"; font.pixelSize: 12; font.weight: Font.DemiBold; color: Theme.textStrong }
                Repeater {
                    model: library.backupDrives
                    delegate: RowLayout {
                        required property var modelData
                        spacing: 8
                        Rectangle { width: 8; height: 8; radius: 4; color: modelData.lastSync ? Theme.good : Theme.off }
                        Label { Layout.fillWidth: true; text: modelData.label; font.pixelSize: 12 }
                        Label { text: modelData.lastSync ? "Synced " + modelData.lastSync.slice(0, 10) : "Never synced"; font.pixelSize: 12; color: Theme.textDim }
                    }
                }
                Label {
                    visible: library.backupDrives.length === 0
                    Layout.fillWidth: true
                    text: "No backup drives set up yet"
                    font.pixelSize: 12
                    color: Theme.textDim
                    wrapMode: Text.WordWrap
                }
            }
        }
    }
}
