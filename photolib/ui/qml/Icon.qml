import QtQuick
import QtQuick.Shapes

// A 24x24 SVG path icon, scaled to `size`.
Item {
    id: root
    property string path
    property color color: "#d6d6d6"
    property real strokeWidth: 1.6
    property bool filled: false
    property real size: 18

    implicitWidth: size
    implicitHeight: size

    Shape {
        width: 24
        height: 24
        preferredRendererType: Shape.CurveRenderer
        transform: Scale { xScale: root.width / 24; yScale: root.height / 24 }
        ShapePath {
            strokeColor: root.filled ? "transparent" : root.color
            strokeWidth: root.strokeWidth * 24 / Math.max(1, root.size)
            fillColor: root.filled ? root.color : "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: root.path }
        }
    }
}
