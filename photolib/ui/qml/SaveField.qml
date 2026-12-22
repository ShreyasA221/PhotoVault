import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A text field that saves when you press its button (or Enter), and then says so right beside
// it: "✓ Saved" in green, or what is wrong in yellow. Nothing is saved by just typing or leaving.
RowLayout {
    id: root
    property alias text: field.text
    property alias placeholderText: field.placeholderText
    property alias field: field
    property string buttonText: "Save"
    property string savedText: "Saved"
    property bool cancellable: false
    property bool clearAfterSave: false
    property int fieldWidth: 240
    // function(text) -> "" when saved, or a message saying what is wrong
    property var saver: null
    property string status: ""
    property bool ok: true
    signal saved(string text)
    signal cancelled()

    function submit() {
        var t = field.text
        var err = saver ? saver(t) : ""
        if (err === undefined || err === null || err === true) err = ""
        if (err === false) err = "Couldn't save that."
        ok = err === ""
        status = ok ? "✓ " + savedText : err
        if (ok) {
            if (clearAfterSave) field.text = ""
            statusTimer.restart()
            saved(t)
        }
    }
    function cancel() { status = ""; cancelled() }
    function focusField() { field.forceActiveFocus(); field.selectAll() }

    spacing: 8
    TextField {
        id: field
        objectName: "saveFieldInput"
        Layout.preferredWidth: root.fieldWidth
        font.pixelSize: 13
        onAccepted: root.submit()
        onTextEdited: root.status = ""
        Keys.onEscapePressed: (event) => { if (root.cancellable) { root.cancel(); event.accepted = true } }
    }
    FlatButton {
        objectName: "saveFieldButton"
        variant: "accent"
        implicitHeight: 32
        text: root.buttonText
        enabled: field.text.trim() !== ""
        onClicked: root.submit()
    }
    FlatButton {
        visible: root.cancellable
        variant: "field"
        implicitHeight: 32
        text: "Cancel"
        onClicked: root.cancel()
    }
    Label {
        objectName: "saveFieldStatus"
        visible: root.status !== ""
        Layout.fillWidth: true
        text: root.status
        color: root.ok ? Theme.good : Theme.warn
        font.pixelSize: 12
        wrapMode: Text.WordWrap
        Accessible.role: Accessible.AlertMessage
    }
    Timer { id: statusTimer; interval: 4000; onTriggered: if (root.ok) root.status = "" }
}
