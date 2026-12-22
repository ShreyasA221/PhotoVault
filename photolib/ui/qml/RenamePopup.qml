import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Rename something: a small box with the name, Save and Cancel. Closes once saved (the toast
// confirms it); a problem is shown in the box and nothing is changed.
Popup {
    id: popup
    property string title: "Rename"
    property string hint: ""
    property var saver: null  // function(newName) -> "" when saved, else what is wrong
    function openFor(name) {
        if (library.readOnly) { library.notify("This is a backup copy: view only. Make changes on the laptop.", false); return }
        edit.text = name; edit.status = ""; open()
    }

    modal: true
    focus: true
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: 520
    padding: 20
    onOpened: edit.focusField()
    Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.5) }
    background: Rectangle { radius: 8; color: "#2c2c2c"; border.color: "#3d3d3d" }
    contentItem: ColumnLayout {
        spacing: 10
        Label { text: popup.title; font.pixelSize: 16; font.weight: Font.DemiBold; Layout.fillWidth: true; elide: Text.ElideRight }
        Label { visible: popup.hint !== ""; text: popup.hint; color: Theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        SaveField {
            id: edit
            objectName: "renameField"
            Layout.fillWidth: true
            fieldWidth: 260
            cancellable: true
            saver: popup.saver
            onSaved: popup.close()
            onCancelled: popup.close()
        }
    }
}
