pragma Singleton
import QtQuick

// Colours and type from the UI mockups (dark theme, accent #60cdff).
QtObject {
    readonly property color accent: "#60cdff"
    readonly property color accentInk: "#00293a"
    readonly property color bg: "#202020"
    readonly property color chrome: "#1a1a1a"
    readonly property color viewerBg: "#111111"
    readonly property color panel: "#1c1c1c"
    readonly property color card: "#262626"
    readonly property color border: "#2d2d2d"
    readonly property color borderSoft: "#2a2a2a"
    readonly property color field: "#2b2b2b"
    readonly property color fieldBorder: "#3a3a3a"
    readonly property color chip: "#3a3a3a"
    readonly property color hover: "#2d2d2d"
    readonly property color tilePlaceholder: "#2a2a2a"
    readonly property color text: "#f3f3f3"
    readonly property color textStrong: "#e6e6e6"
    readonly property color textSoft: "#d6d6d6"
    readonly property color textMuted: "#c8c8c8"
    readonly property color textDim: "#a8a8a8"
    readonly property color good: "#6ccb5f"
    readonly property color warn: "#fce100"
    readonly property color off: "#6b6b6b"

    readonly property string fontFamily: "Segoe UI Variable"
    readonly property int tileMin: 150
    readonly property int tileGap: 4
}
