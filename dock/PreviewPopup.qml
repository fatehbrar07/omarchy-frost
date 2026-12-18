import QtQuick
import Quickshell.Wayland
import "DockModel.js" as DockModel

// Frosted glass hover preview popover showing live ScreencopyView thumbnails
// for every window belonging to the hovered dock item.
Item {
  id: popup

  property var dock: null
  property var item: null
  property bool shown: false
  property bool reducedMotion: false

  readonly property var tokens: dock ? dock.tokens : DockModel.profileTokens("frost")
  readonly property var allWindows: item && item.windows ? item.windows : []
  readonly property int maxCards: 4
  readonly property var visibleWindows: allWindows.slice(0, maxCards)
  readonly property int overflowCount: Math.max(0, allWindows.length - visibleWindows.length)
  readonly property bool liveActive: shown && visible && opacity > 0.01 && visibleWindows.length > 0
  readonly property bool hovered: popupHover.hovered

  signal focusRequested(var win)
  signal closeRequested(var win)

  readonly property int cardWidth: 204
  readonly property int cardHeight: 148
  readonly property int thumbHeight: 108
  readonly property int cardGap: 10
  readonly property int outerPad: 12
  readonly property int headerHeight: 24

  implicitWidth: Math.max(220, visibleWindows.length * cardWidth + Math.max(0, visibleWindows.length - 1) * cardGap + outerPad * 2)
  implicitHeight: outerPad + headerHeight + 8 + cardHeight + outerPad
  width: implicitWidth
  height: implicitHeight

  visible: opacity > 0.01 && !!item && visibleWindows.length > 0
  opacity: shown && visibleWindows.length > 0 ? 1 : 0

  Behavior on opacity {
    enabled: !popup.reducedMotion
    NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
  }

  transform: Translate {
    y: popup.shown ? 0 : 8
    Behavior on y {
      enabled: !popup.reducedMotion
      NumberAnimation { duration: 170; easing.type: Easing.OutCubic }
    }
  }

  HoverHandler {
    id: popupHover
  }

  // Ambient soft shadow stack (native Qt Quick, no extra effect modules needed).
  Rectangle {
    anchors.fill: body
    anchors.topMargin: 8
    anchors.leftMargin: -4
    anchors.rightMargin: -4
    anchors.bottomMargin: -8
    radius: body.radius + 4
    color: DockModel.formatQmlColor("#0d0918", popup.tokens.shadowAlpha * 0.55)
  }

  Rectangle {
    anchors.fill: body
    anchors.topMargin: 3
    anchors.leftMargin: -1
    anchors.rightMargin: -1
    anchors.bottomMargin: -3
    radius: body.radius + 1
    color: DockModel.formatQmlColor("#0d0918", popup.tokens.shadowAlpha * 0.45)
  }

  Rectangle {
    id: body
    anchors.fill: parent
    radius: 16
    color: DockModel.formatQmlColor(popup.tokens.background, popup.tokens.popupAlpha)
    border.width: 1
    border.color: DockModel.formatQmlColor(popup.tokens.rim, popup.tokens.rimAlpha)

    gradient: Gradient {
      GradientStop { position: 0.0; color: DockModel.formatQmlColor(popup.tokens.surface, popup.tokens.popupAlpha) }
      GradientStop { position: 0.45; color: DockModel.formatQmlColor(popup.tokens.background, popup.tokens.popupAlpha) }
      GradientStop { position: 1.0; color: DockModel.formatQmlColor(popup.tokens.darkerBackground, Math.min(0.96, popup.tokens.popupAlpha + 0.06)) }
    }

    // Specular champagne top inner rim.
    Rectangle {
      anchors.top: parent.top
      anchors.topMargin: 1
      anchors.left: parent.left
      anchors.leftMargin: 18
      anchors.right: parent.right
      anchors.rightMargin: 18
      height: 1
      gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0.0; color: "transparent" }
        GradientStop { position: 0.5; color: DockModel.formatQmlColor(popup.tokens.highlight, popup.tokens.highlightAlpha) }
        GradientStop { position: 1.0; color: "transparent" }
      }
    }

    // Header row: app icon, label, window count badge.
    Row {
      id: header
      anchors.top: parent.top
      anchors.topMargin: popup.outerPad
      anchors.left: parent.left
      anchors.leftMargin: popup.outerPad
      anchors.right: parent.right
      anchors.rightMargin: popup.outerPad
      height: popup.headerHeight
      spacing: 8

      Image {
        width: 16
        height: 16
        anchors.verticalCenter: parent.verticalCenter
        source: popup.dock && popup.item ? popup.dock.iconSource(popup.item) : ""
        sourceSize: Qt.size(32, 32)
        fillMode: Image.PreserveAspectFit
        smooth: true
        mipmap: true
      }

      Text {
        anchors.verticalCenter: parent.verticalCenter
        text: popup.item ? popup.item.label : ""
        color: popup.tokens.foreground
        font.pixelSize: 12
        font.weight: Font.DemiBold
        elide: Text.ElideRight
        width: Math.max(40, header.width - 16 - countBadge.width - 16)
      }

      Rectangle {
        id: countBadge
        anchors.verticalCenter: parent.verticalCenter
        height: 18
        width: countText.implicitWidth + 12
        radius: 9
        color: DockModel.formatQmlColor(popup.tokens.foreground, 0.10)
        border.width: 1
        border.color: DockModel.formatQmlColor(popup.tokens.rim, 0.22)

        Text {
          id: countText
          anchors.centerIn: parent
          text: popup.overflowCount > 0
            ? (popup.allWindows.length + " open (+" + popup.overflowCount + ")")
            : (popup.allWindows.length === 1 ? "1 window" : popup.allWindows.length + " open")
          color: popup.tokens.accent
          font.pixelSize: 10
          font.weight: Font.Medium
        }
      }
    }

    // Live thumbnail cards.
    Row {
      anchors.top: header.bottom
      anchors.topMargin: 8
      anchors.horizontalCenter: parent.horizontalCenter
      spacing: popup.cardGap

      Repeater {
        model: popup.visibleWindows

        delegate: Rectangle {
          id: card
          required property var modelData
          readonly property bool isActive: modelData && modelData.activated === true
          readonly property bool isMinimized: modelData && modelData.minimized === true
          readonly property bool cardHovered: cardMouse.containsMouse || closeMouse.containsMouse
          readonly property string badgeText: modelData
            ? DockModel.formatWorkspaceBadge(modelData.workspaceId, modelData.workspaceName, modelData.minimized)
            : ""

          width: popup.cardWidth
          height: popup.cardHeight
          radius: 12
          color: cardHovered
            ? DockModel.formatQmlColor(popup.tokens.surface, Math.min(0.92, popup.tokens.cardAlpha + 0.16))
            : DockModel.formatQmlColor(popup.tokens.darkerBackground, popup.tokens.cardAlpha)
          border.width: 1
          border.color: cardHovered || isActive
            ? DockModel.formatQmlColor(popup.tokens.accent, cardHovered ? 0.72 : 0.42)
            : DockModel.formatQmlColor(popup.tokens.rim, 0.18)

          Behavior on border.color {
            enabled: !popup.reducedMotion
            ColorAnimation { duration: 120 }
          }

          // Clipped ScreencopyView viewport.
          Rectangle {
            id: viewport
            anchors.top: parent.top
            anchors.topMargin: 5
            anchors.left: parent.left
            anchors.leftMargin: 5
            anchors.right: parent.right
            anchors.rightMargin: 5
            height: popup.thumbHeight
            radius: 8
            clip: true
            color: DockModel.formatQmlColor("#141020", 0.90)
            border.width: 1
            border.color: DockModel.formatQmlColor(popup.tokens.foreground, 0.10)

            // Fallback glass placeholder when screencopy has no frame yet or
            // compositor lacks hyprland-toplevel-export-v1.
            Column {
              anchors.centerIn: parent
              spacing: 6
              visible: !screencopy.hasContent

              Image {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 34
                height: 34
                opacity: 0.9
                source: popup.dock && popup.item ? popup.dock.iconSource(popup.item) : ""
                sourceSize: Qt.size(68, 68)
                fillMode: Image.PreserveAspectFit
                smooth: true
                mipmap: true
              }

              Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: card.isMinimized ? "Minimized window" : "Live preview"
                color: popup.tokens.mutedForeground
                font.pixelSize: 10
              }
            }

            ScreencopyView {
              id: screencopy
              anchors.centerIn: parent
              captureSource: popup.liveActive && card.modelData ? card.modelData.toplevel : null
              live: popup.liveActive
              paintCursor: false
              constraintSize: Qt.size(viewport.width - 2, viewport.height - 2)
              opacity: hasContent ? 1.0 : 0.0

              Behavior on opacity {
                enabled: !popup.reducedMotion
                NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
              }
            }

            // Close button (top-right inside thumbnail on hover).
            Rectangle {
              id: closeButton
              anchors.top: parent.top
              anchors.topMargin: 6
              anchors.right: parent.right
              anchors.rightMargin: 6
              width: 20
              height: 20
              radius: 10
              opacity: card.cardHovered ? 1 : 0
              color: closeMouse.containsMouse
                ? DockModel.formatQmlColor(popup.tokens.rose, 0.92)
                : DockModel.formatQmlColor(popup.tokens.darkerBackground, 0.80)
              border.width: 1
              border.color: DockModel.formatQmlColor(popup.tokens.highlight, 0.30)

              Behavior on opacity {
                enabled: !popup.reducedMotion
                NumberAnimation { duration: 110 }
              }

              Text {
                anchors.centerIn: parent
                anchors.verticalCenterOffset: -0.5
                text: "×"
                color: closeMouse.containsMouse ? "#181523" : popup.tokens.foreground
                font.pixelSize: 13
                font.weight: Font.Bold
              }

              MouseArea {
                id: closeMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: popup.closeRequested(card.modelData)
              }
            }
          }

          // Footer: window title + workspace badge.
          Row {
            anchors.top: viewport.bottom
            anchors.topMargin: 6
            anchors.left: parent.left
            anchors.leftMargin: 8
            anchors.right: parent.right
            anchors.rightMargin: 8
            spacing: 6

            Text {
              anchors.verticalCenter: parent.verticalCenter
              width: Math.max(40, parent.width - wsPill.width - 6)
              text: card.modelData && card.modelData.title ? card.modelData.title : (popup.item ? popup.item.label : "")
              color: card.isActive ? popup.tokens.accent : popup.tokens.foreground
              font.pixelSize: 11
              font.weight: card.isActive ? Font.DemiBold : Font.Normal
              elide: Text.ElideRight
            }

            Rectangle {
              id: wsPill
              anchors.verticalCenter: parent.verticalCenter
              height: 16
              width: wsLabel.implicitWidth + 8
              radius: 8
              color: card.isMinimized
                ? DockModel.formatQmlColor(popup.tokens.lavender, 0.18)
                : DockModel.formatQmlColor(popup.tokens.foreground, 0.08)

              Text {
                id: wsLabel
                anchors.centerIn: parent
                text: card.badgeText
                color: card.isMinimized ? popup.tokens.lavender : popup.tokens.mutedForeground
                font.pixelSize: 9
                font.weight: Font.Medium
              }
            }
          }

          MouseArea {
            id: cardMouse
            anchors.fill: parent
            z: -1
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: popup.focusRequested(card.modelData)
          }
        }
      }
    }
  }
}
