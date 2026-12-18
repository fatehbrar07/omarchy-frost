import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import Quickshell.Wayland
import "DockModel.js" as DockModel

// Standalone optional floating glass dock for Frost Liquid / Omarchy.
// Launch directly with: ./dock/run  (or: quickshell -p ./dock)
ShellRoot {
  id: root

  readonly property string defaultConfigPath: decodeURIComponent(Qt.resolvedUrl("config.json").toString().replace(/^file:\/\//, ""))
  readonly property string configPath: {
    var envPath = Quickshell.env("FROST_DOCK_CONFIG")
    return envPath && envPath.length > 0 ? envPath : defaultConfigPath
  }

  // Session overrides toggled from the dock context menu.
  property string sessionProfile: ""
  property string sessionIconMode: ""

  readonly property var envOverrides: ({
    profile: root.sessionProfile || Quickshell.env("FROST_DOCK_PROFILE") || "",
    iconMode: root.sessionIconMode || Quickshell.env("FROST_DOCK_ICON_MODE") || "",
    showPreviews: Quickshell.env("FROST_DOCK_PREVIEWS"),
    reducedMotion: Quickshell.env("FROST_DOCK_REDUCED_MOTION")
  })

  property string configRawText: configReader.text()
  property int configRevision: 0

  readonly property var config: {
    var rev = root.configRevision
    var parsed = {}
    var text = root.configRawText || ""
    if (text.trim().length > 0) {
      try {
        parsed = JSON.parse(text)
      } catch (e) {
        console.warn("frost-dock: invalid JSON in " + root.configPath + ": " + e)
        parsed = {}
      }
    }
    return DockModel.mergeConfig(parsed, root.envOverrides)
  }

  readonly property var tokens: DockModel.profileTokens(root.config.profile)

  // Read synchronously on startup/reload and watch for live edits, matching
  // Omarchy shell's WatchedFile pattern.
  FileView {
    id: configReader
    path: root.configPath
    printErrors: false
    preload: false
    blockAllReads: true
  }

  FileView {
    id: configWatcher
    path: root.configPath
    watchChanges: true
    printErrors: false
    preload: false
    onFileChanged: root.reloadConfig()
  }

  function reloadConfig() {
    configWatcher.reload()
    configReader.reload()
    root.configRawText = configReader.text()
    root.configRevision++
  }

  onConfigPathChanged: Qt.callLater(root.reloadConfig)

  // Build plain JS descriptors for installed DesktopEntries so DockModel
  // stays pure JS and reactive to desktop database changes.
  readonly property var desktopEntryList: {
    var values = DesktopEntries.applications.values
    var out = []
    for (var i = 0; i < values.length; i++) {
      var e = values[i]
      if (!e) continue
      out.push({
        id: String(e.id || ""),
        name: String(e.name || ""),
        icon: String(e.icon || ""),
        categories: e.categories || []
      })
    }
    return out
  }

  readonly property var pinnedDefs: DockModel.resolvePinned(root.config.pinned, root.desktopEntryList)

  function entryForAppId(appId) {
    if (!appId) return null
    var entry = DesktopEntries.heuristicLookup(appId)
    if (entry) return entry
    var id = String(appId)
    var lower = id.toLowerCase()
    var values = DesktopEntries.applications.values
    for (var i = 0; i < values.length; i++) {
      var e = values[i]
      if (!e) continue
      if (String(e.id || "").toLowerCase() === lower) return e
      if (String(e.startupClass || "").toLowerCase() === lower) return e
    }
    return null
  }

  readonly property var items: {
    var appsRev = DesktopEntries.applications.values.length
    var windows = []
    var hlList = Hyprland.toplevels ? Hyprland.toplevels.values : []

    if (hlList && hlList.length > 0) {
      for (var i = 0; i < hlList.length; i++) {
        var hlWin = hlList[i]
        var wayland = hlWin ? hlWin.wayland : null
        if (!wayland || !wayland.appId) continue
        var workspace = hlWin.workspace
        var wsName = workspace ? String(workspace.name || "") : ""
        var wsId = workspace ? Number(workspace.id) : -1
        var minimized = DockModel.isMinimizedWorkspace(wsName)
        var entry = root.entryForAppId(wayland.appId)
        windows.push({
          source: "hyprland",
          appId: String(wayland.appId),
          title: String(wayland.title || (hlWin.lastIpcObject && hlWin.lastIpcObject.title) || (entry ? entry.name : wayland.appId)),
          activated: wayland.activated === true,
          hasParent: !!wayland.parent,
          minimized: minimized,
          workspaceId: wsId,
          workspaceName: wsName,
          hasEntry: !entry || !entry.noDisplay,
          entryId: entry ? String(entry.id || "") : "",
          entryName: entry ? String(entry.name || "") : "",
          entryIcon: entry ? String(entry.icon || "") : "",
          categories: entry && entry.categories ? entry.categories : [],
          address: String(hlWin.address || ""),
          toplevel: wayland
        })
      }
    } else if (ToplevelManager.toplevels && ToplevelManager.toplevels.values) {
      // Non-Hyprland Wayland fallback (e.g. Sway / Niri).
      var tlList = ToplevelManager.toplevels.values
      for (var j = 0; j < tlList.length; j++) {
        var tl = tlList[j]
        if (!tl || !tl.appId) continue
        var wlEntry = root.entryForAppId(tl.appId)
        windows.push({
          source: "wayland",
          appId: String(tl.appId),
          title: String(tl.title || (wlEntry ? wlEntry.name : tl.appId)),
          activated: tl.activated === true,
          hasParent: !!tl.parent,
          minimized: false,
          workspaceId: -1,
          workspaceName: "",
          hasEntry: !wlEntry || !wlEntry.noDisplay,
          entryId: wlEntry ? String(wlEntry.id || "") : "",
          entryName: wlEntry ? String(wlEntry.name || "") : "",
          entryIcon: wlEntry ? String(wlEntry.icon || "") : "",
          categories: wlEntry && wlEntry.categories ? wlEntry.categories : [],
          address: "",
          toplevel: tl
        })
      }
    }

    return DockModel.buildItems(root.pinnedDefs, windows)
  }

  // Launch pulse tracking: pulses an app's indicator until a new window appears
  // or 10 seconds elapse.
  property var launches: ({})
  readonly property int launchTimeoutMs: 10000

  function isLaunching(key) {
    return root.launches[key] !== undefined
  }

  function settleLaunches() {
    var next = {}
    var changed = false
    var now = Date.now()
    for (var key in root.launches) {
      var info = root.launches[key]
      var found = null
      for (var i = 0; i < root.items.length; i++) {
        if (root.items[i].key === key) { found = root.items[i]; break }
      }
      var count = found ? found.windows.length : 0
      if (count > info.windows || now - info.at > root.launchTimeoutMs) {
        changed = true
      } else {
        next[key] = info
      }
    }
    if (changed) root.launches = next
  }

  onItemsChanged: root.settleLaunches()

  Timer {
    interval: 1000
    repeat: true
    running: Object.keys(root.launches).length > 0
    onTriggered: root.settleLaunches()
  }

  function glassIconUrl(name) {
    return Qt.resolvedUrl("icons/" + name + ".svg")
  }

  readonly property url appsIconSource: root.glassIconUrl("apps")

  function iconSource(item) {
    if (!item) return root.glassIconUrl("generic")
    if (root.config.iconMode === "glass" && item.glassIcon) {
      return root.glassIconUrl(item.glassIcon)
    }
    var candidates = DockModel.iconCandidates(item.entryIcon, item.entryId || item.key)
    for (var i = 0; i < candidates.length; i++) {
      var themed = Quickshell.iconPath(candidates[i], true)
      if (themed && themed.length > 0) return themed
    }
    if (item.glassIcon) return root.glassIconUrl(item.glassIcon)
    var fallback = Quickshell.iconPath("application-x-executable", true)
    if (fallback && fallback.length > 0) return fallback
    return root.glassIconUrl("generic")
  }

  function findDesktopEntry(item) {
    if (!item) return null
    if (item.entryId) {
      var exact = DesktopEntries.byId(item.entryId)
      if (exact) return exact
    }
    var byKey = DesktopEntries.byId(item.key)
    if (byKey) return byKey
    return root.entryForAppId(item.key)
  }

  function launch(item) {
    if (!item) return
    var next = Object.assign({}, root.launches)
    next[item.key] = { at: Date.now(), windows: item.windows ? item.windows.length : 0 }
    root.launches = next

    var entry = root.findDesktopEntry(item)
    var entryId = entry ? String(entry.id || "") : (item.entryId || "")
    var runInTerminal = entry ? entry.runInTerminal === true : false
    var commandArgs = entry && entry.command ? entry.command : []
    var argv = DockModel.buildLaunchArgv(entryId, item.exec || "", runInTerminal, commandArgs)
    if (argv.length > 0) {
      Quickshell.execDetached(argv)
      return
    }
    if (entry && typeof entry.execute === "function") {
      entry.execute()
    }
  }

  function activate(item) {
    if (!item) return
    var monitor = Hyprland.focusedMonitor
    var wsId = monitor && monitor.activeWorkspace ? Number(monitor.activeWorkspace.id) : -1
    var index = DockModel.pickWindow(item.windows, wsId)
    if (index < 0) {
      root.launch(item)
      return
    }
    root.focusWindow(item.windows[index])
  }

  property var pendingNoAnimUnsets: []

  function scheduleNoAnimUnset(address) {
    if (pendingNoAnimUnsets.indexOf(address) < 0) {
      pendingNoAnimUnsets = pendingNoAnimUnsets.concat([address])
    }
    noAnimUnsetTimer.restart()
  }

  function flushNoAnimUnsets() {
    noAnimUnsetTimer.stop()
    var addresses = pendingNoAnimUnsets
    pendingNoAnimUnsets = []
    for (var i = 0; i < addresses.length; i++) {
      Hyprland.dispatch('hl.dsp.window.set_prop({ prop = "no_anim", value = "unset", window = "address:' + addresses[i] + '" })')
    }
  }

  Component.onDestruction: root.flushNoAnimUnsets()

  Timer {
    id: noAnimUnsetTimer
    interval: 400
    repeat: false
    onTriggered: root.flushNoAnimUnsets()
  }

  function focusWindow(win) {
    if (!win) return
    var address = DockModel.safeHexAddress(win.address)
    if (!address) {
      if (win.toplevel && typeof win.toplevel.activate === "function") {
        win.toplevel.activate()
      }
      return
    }

    var target = 'window = "address:' + address + '"'
    if (win.minimized) {
      var monitor = Hyprland.focusedMonitor
      var wsId = monitor && monitor.activeWorkspace ? Number(monitor.activeWorkspace.id) : -1
      if (wsId >= 1) {
        Hyprland.dispatch('hl.dsp.window.set_prop({ prop = "no_anim", value = "1", ' + target + ' })')
        Hyprland.dispatch('hl.dsp.window.move({ workspace = "' + wsId + '", ' + target + ' })')
        root.scheduleNoAnimUnset(address)
      }
    }
    Hyprland.dispatch('hl.dsp.focus({ ' + target + ' })')
    Hyprland.dispatch('hl.dsp.window.alter_zorder({ mode = "top", ' + target + ' })')
  }

  function closeWindow(win) {
    if (win && win.toplevel && typeof win.toplevel.close === "function") {
      win.toplevel.close()
    }
  }

  function quit(item) {
    if (!item || !item.windows) return
    var copy = item.windows.slice()
    for (var i = 0; i < copy.length; i++) {
      root.closeWindow(copy[i])
    }
  }

  function openAppsLauncher() {
    var custom = DockModel.splitCommand(root.config.appsLauncherCommand)
    if (custom.length > 0) {
      Quickshell.execDetached(custom)
      return
    }
    Quickshell.execDetached([
      "sh", "-c",
      'for cmd in omarchy-launch-menu walker fuzzel wofi; do '
        + 'if command -v "$cmd" >/dev/null 2>&1; then exec "$cmd"; fi; '
        + 'done; '
        + 'if command -v rofi >/dev/null 2>&1; then exec rofi -show drun; fi'
    ])
  }

  function setProfile(name) {
    root.sessionProfile = DockModel.normalizeProfile(name)
  }

  function setIconMode(mode) {
    root.sessionIconMode = DockModel.normalizeIconMode(mode)
  }

  Connections {
    target: Hyprland
    function onRawEvent(event) {
      var name = event ? String(event.name) : ""
      if (name === "fullscreen") {
        Hyprland.refreshWorkspaces()
        Hyprland.refreshToplevels()
      }
    }
  }

  Variants {
    model: Quickshell.screens

    delegate: Component {
      DockSurface {
        required property var modelData
        screen: modelData
        dock: root
      }
    }
  }
}
