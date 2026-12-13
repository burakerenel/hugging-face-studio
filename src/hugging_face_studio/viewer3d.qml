import QtQuick
import QtQuick3D
import QtQuick3D.AssetUtils
import QtQuick3D.Helpers

Rectangle {
    id: root
    color: back
    property color back: "#0a0e14"
    property url source: ""
    property bool spin: true

    View3D {
        anchors.fill: parent
        camera: camera
        environment: SceneEnvironment {
            backgroundMode: SceneEnvironment.Color
            clearColor: root.back
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
        }
        Node {
            id: origin
            eulerRotation.x: -14
            PerspectiveCamera { id: camera; z: 270; clipNear: 1; clipFar: 5000 }
        }
        DirectionalLight { eulerRotation: Qt.vector3d(-35, -30, 0); brightness: 0.55; ambientColor: "#707070" }
        DirectionalLight { eulerRotation: Qt.vector3d(20, 140, 0); brightness: 0.25 }
        Node {
            id: holder
            property var low: loader.bounds.minimum
            property var high: loader.bounds.maximum
            property real reach: Math.max(high.x - low.x, high.y - low.y, high.z - low.z, 0.0001)
            scale: Qt.vector3d(190 / reach, 190 / reach, 190 / reach)
            RuntimeLoader {
                id: loader
                source: root.source
                position: Qt.vector3d(-(holder.low.x + holder.high.x) / 2, -(holder.low.y + holder.high.y) / 2,
                                      -(holder.low.z + holder.high.z) / 2)
            }
            SequentialAnimation on eulerRotation.y {
                running: root.spin && root.visible
                loops: Animation.Infinite
                NumberAnimation { from: -32; to: 32; duration: 5200; easing.type: Easing.InOutSine }
                NumberAnimation { from: 32; to: -32; duration: 5200; easing.type: Easing.InOutSine }
            }
        }
    }
    OrbitCameraController { anchors.fill: parent; origin: origin; camera: camera }
    TapHandler { onPressedChanged: if (pressed) root.spin = false }
}
