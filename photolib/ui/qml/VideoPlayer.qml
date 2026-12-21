import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia
import "Icons.js" as Icons

// Plays a video on the laptop; click or Space toggles play/pause.
Item {
    id: root
    property url source
    function toggle() { player.playbackState === MediaPlayer.PlayingState ? player.pause() : player.play() }
    function clock(ms) {
        var s = Math.floor(ms / 1000), m = Math.floor(s / 60)
        return m + ":" + ("0" + (s % 60)).slice(-2)
    }

    MediaPlayer {
        id: player
        source: root.source
        videoOutput: output
        audioOutput: AudioOutput { }
        Component.onCompleted: play()
    }

    VideoOutput {
        id: output
        anchors.fill: parent
        anchors.bottomMargin: 48
        fillMode: VideoOutput.PreserveAspectFit
        MouseArea { anchors.fill: parent; onClicked: root.toggle() }
    }

    Label {
        anchors.centerIn: output
        visible: player.error !== MediaPlayer.NoError
        text: "This video can't be played here: " + player.errorString
        color: Theme.textDim
    }

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 40
        spacing: 12
        FlatButton {
            iconPath: player.playbackState === MediaPlayer.PlayingState ? Icons.pause : Icons.play
            iconFilled: player.playbackState !== MediaPlayer.PlayingState
            implicitWidth: 36
            tip: player.playbackState === MediaPlayer.PlayingState ? "Pause (Space)" : "Play (Space)"
            onClicked: root.toggle()
        }
        Slider {
            Layout.fillWidth: true
            from: 0
            to: Math.max(1, player.duration)
            value: player.position
            enabled: player.seekable
            onMoved: player.position = value
            Accessible.name: "Position"
        }
        Label { text: root.clock(player.position) + " / " + root.clock(player.duration); font.pixelSize: 12; color: Theme.textDim }
    }
}
