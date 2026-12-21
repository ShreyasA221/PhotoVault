import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Tag search with chips (tags combine with AND). Text that isn't a tag
// searches file names and original folder paths instead.
Rectangle {
    id: bar
    function focusInput() { input.forceActiveFocus() }

    implicitHeight: 36
    radius: 6
    color: Theme.field
    border.color: Theme.fieldBorder
    clip: true

    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 2
        color: input.activeFocus ? Theme.accent : "#4a4a4a"
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 8
        spacing: 6

        Icon { path: Icons.search; size: 16; color: Theme.textMuted; strokeWidth: 1.8 }

        Repeater {
            model: library.searchTags
            delegate: Chip {
                required property string modelData
                text: modelData
                removable: true
                onRemoved: library.removeSearchTag(modelData)
            }
        }
        Chip {
            visible: library.searchText !== ""
            text: "“" + library.searchText + "”"
            removable: true
            onRemoved: library.setSearchText("")
        }

        TagInput {
            id: input
            Layout.fillWidth: true
            Layout.minimumWidth: 80
            background: Item { }
            leftPadding: 2
            exclude: library.searchTags
            placeholderText: library.searchTags.length || library.searchText
                             ? "" : "Add a tag, place or person, or type part of a file name"
            Accessible.name: "Search tags"
            onPicked: (name) => {
                if (library.isTag(name)) library.addSearchTag(name)
                else library.setSearchText(name)
            }
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Backspace && text === "") {
                    if (library.searchText !== "") library.setSearchText("")
                    else if (library.searchTags.length) library.removeSearchTag(library.searchTags[library.searchTags.length - 1])
                    event.accepted = true
                }
            }
        }

        FlatButton {
            visible: library.isSearch
            text: "Clear"
            implicitHeight: 26
            fontSize: 12
            onClicked: library.clearSearch()
        }
    }
}
