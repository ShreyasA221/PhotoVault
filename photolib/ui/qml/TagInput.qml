import QtQuick
import QtQuick.Controls

// Text field with tag autocomplete. Enter picks the highlighted suggestion,
// or the typed text; Up/Down move through suggestions; Esc closes them.
TextField {
    id: input
    property var exclude: []
    property var suggestions: []
    signal picked(string name)

    placeholderText: "Add a tag"
    font.pixelSize: 13

    function refreshSuggestions() {
        suggestions = text.trim().length ? library.suggestTags(text, exclude) : []
        list.currentIndex = -1
        if (suggestions.length > 0 && activeFocus) popup.open()
        else popup.close()
    }
    function choose(name) {
        name = name.trim()
        text = ""
        suggestions = []
        popup.close()
        if (name.length > 0) picked(name)
    }

    onTextEdited: refreshSuggestions()
    onActiveFocusChanged: if (!activeFocus) popup.close()
    onAccepted: choose(list.currentIndex >= 0 ? suggestions[list.currentIndex] : text)

    Keys.onDownPressed: (event) => {
        if (popup.visible) { list.currentIndex = Math.min(list.currentIndex + 1, suggestions.length - 1); event.accepted = true }
        else event.accepted = false
    }
    Keys.onUpPressed: (event) => {
        if (popup.visible) { list.currentIndex = Math.max(list.currentIndex - 1, -1); event.accepted = true }
        else event.accepted = false
    }
    Keys.onEscapePressed: (event) => {
        if (popup.visible) { popup.close(); event.accepted = true }
        else event.accepted = false
    }

    Popup {
        id: popup
        y: input.height + 2
        width: Math.max(input.width, 220)
        padding: 4
        closePolicy: Popup.CloseOnPressOutsideParent
        background: Rectangle { radius: 6; color: "#2c2c2c"; border.color: "#3d3d3d" }
        contentItem: ListView {
            id: list
            implicitHeight: contentHeight
            clip: true
            model: input.suggestions
            currentIndex: -1
            delegate: ItemDelegate {
                required property string modelData
                required property int index
                width: ListView.view ? ListView.view.width : 0
                height: 32
                text: modelData
                highlighted: ListView.isCurrentItem
                font.pixelSize: 13
                onClicked: { input.choose(modelData); input.forceActiveFocus() }
            }
        }
    }
}
