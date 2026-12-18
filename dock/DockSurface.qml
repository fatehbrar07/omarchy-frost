import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import "DockModel.js" as DockModel

// Per-screen floating glass dock layer surface with smooth magnification,
// live running indicators, hover ScreencopyView previews, and context menu.
PanelWindow {
  id: surface

  property var dock: null

  readonly property var cfg: dock ? dock.config : DockModel.DEFAULT_CONFIG
  readonly property var tokens: dock ? dock.tokens : DockModel.profileTokens("frost")
  readonly property bool reducedMotion: !!cfg.reducedMotion
  readonly property var monitor: Hyprland.monitorFor(screen)
  readonly property var workspace: monitor ? monitor.activeWorkspace : null
  readonly property int workspaceId: workspace ? Number(workspace.id) : -1

  // Hide behind true fullscreen windows (mode >= 2 in Hyprland), matching Omarchy.
  readonly property bool fullscreenCovered: {
    var hlList = Hyprland.toplevels ? Hyprland.toplevels.values : []
    if (!hlList || workspaceId < 1) return false
    for (var i = 0; i < hlList.length; i++) {
      var tl = hlList[i]
      if (!tl || !tl.workspace || Number(tl.workspace.id) !== workspaceId) continue
      var ipc = tl.lastIpcObject
      if (ipc && Number(ipc.fullscreen) >= 2) return true
    }
    return false
  }

  readonly property var items: dock ? dock.items : []
  readonly property bool hasAppsSlot: !!cfg.showAppsButton
  readonly property int appOffset: hasAppsSlot ? 1 : 0
  readonly property int slotCount: items.length + appOffset
  readonly property int pinnedCount: {
    var count = 0
    for (var i = 0; i < items.length; i++) {
      if (items[i].pinned) count++
    }
    return count
  }
  readonly property bool hasSeparator: pinnedCount > 0 && pinnedCount < items.length

  readonly property int baseIconSize: cfg.iconSize
  readonly property int baseSlotSize: baseIconSize + 12
  readonly property int slotGap: cfg.slotGap
  readonly property int shelfPadX: 14
  readonly property int shelfPadTop: 10
  readonly property int shelfPadBottom: 14
  readonly property int bottomMargin: cfg.bottomMargin
  readonly property real maxScale: cfg.magnification
  readonly property real shelfHeight: shelfPadTop + baseIconSize + shelfPadBottom
  readonly property real maxIconOverhang: Math.ceil(baseIconSize * (maxScale - 1))
  readonly property int previewRoom: cfg.showPreviews ? 228 : 56

  // Continuous pointer position along the rest-frame slot track; -1 when idle.
  property real pointerX: -1
  readonly property bool pointerActive: dockHover.hovered && pointerX >= 0

  readonly property var layout: DockModel.computeDockLayout(
    surface.slotCount,
    surface.baseSlotSize,
    surface.baseIconSize,
    surface.maxScale,
    surface.cfg.magnifyRadius,
    surface.pointerActive ? surface.pointerX : -1,
    surface.slotGap
  )

  // Hover preview & tooltip state.
  property int hoveredSlotIndex: -1
  property var previewItem: null
  property int previewSlotIndex: -1
  property bool previewOpen: false
  property string tooltipText: ""
  property int tooltipSlotIndex: -1

  // Right-click context menu state.
  property var menuItem: null
  property int menuSlotIndex: -1
  readonly property bool menuOpen: menuItem !== null

  function slotCenterInWindow(slotIndex) {
    if (slotIndex < 0 || slotIndex >= surface.layout.centers.length) {
      return surface.width / 2
    }
    return trackFrame.x + surface.layout.centers[slotIndex]
  }

  function enterSlot(slotIndex, itemData, labelText) {
    surface.hoveredSlotIndex = slotIndex
    hidePreviewTimer.stop()

    if (surface.menuOpen) {
      surface.previewOpen = false
      surface.tooltipText = ""
      return
    }

    if (itemData && itemData.windows && itemData.windows.length > 0 && surface.cfg.showPreviews) {
      surface.tooltipText = ""
      surface.previewItem = itemData
      surface.previewSlotIndex = slotIndex
      surface.previewOpen = true
    } else {
      surface.previewOpen = false
      surface.tooltipSlotIndex = slotIndex
      surface.tooltipText = labelText || (itemData ? itemData.label : "")
    }
  }

  function leaveSlot(slotIndex) {
    if (surface.hoveredSlotIndex === slotIndex) {
      surface.hoveredSlotIndex = -1
      surface.tooltipText = ""
    }
    if (surface.previewOpen) {
      hidePreviewTimer.restart()
    }
  }

  function openMenu(itemData, slotIndex) {
    surface.previewOpen = false
    surface.tooltipText = ""
    surface.menuItem = itemData
    surface.menuSlotIndex = slotIndex
  }

  function closeMenu() {
    surface.menuItem = null
    surface.menuSlotIndex = -1
  }

  Timer {
    id: hidePreviewTimer
    interval: 260
    repeat: false
    onTriggered: {
      if (!previewPopup.hovered && surface.hoveredSlotIndex < 0) {
        surface.previewOpen = false
        surface.previewItem = null
      }
    }
  }

  Connections {
    target: previewPopup
    function onHoveredChanged() {
      if (previewPopup.hovered) hidePreviewTimer.stop()
      else if (surface.previewOpen) hidePreviewTimer.restart()
    }
  }

  visible: !fullscreenCovered && slotCount > 0
  color: "transparent"
  WlrLayershell.namespace: "frost-dock"
  WlrLayershell.layer: WlrLayer.Top
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
  exclusionMode: ExclusionMode.Normal
  exclusiveZone: 0

  anchors {
    bottom: true
    left: true
    right: true
  }

  implicitHeight: surface.bottomMargin + surface.shelfHeight + surface.maxIconOverhang + surface.previewRoom

  // Only capture pointer input over the dock shelf and active popovers;
  // everything else passes straight through to desktop windows.
  mask: Region {
    item: shelfFrame

    Region { item: previewPopup.visible ? previewPopup : null }
    Region { item: contextMenu.visible ? contextMenu : null }
    Region { item: tooltipPill.visible ? tooltipPill : null }
  }

  HyprlandFocusGrab {
    active: surface.menuOpen
    windows: [surface]
    onCleared: surface.closeMenu()
  }

  // Stable rest-frame hit container used to compute continuous magnification
  // distances without cursor feedback jitter. Placed above slot MouseAreas with
  // a passive HoverHandler so clicks still reach every slot underneath.
  Item {
    id: trackFrame
    z: 10
    width: surface.layout.restWidth
    height: surface.shelfHeight + surface.maxIconOverhang
    anchors.horizontalCenter: parent.horizontalCenter
    anchors.bottom: parent.bottom
    anchors.bottomMargin: surface.bottomMargin

    HoverHandler {
      id: dockHover
      blocking: false
      onPointChanged: surface.pointerX = point.position.x
      onHoveredChanged: {
        if (!hovered) {
          surface.pointerX = -1
          surface.hoveredSlotIndex = -1
          surface.tooltipText = ""
          if (surface.previewOpen) hidePreviewTimer.restart()
        }
      }
    }
  }

  // Ambient + tight contact drop shadow stack beneath the floating glass shelf.
  Rectangle {
    x: shelfFrame.x - 8
    y: shelfFrame.y + 12
    width: shelfFrame.width + 16
    height: shelfFrame.height + 6
    radius: shelfFrame.radius + 8
    color: DockModel.formatQmlColor("#080510", surface.tokens.shadowAlpha * 0.42)
  }

  Rectangle {
    x: shelfFrame.x - 4
    y: shelfFrame.y + 7
    width: shelfFrame.width + 8
    height: shelfFrame.height + 2
    radius: shelfFrame.radius + 4
    color: DockModel.formatQmlColor("#0d0918", surface.tokens.shadowAlpha * 0.50)
  }

  Rectangle {
    x: shelfFrame.x - 1
    y: shelfFrame.y + 2
    width: shelfFrame.width + 2
    height: shelfFrame.height
    radius: shelfFrame.radius + 1
    color: DockModel.formatQmlColor("#0d0918", surface.tokens.shadowAlpha * 0.36)
  }

  // Floating Apple-style Liquid Glass capsule shelf.
  Rectangle {
    id: shelfFrame
    x: trackFrame.x + surface.layout.leftEdge - surface.shelfPadX
    y: surface.height - surface.bottomMargin - surface.shelfHeight
    width: surface.layout.totalWidth + surface.shelfPadX * 2
    height: surface.shelfHeight
    radius: 26
    clip: true
    color: DockModel.formatQmlColor(surface.tokens.background, surface.tokens.shelfAlpha * 0.88)
    border.width: 1
    border.color: DockModel.formatQmlColor("#ffffff", Math.min(0.45, surface.tokens.rimAlpha * 0.85))

    Behavior on x {
      enabled: !surface.reducedMotion
      NumberAnimation { duration: surface.pointerActive ? 85 : 185; easing.type: Easing.OutCubic }
    }
    Behavior on width {
      enabled: !surface.reducedMotion
      NumberAnimation { duration: surface.pointerActive ? 85 : 185; easing.type: Easing.OutCubic }
    }

    gradient: Gradient {
      GradientStop { position: 0.0; color: DockModel.formatQmlColor("#ffffff", 0.20) }
      GradientStop { position: 0.14; color: DockModel.formatQmlColor(surface.tokens.surface, surface.tokens.shelfAlpha * 0.84) }
      GradientStop { position: 0.56; color: DockModel.formatQmlColor(surface.tokens.background, surface.tokens.shelfAlpha * 0.72) }
      GradientStop { position: 0.90; color: DockModel.formatQmlColor(surface.tokens.darkerBackground, Math.min(0.92, surface.tokens.shelfAlpha * 0.86)) }
      GradientStop { position: 1.0; color: DockModel.formatQmlColor(surface.tokens.highlight, 0.18) }
    }

    // Top optical specular lobe (key light from above-left).
    Rectangle {
      anchors.top: parent.top
      anchors.topMargin: 1
      anchors.left: parent.left
      anchors.leftMargin: 18
      anchors.right: parent.right
      anchors.rightMargin: 18
      height: 1.5
      radius: 1
      gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0.0; color: "transparent" }
        GradientStop { position: 0.22; color: DockModel.formatQmlColor("#d3aff7", 0.42) }
        GradientStop { position: 0.48; color: DockModel.formatQmlColor("#fff7ef", Math.min(0.95, surface.tokens.highlightAlpha + 0.28)) }
        GradientStop { position: 0.78; color: DockModel.formatQmlColor("#efc4a6", 0.40) }
        GradientStop { position: 1.0; color: "transparent" }
      }
    }

    // Subtle upper dome lens sheen.
    Rectangle {
      anchors.top: parent.top
      anchors.topMargin: 2
      anchors.left: parent.left
      anchors.leftMargin: 6
      anchors.right: parent.right
      anchors.rightMargin: 6
      height: Math.round(parent.height * 0.42)
      radius: 22
      gradient: Gradient {
        GradientStop { position: 0.0; color: DockModel.formatQmlColor("#ffffff", 0.11) }
        GradientStop { position: 1.0; color: "transparent" }
      }
    }

    // Bottom chromatic bounce hairline.
    Rectangle {
      anchors.bottom: parent.bottom
      anchors.bottomMargin: 1
      anchors.left: parent.left
      anchors.leftMargin: 26
      anchors.right: parent.right
      anchors.rightMargin: 26
      height: 1
      gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0.0; color: "transparent" }
        GradientStop { position: 0.30; color: DockModel.formatQmlColor("#adbef8", 0.30) }
        GradientStop { position: 0.55; color: DockModel.formatQmlColor("#ffffff", 0.26) }
        GradientStop { position: 0.80; color: DockModel.formatQmlColor("#efc4a6", 0.28) }
        GradientStop { position: 1.0; color: "transparent" }
      }
    }
  }

  // Optional frosted hairline between pinned and unpinned running apps.
  Rectangle {
    visible: surface.hasSeparator
    width: 1
    height: Math.round(surface.baseIconSize * 0.68)
    radius: 1
    color: DockModel.formatQmlColor(surface.tokens.rim, 0.28)
    y: shelfFrame.y + surface.shelfPadTop + Math.round((surface.baseIconSize - height) / 2)
    x: {
      var leftIdx = surface.appOffset + surface.pinnedCount - 1
      var rightIdx = leftIdx + 1
      if (leftIdx < 0 || rightIdx >= surface.layout.centers.length) return -100
      return trackFrame.x + (surface.layout.centers[leftIdx] + surface.layout.centers[rightIdx]) / 2
    }
    Behavior on x {
      enabled: !surface.reducedMotion
      NumberAnimation { duration: surface.pointerActive ? 85 : 185; easing.type: Easing.OutCubic }
    }
  }

  // Apps launcher button slot (leftmost when enabled).
  Item {
    id: appsSlot
    visible: surface.hasAppsSlot
    readonly property int slotIndex: 0
    readonly property real targetScale: slotIndex < surface.layout.scales.length ? surface.layout.scales[slotIndex] : 1.0
    readonly property real targetCenter: slotIndex < surface.layout.centers.length ? surface.layout.centers[slotIndex] : surface.baseSlotSize / 2
    readonly property real displayedWidth: slotIndex < surface.layout.widths.length ? surface.layout.widths[slotIndex] : surface.baseSlotSize
    property real animatedScale: targetScale

    Behavior on animatedScale {
      enabled: !surface.reducedMotion
      NumberAnimation { duration: surface.pointerActive ? 80 : 180; easing.type: Easing.OutCubic }
    }

    x: trackFrame.x + targetCenter - displayedWidth / 2
    y: shelfFrame.y
    width: displayedWidth
    height: surface.shelfHeight

    Behavior on x {
      enabled: !surface.reducedMotion
      NumberAnimation { duration: surface.pointerActive ? 80 : 180; easing.type: Easing.OutCubic }
    }

    Image {
      width: surface.baseIconSize
      height: surface.baseIconSize
      anchors.horizontalCenter: parent.horizontalCenter
      anchors.bottom: parent.bottom
      anchors.bottomMargin: surface.shelfPadBottom
      source: surface.dock ? surface.dock.appsIconSource : ""
      sourceSize: Qt.size(Math.ceil(surface.baseIconSize * surface.maxScale * 2), Math.ceil(surface.baseIconSize * surface.maxScale * 2))
      fillMode: Image.PreserveAspectFit
      smooth: true
      mipmap: true
      transformOrigin: Item.Bottom
      scale: appsSlot.animatedScale * (appsMouse.pressed ? 0.90 : 1.0)

      Behavior on scale {
        enabled: !surface.reducedMotion
        NumberAnimation { duration: 90; easing.type: Easing.OutCubic }
      }
    }

    MouseArea {
      id: appsMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onEntered: surface.enterSlot(appsSlot.slotIndex, null, "Applications")
      onExited: surface.leaveSlot(appsSlot.slotIndex)
      onClicked: {
        surface.closeMenu()
        if (surface.dock) surface.dock.openAppsLauncher()
      }
    }
  }

  // Pinned & running app slots.
  Repeater {
    model: surface.items

    delegate: Item {
      id: appSlot
      required property int index
      required property var modelData

      readonly property int slotIndex: index + surface.appOffset
      readonly property real targetScale: slotIndex < surface.layout.scales.length ? surface.layout.scales[slotIndex] : 1.0
      readonly property real targetCenter: slotIndex < surface.layout.centers.length ? surface.layout.centers[slotIndex] : (slotIndex * surface.baseSlotSize)
      readonly property real displayedWidth: slotIndex < surface.layout.widths.length ? surface.layout.widths[slotIndex] : surface.baseSlotSize
      readonly property int winCount: modelData && modelData.windows ? modelData.windows.length : 0
      readonly property bool running: winCount > 0
      readonly property bool active: !!modelData && modelData.active === true
      readonly property bool minimizedOnly: !!modelData && modelData.minimizedOnly === true
      readonly property bool launching: !!surface.dock && !!modelData && surface.dock.isLaunching(modelData.key)
      readonly property int dotCount: Math.min(3, winCount)

      property real animatedScale: targetScale
      property real pulseOpacity: 1.0

      Behavior on animatedScale {
        enabled: !surface.reducedMotion
        NumberAnimation { duration: surface.pointerActive ? 80 : 180; easing.type: Easing.OutCubic }
      }

      SequentialAnimation {
        running: appSlot.launching && !surface.reducedMotion
        loops: Animation.Infinite
        onRunningChanged: if (!running) appSlot.pulseOpacity = 1.0
        NumberAnimation { target: appSlot; property: "pulseOpacity"; from: 1.0; to: 0.45; duration: 480; easing.type: Easing.InOutSine }
        NumberAnimation { target: appSlot; property: "pulseOpacity"; to: 1.0; duration: 480; easing.type: Easing.InOutSine }
      }

      x: trackFrame.x + targetCenter - displayedWidth / 2
      y: shelfFrame.y
      width: displayedWidth
      height: surface.shelfHeight

      Behavior on x {
        enabled: !surface.reducedMotion
        NumberAnimation { duration: surface.pointerActive ? 80 : 180; easing.type: Easing.OutCubic }
      }

      // Soft champagne hover halo beneath magnified active icon.
      Rectangle {
        width: surface.baseIconSize * 0.85
        height: 8
        radius: 4
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: surface.shelfPadBottom - 2
        color: DockModel.formatQmlColor(surface.tokens.accent, appSlot.active ? 0.24 : 0.14)
        opacity: (appSlot.active || appMouse.containsMouse) ? 1.0 : 0.0
        Behavior on opacity {
          enabled: !surface.reducedMotion
          NumberAnimation { duration: 130 }
        }
      }

      Image {
        id: appIcon
        width: surface.baseIconSize
        height: surface.baseIconSize
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: surface.shelfPadBottom
        source: surface.dock && appSlot.modelData ? surface.dock.iconSource(appSlot.modelData) : ""
        sourceSize: Qt.size(Math.ceil(surface.baseIconSize * surface.maxScale * 2), Math.ceil(surface.baseIconSize * surface.maxScale * 2))
        fillMode: Image.PreserveAspectFit
        smooth: true
        mipmap: true
        opacity: appSlot.launching ? appSlot.pulseOpacity : 1.0
        transformOrigin: Item.Bottom
        scale: appSlot.animatedScale * (appMouse.pressed ? 0.90 : 1.0)

        Behavior on scale {
          enabled: !surface.reducedMotion
          NumberAnimation { duration: 90; easing.type: Easing.OutCubic }
        }
      }

      // Live running indicators: champagne pill when active, frosted pill for
      // single window, multi-dot row for 2-3+ windows, hollow lavender ring if
      // all windows are minimized, pulsing dot while launching.
      Row {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 5
        spacing: 3
        visible: appSlot.running || appSlot.launching
        opacity: appSlot.launching && !appSlot.running ? appSlot.pulseOpacity : 1.0

        // Active single/multi halo pill or standard dot row.
        Rectangle {
          visible: appSlot.running && appSlot.winCount === 1
          width: appSlot.active ? 18 : 7
          height: 4
          radius: 2
          color: appSlot.minimizedOnly
            ? "transparent"
            : (appSlot.active ? surface.tokens.accent : DockModel.formatQmlColor(surface.tokens.foreground, 0.86))
          border.width: appSlot.minimizedOnly ? 1 : 0
          border.color: surface.tokens.lavender

          Behavior on width {
            enabled: !surface.reducedMotion
            NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
          }
        }

        Repeater {
          model: appSlot.running && appSlot.winCount > 1 ? appSlot.dotCount : 0

          delegate: Rectangle {
            required property int index
            width: appSlot.active && index === 0 ? 10 : 4.5
            height: 4.5
            radius: 2.25
            color: appSlot.minimizedOnly
              ? "transparent"
              : (appSlot.active && index === 0 ? surface.tokens.accent : DockModel.formatQmlColor(surface.tokens.foreground, 0.82))
            border.width: appSlot.minimizedOnly ? 1 : 0
            border.color: surface.tokens.lavender
          }
        }

        Rectangle {
          visible: appSlot.launching && !appSlot.running
          width: 6
          height: 4
          radius: 2
          color: surface.tokens.accent
        }
      }

      MouseArea {
        id: appMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton

        onEntered: surface.enterSlot(appSlot.slotIndex, appSlot.modelData, appSlot.modelData ? appSlot.modelData.label : "")
        onExited: surface.leaveSlot(appSlot.slotIndex)

        onClicked: function(mouse) {
          if (!surface.dock || !appSlot.modelData) return
          if (mouse.button === Qt.RightButton) {
            surface.openMenu(appSlot.modelData, appSlot.slotIndex)
            return
          }
          surface.closeMenu()
          surface.previewOpen = false
          if (mouse.button === Qt.MiddleButton) {
            surface.dock.launch(appSlot.modelData)
          } else {
            surface.dock.activate(appSlot.modelData)
          }
        }
      }
    }
  }

  // Tooltip pill for non-running pinned apps and the Apps button.
  Rectangle {
    id: tooltipPill
    visible: !surface.previewOpen && !surface.menuOpen && surface.tooltipText.length > 0
    width: tooltipLabel.implicitWidth + 20
    height: 28
    radius: 14
    x: DockModel.clampPopupX(surface.slotCenterInWindow(surface.tooltipSlotIndex), width, surface.width, 12)
    y: shelfFrame.y - surface.maxIconOverhang - height - 10
    color: DockModel.formatQmlColor(surface.tokens.background, surface.tokens.popupAlpha)
    border.width: 1
    border.color: DockModel.formatQmlColor(surface.tokens.rim, surface.tokens.rimAlpha)

    Text {
      id: tooltipLabel
      anchors.centerIn: parent
      text: surface.tooltipText
      color: surface.tokens.foreground
      font.pixelSize: 12
      font.weight: Font.Medium
    }
  }

  // Hover window preview popover with live ScreencopyView thumbnails.
  PreviewPopup {
    id: previewPopup
    dock: surface.dock
    item: surface.previewItem
    shown: surface.previewOpen && !surface.menuOpen && !!surface.cfg.showPreviews
    reducedMotion: surface.reducedMotion
    x: DockModel.clampPopupX(surface.slotCenterInWindow(surface.previewSlotIndex), width, surface.width, 12)
    y: Math.max(8, shelfFrame.y - surface.maxIconOverhang - height - 10)

    onFocusRequested: function(win) {
      surface.previewOpen = false
      if (surface.dock) surface.dock.focusWindow(win)
    }

    onCloseRequested: function(win) {
      if (surface.dock) surface.dock.closeWindow(win)
    }
  }

  // Right-click frosted glass context menu.
  Rectangle {
    id: contextMenu
    readonly property var item: surface.menuItem
    readonly property bool isRunning: !!item && item.windows && item.windows.length > 0

    visible: surface.menuOpen
    width: 196
    height: menuCol.implicitHeight + 16
    radius: 14
    x: DockModel.clampPopupX(surface.slotCenterInWindow(surface.menuSlotIndex), width, surface.width, 12)
    y: Math.max(8, shelfFrame.y - surface.maxIconOverhang - height - 10)
    color: DockModel.formatQmlColor(surface.tokens.background, surface.tokens.popupAlpha)
    border.width: 1
    border.color: DockModel.formatQmlColor(surface.tokens.rim, surface.tokens.rimAlpha)

    Column {
      id: menuCol
      anchors.fill: parent
      anchors.margins: 8
      spacing: 2

      Text {
        width: parent.width
        leftPadding: 10
        rightPadding: 10
        topPadding: 4
        bottomPadding: 6
        text: contextMenu.item ? contextMenu.item.label : ""
        color: surface.tokens.accent
        font.pixelSize: 12
        font.weight: Font.DemiBold
        elide: Text.ElideRight
      }

      MenuRow {
        label: contextMenu.isRunning ? "Focus window" : "Open"
        visible: !!contextMenu.item
        onTriggered: {
          var target = contextMenu.item
          surface.closeMenu()
          if (surface.dock && target) surface.dock.activate(target)
        }
      }

      MenuRow {
        label: "New window"
        visible: contextMenu.isRunning
        onTriggered: {
          var target = contextMenu.item
          surface.closeMenu()
          if (surface.dock && target) surface.dock.launch(target)
        }
      }

      MenuRow {
        label: "Close all windows"
        danger: true
        visible: contextMenu.isRunning
        onTriggered: {
          var target = contextMenu.item
          surface.closeMenu()
          if (surface.dock && target) surface.dock.quit(target)
        }
      }

      Rectangle {
        width: parent.width - 12
        height: 1
        anchors.horizontalCenter: parent.horizontalCenter
        color: DockModel.formatQmlColor(surface.tokens.rim, 0.16)
      }

      Item {
        width: parent.width
        height: 30

        Row {
          anchors.centerIn: parent
          width: parent.width - 12
          spacing: 4

          Repeater {
            model: ["mist", "frost", "ink"]

            delegate: Rectangle {
              required property string modelData
              readonly property bool selected: surface.cfg.profile === modelData
              width: Math.floor((parent.width - 8) / 3)
              height: 24
              radius: 12
              color: selected
                ? surface.tokens.accent
                : (profileMouse.containsMouse ? DockModel.formatQmlColor(surface.tokens.foreground, 0.10) : "transparent")
              border.width: selected ? 0 : 1
              border.color: DockModel.formatQmlColor(surface.tokens.rim, 0.20)

              Text {
                anchors.centerIn: parent
                text: modelData.charAt(0).toUpperCase() + modelData.slice(1)
                color: selected ? "#181523" : surface.tokens.foreground
                font.pixelSize: 10
                font.weight: selected ? Font.DemiBold : Font.Normal
              }

              MouseArea {
                id: profileMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: if (surface.dock) surface.dock.setProfile(modelData)
              }
            }
          }
        }
      }

      MenuRow {
        label: surface.cfg.iconMode === "glass" ? "Use system icons" : "Use glass icons"
        onTriggered: {
          if (surface.dock) {
            surface.dock.setIconMode(surface.cfg.iconMode === "glass" ? "system" : "glass")
          }
          surface.closeMenu()
        }
      }
    }
  }

  component MenuRow: Rectangle {
    id: row
    property string label: ""
    property bool danger: false
    signal triggered()

    width: parent.width
    height: 28
    radius: 8
    color: rowMouse.containsMouse
      ? DockModel.formatQmlColor(row.danger ? surface.tokens.rose : surface.tokens.foreground, row.danger ? 0.18 : 0.10)
      : "transparent"

    Text {
      anchors.verticalCenter: parent.verticalCenter
      anchors.left: parent.left
      anchors.leftMargin: 10
      text: row.label
      color: row.danger && rowMouse.containsMouse ? surface.tokens.rose : surface.tokens.foreground
      font.pixelSize: 12
    }

    MouseArea {
      id: rowMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: row.triggered()
    }
  }
}
