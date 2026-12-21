import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Albums, People and Places arrive in milestone 3.
Item {
    id: root
    property string heading: ""

    ColumnLayout {
        anchors.centerIn: parent
        spacing: 8
        Label {
            Layout.alignment: Qt.AlignHCenter
            text: root.heading
            font.pixelSize: 20
            font.weight: Font.DemiBold
        }
        Label {
            Layout.alignment: Qt.AlignHCenter
            text: "Coming with tags and albums (milestone 3)."
            color: Theme.textDim
        }
    }
}
