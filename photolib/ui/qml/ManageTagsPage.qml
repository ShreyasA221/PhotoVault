import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Rename, merge, re-kind and delete tags in one place.
Item {
    id: page
    signal back()
    property var checked: []  // tag names ticked for merging

    function toggleChecked(name) {
        var i = checked.indexOf(name)
        checked = i >= 0 ? checked.filter(n => n !== name) : checked.concat([name])
    }

    Connections {
        target: library
        function onTagsChanged() { page.checked = page.checked.filter(n => library.tagNames.indexOf(n) >= 0) }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 32
        anchors.rightMargin: 32
        anchors.topMargin: 24
        anchors.bottomMargin: 16
        spacing: 16

        RowLayout {
            spacing: 12
            FlatButton { iconPath: Icons.back; implicitWidth: 36; implicitHeight: 36; tip: "Back to albums"; onClicked: page.back() }
            Label { text: "Manage tags"; font.pixelSize: 28; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
            Item { Layout.fillWidth: true }
            Label { text: library.tagNames.length + " tags · click a name to rename"; font.pixelSize: 12; color: Theme.textDim }
        }

        // Merge suggestions
        Repeater {
            model: library.mergeSuggestions
            delegate: Rectangle {
                required property var modelData
                Layout.fillWidth: true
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
                        text: "Looks like one tag: " + modelData.map(n => "<b>" + n.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</b>").join(", ")
                        color: Theme.textSoft
                        elide: Text.ElideRight
                    }
                    FlatButton {
                        variant: "field"
                        text: "Merge into " + modelData[0]
                        onClicked: library.mergeTagNames(modelData, modelData[0])
                    }
                }
            }
        }

        // Header row
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Item { implicitWidth: 28 }
            Label { Layout.preferredWidth: 260; text: "Tag"; font.pixelSize: 12; color: Theme.textDim }
            Label { Layout.preferredWidth: 140; text: "Kind"; font.pixelSize: 12; color: Theme.textDim }
            Label { Layout.fillWidth: true; text: "Items"; font.pixelSize: 12; color: Theme.textDim; horizontalAlignment: Text.AlignRight }
            Item { implicitWidth: 80 }
        }

        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: library.tagList
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }
            delegate: Item {
                id: row
                required property int tagId
                required property string name
                required property string kind
                required property int count
                width: ListView.view ? ListView.view.width : 0
                height: 44
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#303030" }

                RowLayout {
                    anchors.fill: parent
                    spacing: 12
                    CheckBox {
                        implicitWidth: 28
                        checked: page.checked.indexOf(row.name) >= 0
                        onToggled: page.toggleChecked(row.name)
                        Accessible.name: "Select " + row.name + " for merging"
                    }
                    Item {
                        Layout.preferredWidth: 260
                        implicitHeight: 32
                        AbstractButton {
                            id: nameButton
                            anchors.fill: parent
                            visible: !editor.visible
                            hoverEnabled: true
                            Accessible.name: "Rename " + row.name
                            onClicked: { editor.text = row.name; editor.visible = true; editor.selectAll(); editor.forceActiveFocus() }
                            contentItem: Label {
                                text: row.name
                                font.weight: Font.DemiBold
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                                color: nameButton.hovered ? Theme.accent : Theme.text
                            }
                            background: Item { }
                        }
                        TextField {
                            id: editor
                            anchors.fill: parent
                            visible: false
                            font.pixelSize: 13
                            onAccepted: { library.renameTag(row.tagId, text); visible = false }
                            Keys.onEscapePressed: visible = false
                            onActiveFocusChanged: if (!activeFocus) visible = false
                        }
                    }
                    Item {
                        Layout.preferredWidth: 140
                        implicitHeight: 32
                        ComboBox {
                            anchors.fill: parent
                            visible: row.kind !== "source"
                            model: library.tagKinds
                            textRole: "label"
                            valueRole: "key"
                            font.pixelSize: 12
                            currentIndex: library.tagKinds.findIndex(k => k.key === row.kind)
                            onActivated: library.setTagKind(row.tagId, currentValue)
                            Accessible.name: "Kind of " + row.name
                        }
                        Label {
                            anchors.verticalCenter: parent.verticalCenter
                            visible: row.kind === "source"
                            text: "Source (automatic)"
                            font.pixelSize: 12
                            color: Theme.textDim
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: row.count.toLocaleString(Qt.locale(), "f", 0)
                        horizontalAlignment: Text.AlignRight
                        color: Theme.textSoft
                    }
                    FlatButton {
                        implicitWidth: 80
                        text: "Delete"
                        fontSize: 12
                        onClicked: { confirm.tagId = row.tagId; confirm.tagName = row.name; confirm.count = row.count; confirm.open() }
                    }
                }
            }
        }

        // Merge bar
        Rectangle {
            visible: page.checked.length >= 2
            Layout.fillWidth: true
            implicitHeight: 52
            radius: 8
            color: "#2c2c2c"
            border.color: "#3d3d3d"
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 16
                anchors.rightMargin: 10
                spacing: 12
                Label { text: "Merge " + page.checked.length + " tags into" }
                ComboBox { id: targetBox; model: page.checked; implicitWidth: 220 }
                Item { Layout.fillWidth: true }
                FlatButton { text: "Clear"; onClicked: page.checked = [] }
                FlatButton {
                    variant: "accent"
                    text: "Merge"
                    onClicked: { library.mergeTagNames(page.checked, targetBox.currentText); page.checked = [] }
                }
            }
        }
    }

    Dialog {
        id: confirm
        property int tagId: -1
        property string tagName: ""
        property int count: 0
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 440
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.6) }
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
        background: Rectangle { color: Theme.field; radius: 8; border.color: "#3d3d3d" }
        title: "Delete the tag “" + tagName + "”?"
        standardButtons: Dialog.Cancel | Dialog.Ok
        Label {
            width: confirm.availableWidth
            wrapMode: Text.WordWrap
            text: "It comes off " + confirm.count + (confirm.count === 1 ? " item" : " items") + ". The photos themselves are not touched."
        }
        onAccepted: library.deleteTag(tagId)
    }
}
