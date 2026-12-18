import QtQuick
import Quickshell.Io
import qs.Ui

BarWidget {
    id: root
    moduleName: "frost.glass"
    implicitWidth: button.implicitWidth
    implicitHeight: button.implicitHeight
    property string profile: "off"
    property string problem: ""
    readonly property string script: decodeURIComponent(Qt.resolvedUrl("frost").toString().replace(/^file:\/\//, ""))

    function run(action) {
        if (worker.running) return
        worker.command = ["python3", script, action]
        worker.running = true
    }
    function refresh() { run("status") }
    Component.onCompleted: refresh()

    Process {
        id: worker
        stdout: StdioCollector { id: output }
        stderr: StdioCollector { id: errors }
        onExited: (code, status) => {
            root.problem = code === 0 ? "" : (errors.text.trim() || "Could not apply Frost")
            if (code === 0) {
                root.profile = output.text.trim()
                if (command[2] !== "status") root.broadcast("refresh")
            } else if (root.bar) {
                root.bar.showTooltip(button, root.problem)
            }
        }
    }

    WidgetButton {
        id: button
        anchors.fill: parent
        bar: root.bar
        text: root.problem ? "!" : "◈"
        dimmed: root.profile === "off" && !root.problem
        tooltipText: (root.problem || "Frost · " + root.profile) + "\nClick to cycle · Right-click to turn off"
        onTooltipHoveredChanged: if (tooltipHovered && !root.problem) root.refresh()
        onPressed: b => root.run(b === Qt.RightButton ? "off" : "cycle")
    }
}
