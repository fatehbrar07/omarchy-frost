// Pure JavaScript state, matching, magnification, and color logic for the
// standalone Frost Liquid dock. Kept free of Qt globals so Node tests can
// import and verify it directly.

var PROFILES = {
  mist: {
    name: "mist",
    background: "#201c2b",
    darkerBackground: "#161320",
    surface: "#2a2438",
    foreground: "#eee8fc",
    mutedForeground: "#b8adc9",
    accent: "#efc4a6",
    lavender: "#d3aff7",
    blue: "#adbef8",
    mint: "#acdabd",
    rose: "#fa939c",
    highlight: "#fff4e8",
    rim: "#ffe4d5",
    shelfAlpha: 0.62,
    popupAlpha: 0.78,
    cardAlpha: 0.56,
    rimAlpha: 0.34,
    highlightAlpha: 0.30,
    shadowAlpha: 0.32
  },
  frost: {
    name: "frost",
    background: "#201c2b",
    darkerBackground: "#161320",
    surface: "#2c253b",
    foreground: "#eee8fc",
    mutedForeground: "#b6abc7",
    accent: "#efc4a6",
    lavender: "#d3aff7",
    blue: "#adbef8",
    mint: "#acdabd",
    rose: "#fa939c",
    highlight: "#fff4e8",
    rim: "#ffe4d5",
    shelfAlpha: 0.74,
    popupAlpha: 0.86,
    cardAlpha: 0.62,
    rimAlpha: 0.42,
    highlightAlpha: 0.38,
    shadowAlpha: 0.38
  },
  ink: {
    name: "ink",
    background: "#201c2b",
    darkerBackground: "#12101a",
    surface: "#282235",
    foreground: "#f4f0ff",
    mutedForeground: "#bfb4cf",
    accent: "#efc4a6",
    lavender: "#d3aff7",
    blue: "#adbef8",
    mint: "#acdabd",
    rose: "#fa939c",
    highlight: "#fff4e8",
    rim: "#ffe4d5",
    shelfAlpha: 0.90,
    popupAlpha: 0.94,
    cardAlpha: 0.72,
    rimAlpha: 0.36,
    highlightAlpha: 0.28,
    shadowAlpha: 0.46
  }
}

var DEFAULT_CONFIG = {
  profile: "frost",
  iconMode: "glass",
  iconSize: 48,
  magnification: 1.52,
  magnifyRadius: 2.35,
  slotGap: 6,
  bottomMargin: 12,
  showPreviews: true,
  showAppsButton: true,
  appsLauncherCommand: "",
  reducedMotion: false,
  pinned: [
    {
      id: "terminal",
      name: "Terminal",
      icon: "terminal",
      aliases: ["omarchy-terminal", "ghostty", "com.mitchellh.ghostty", "kitty", "alacritty", "foot", "org.wezfurlong.wezterm", "wezterm", "org.gnome.Terminal", "konsole", "xterm"],
      exec: ""
    },
    {
      id: "browser",
      name: "Browser",
      icon: "browser",
      aliases: ["omarchy-browser", "firefox", "org.mozilla.firefox", "chromium", "google-chrome", "brave-browser", "zen", "app.zen_browser.zen", "vivaldi", "microsoft-edge"],
      exec: ""
    },
    {
      id: "files",
      name: "Files",
      icon: "files",
      aliases: ["org.gnome.Nautilus", "nautilus", "dolphin", "org.kde.dolphin", "thunar", "nemo", "pcmanfm", "yazi", "org.omarchy.yazi"],
      exec: ""
    },
    {
      id: "editor",
      name: "Editor",
      icon: "editor",
      aliases: ["code", "code-oss", "vscodium", "codium", "dev.zed.Zed", "zed", "nvim", "neovim", "org.omarchy.nvim", "cursor", "sublime_text"],
      exec: ""
    },
    {
      id: "notes",
      name: "Notes",
      icon: "notes",
      aliases: ["obsidian", "md.obsidian.Obsidian", "logseq", "notion", "org.gnome.TextEditor"],
      exec: ""
    },
    {
      id: "music",
      name: "Music",
      icon: "music",
      aliases: ["spotify", "com.spotify.Client", "ncspot", "org.omarchy.ncspot", "rhythmbox", "feishin", "cider"],
      exec: ""
    },
    {
      id: "chat",
      name: "Chat",
      icon: "chat",
      aliases: ["signal", "signal-desktop", "discord", "vesktop", "slack", "telegram", "org.telegram.desktop", "element", "im.riot.Riot"],
      exec: ""
    },
    {
      id: "settings",
      name: "Settings",
      icon: "settings",
      aliases: ["gnome-control-center", "org.gnome.Settings", "systemsettings", "pavucontrol", "org.pulseaudio.pavucontrol", "btop", "org.omarchy.btop"],
      exec: ""
    }
  ]
}

var MINIMIZED_WORKSPACE = "special:minimized"

var GLASS_ICON_NAMES = [
  "apps",
  "browser",
  "chat",
  "editor",
  "files",
  "generic",
  "mail",
  "media",
  "music",
  "notes",
  "settings",
  "terminal"
]

var GLASS_ICON_RULES = [
  {
    icon: "terminal",
    tokens: ["omarchy-terminal", "ghostty", "kitty", "alacritty", "foot", "wezterm", "konsole", "gnome-terminal", "org.gnome.terminal", "xterm", "warp", "rio", "utilities-terminal", "terminal"],
    categories: ["TerminalEmulator", "System"]
  },
  {
    icon: "browser",
    tokens: ["omarchy-browser", "firefox", "chromium", "google-chrome", "chrome", "brave", "zen-browser", "zen_browser", "vivaldi", "edge", "epiphany", "librewolf", "floorp", "web-browser", "browser"],
    categories: ["WebBrowser"]
  },
  {
    icon: "files",
    tokens: ["nautilus", "dolphin", "thunar", "nemo", "pcmanfm", "caja", "yazi", "ranger", "lf", "system-file-manager", "file-manager", "files"],
    categories: ["FileManager"]
  },
  {
    icon: "editor",
    tokens: ["vscode", "code-oss", "vscodium", "codium", "code", "zed", "neovim", "nvim", "vim", "emacs", "helix", "cursor", "sublime", "jetbrains", "intellij", "pycharm", "webstorm", "text-editor", "editor"],
    categories: ["IDE", "Development"]
  },
  {
    icon: "notes",
    tokens: ["obsidian", "logseq", "notion", "joplin", "anytype", "notes", "gnome-texteditor", "typora", "zotero"],
    categories: ["Office", "TextEditor"]
  },
  {
    icon: "mail",
    tokens: ["thunderbird", "geary", "mailspring", "evolution", "betterbird", "hey", "mail", "email"],
    categories: ["Email"]
  },
  {
    icon: "chat",
    tokens: ["signal", "discord", "vesktop", "slack", "telegram", "element", "whatsapp", "teams", "zoom", "zulip", "mattermost", "chat"],
    categories: ["InstantMessaging", "Chat"]
  },
  {
    icon: "music",
    tokens: ["spotify", "ncspot", "rhythmbox", "strawberry", "cmus", "mopidy", "feishin", "cider", "tidal", "apple-music", "audio-x-generic", "music"],
    categories: ["Music"]
  },
  {
    icon: "media",
    tokens: ["mpv", "vlc", "celluloid", "totem", "haruna", "obs", "kdenlive", "blender", "video", "media"],
    categories: ["Video", "AudioVideo"]
  },
  {
    icon: "settings",
    tokens: ["settings", "control-center", "pavucontrol", "nm-connection-editor", "btop", "htop", "system-monitor", "tweaks", "preferences", "configure"],
    categories: ["Settings", "Preferences", "DesktopSettings", "HardwareSettings"]
  }
]

function clamp(value, min, max) {
  var n = Number(value)
  if (!isFinite(n)) return min
  return Math.max(min, Math.min(max, n))
}

function normalizeId(value) {
  var id = String(value || "").trim()
  if (id.slice(-8) === ".desktop") id = id.slice(0, -8)
  return id
}

function normalizeProfile(value) {
  var key = String(value || "").trim().toLowerCase()
  return PROFILES[key] ? key : "frost"
}

function profileTokens(name) {
  return PROFILES[normalizeProfile(name)]
}

function normalizeIconMode(value) {
  var key = String(value || "").trim().toLowerCase()
  return key === "system" ? "system" : "glass"
}

function parseBool(value, fallback) {
  if (typeof value === "boolean") return value
  if (typeof value === "string") {
    var v = value.trim().toLowerCase()
    if (v === "1" || v === "true" || v === "yes" || v === "on") return true
    if (v === "0" || v === "false" || v === "no" || v === "off") return false
  }
  return fallback
}

function mergeConfig(raw, envOverrides) {
  var src = raw && typeof raw === "object" ? raw : {}
  var env = envOverrides && typeof envOverrides === "object" ? envOverrides : {}

  var pinned = Array.isArray(src.pinned) ? src.pinned : DEFAULT_CONFIG.pinned
  var config = {
    profile: normalizeProfile(env.profile || src.profile || DEFAULT_CONFIG.profile),
    iconMode: normalizeIconMode(env.iconMode || src.iconMode || DEFAULT_CONFIG.iconMode),
    iconSize: Math.round(clamp(src.iconSize !== undefined ? src.iconSize : DEFAULT_CONFIG.iconSize, 32, 72)),
    magnification: clamp(src.magnification !== undefined ? src.magnification : DEFAULT_CONFIG.magnification, 1.0, 1.9),
    magnifyRadius: clamp(src.magnifyRadius !== undefined ? src.magnifyRadius : DEFAULT_CONFIG.magnifyRadius, 1.2, 4.0),
    slotGap: Math.round(clamp(src.slotGap !== undefined ? src.slotGap : DEFAULT_CONFIG.slotGap, 2, 16)),
    bottomMargin: Math.round(clamp(src.bottomMargin !== undefined ? src.bottomMargin : DEFAULT_CONFIG.bottomMargin, 4, 48)),
    showPreviews: parseBool(env.showPreviews, parseBool(src.showPreviews, DEFAULT_CONFIG.showPreviews)),
    showAppsButton: parseBool(src.showAppsButton, DEFAULT_CONFIG.showAppsButton),
    appsLauncherCommand: String(src.appsLauncherCommand || "").trim(),
    reducedMotion: parseBool(env.reducedMotion, parseBool(src.reducedMotion, DEFAULT_CONFIG.reducedMotion)),
    pinned: pinned.slice()
  }
  return config
}

function formatQmlColor(hex, alpha) {
  var clean = String(hex || "#201c2b").trim().replace(/^#/, "")
  if (clean.length === 3) {
    clean = clean[0] + clean[0] + clean[1] + clean[1] + clean[2] + clean[2]
  }
  if (clean.length === 8) clean = clean.slice(2)
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) clean = "201c2b"
  var a = Math.round(clamp(alpha === undefined ? 1 : alpha, 0, 1) * 255)
  var aa = (a < 16 ? "0" : "") + a.toString(16)
  return "#" + aa + clean.toLowerCase()
}

function isMinimizedWorkspace(name) {
  return String(name || "") === MINIMIZED_WORKSPACE
}

function isDockWindow(win) {
  if (!win || !win.appId) return false
  if (win.minimized === true) return true
  if (win.hasParent === true) return false
  if (win.source === "wayland") return true
  return win.workspaceId >= 1 && win.hasEntry !== false
}

function glassIconName(key, entryIcon, categories) {
  var lowerKey = normalizeId(key).toLowerCase()
  var lowerIcon = String(entryIcon || "").trim().toLowerCase()

  if (lowerIcon && GLASS_ICON_NAMES.indexOf(lowerIcon) >= 0 && lowerIcon !== "generic") {
    return lowerIcon
  }

  for (var i = 0; i < GLASS_ICON_RULES.length; i++) {
    var rule = GLASS_ICON_RULES[i]
    for (var j = 0; j < rule.tokens.length; j++) {
      var token = rule.tokens[j]
      if (lowerKey === token || lowerIcon === token) return rule.icon
    }
  }

  // Substring pass after exact pass so e.g. "com.mitchellh.ghostty" or "org.omarchy.nvim" match cleanly.
  for (var r = 0; r < GLASS_ICON_RULES.length; r++) {
    var subRule = GLASS_ICON_RULES[r]
    for (var t = 0; t < subRule.tokens.length; t++) {
      var sub = subRule.tokens[t]
      if (sub.length >= 4 && (lowerKey.indexOf(sub) >= 0 || lowerIcon.indexOf(sub) >= 0)) {
        return subRule.icon
      }
    }
  }

  var cats = Array.isArray(categories) ? categories : []
  for (var c = 0; c < GLASS_ICON_RULES.length; c++) {
    var catRule = GLASS_ICON_RULES[c]
    for (var k = 0; k < catRule.categories.length; k++) {
      if (cats.indexOf(catRule.categories[k]) >= 0) return catRule.icon
    }
  }

  return ""
}

function iconCandidates(entryIcon, key) {
  var icon = String(entryIcon || "").trim()
  var id = normalizeId(key)
  var names = []
  if (icon) names.push(icon)
  if (id && names.indexOf(id) < 0) names.push(id)
  if (id.indexOf("org.omarchy.") === 0) {
    var suffix = id.slice("org.omarchy.".length)
    if (suffix && suffix !== "omarchy" && names.indexOf(suffix) < 0) names.push(suffix)
    if (names.indexOf("omarchy") < 0) names.push("omarchy")
  } else if (id.toLowerCase() === "omarchy" && names.indexOf("omarchy") < 0) {
    names.push("omarchy")
  }
  return names
}

function findEntryById(entries, id) {
  var target = normalizeId(id).toLowerCase()
  if (!target) return null
  var list = Array.isArray(entries) ? entries : []
  for (var i = 0; i < list.length; i++) {
    var e = list[i]
    if (e && normalizeId(e.id).toLowerCase() === target) return e
  }
  return null
}

function resolvePinned(configPinned, desktopEntries) {
  var list = Array.isArray(configPinned) ? configPinned : []
  var entries = Array.isArray(desktopEntries) ? desktopEntries : []
  var out = []
  var seen = {}

  for (var i = 0; i < list.length; i++) {
    var raw = list[i]
    var def = null
    if (typeof raw === "string") {
      var id = normalizeId(raw)
      if (!id) continue
      var exact = findEntryById(entries, id)
      if (entries.length > 0 && !exact) continue
      def = {
        key: exact ? normalizeId(exact.id) : id,
        label: exact && exact.name ? String(exact.name) : prettyLabel(id),
        entryId: exact ? normalizeId(exact.id) : id,
        entryIcon: exact && exact.icon ? String(exact.icon) : "",
        categories: exact && Array.isArray(exact.categories) ? exact.categories : [],
        glassIcon: "",
        exec: "",
        aliases: [id]
      }
    } else if (raw && typeof raw === "object") {
      var objId = normalizeId(raw.id)
      if (!objId) continue
      var aliases = Array.isArray(raw.aliases) ? raw.aliases.map(normalizeId).filter(Boolean) : []
      if (aliases.indexOf(objId) < 0) aliases.unshift(objId)
      var matched = null
      for (var a = 0; a < aliases.length; a++) {
        matched = findEntryById(entries, aliases[a])
        if (matched) break
      }
      var hasExplicitExec = !!String(raw.exec || "").trim()
      // Show explicit alias groups even before a desktop entry is matched when
      // they have a custom exec, or when desktopEntries haven't populated yet.
      if (entries.length > 0 && !matched && !hasExplicitExec && raw.alwaysShow !== true) {
        continue
      }
      def = {
        key: objId,
        label: String(raw.name || (matched && matched.name) || prettyLabel(objId)),
        entryId: matched ? normalizeId(matched.id) : (hasExplicitExec ? "" : objId),
        entryIcon: matched && matched.icon ? String(matched.icon) : "",
        categories: matched && Array.isArray(matched.categories) ? matched.categories : [],
        glassIcon: GLASS_ICON_NAMES.indexOf(String(raw.icon || "").trim()) >= 0 ? String(raw.icon).trim() : "",
        exec: String(raw.exec || "").trim(),
        aliases: aliases
      }
    }
    if (!def || seen[def.key]) continue
    seen[def.key] = true
    out.push(def)
  }
  return out
}

function prettyLabel(id) {
  var base = normalizeId(id)
  var parts = base.split(/[._-]/)
  var tail = parts[parts.length - 1] || base
  return tail.charAt(0).toUpperCase() + tail.slice(1)
}

function matchPinnedKey(appId, entryId, pinnedDefs) {
  var appLower = normalizeId(appId).toLowerCase()
  var entryLower = normalizeId(entryId).toLowerCase()
  var defs = Array.isArray(pinnedDefs) ? pinnedDefs : []
  for (var i = 0; i < defs.length; i++) {
    var def = defs[i]
    if (entryLower && def.entryId && def.entryId.toLowerCase() === entryLower) return def.key
    if (appLower && def.key.toLowerCase() === appLower) return def.key
    var aliases = def.aliases || []
    for (var j = 0; j < aliases.length; j++) {
      var al = String(aliases[j] || "").toLowerCase()
      if ((entryLower && al === entryLower) || (appLower && al === appLower)) return def.key
    }
  }
  return ""
}

function buildItems(pinnedDefs, windows) {
  var items = []
  var byKey = {}

  function ensure(key, base) {
    if (!byKey[key]) {
      byKey[key] = {
        key: key,
        label: base.label || prettyLabel(key),
        entryId: base.entryId || "",
        entryIcon: base.entryIcon || "",
        categories: base.categories || [],
        glassIcon: base.glassIcon || glassIconName(base.entryId || key, base.entryIcon, base.categories),
        exec: base.exec || "",
        pinned: !!base.pinned,
        windows: [],
        active: false,
        minimizedOnly: false
      }
      items.push(byKey[key])
    }
    return byKey[key]
  }

  var pins = Array.isArray(pinnedDefs) ? pinnedDefs : []
  for (var i = 0; i < pins.length; i++) {
    var p = pins[i]
    ensure(p.key, {
      label: p.label,
      entryId: p.entryId,
      entryIcon: p.entryIcon,
      categories: p.categories,
      glassIcon: p.glassIcon,
      exec: p.exec,
      pinned: true
    })
  }

  var wins = Array.isArray(windows) ? windows : []
  for (var j = 0; j < wins.length; j++) {
    var win = wins[j]
    if (!isDockWindow(win)) continue
    var matchedKey = matchPinnedKey(win.appId, win.entryId, pins)
    var slotKey = matchedKey || normalizeId(win.entryId || win.appId)
    if (!slotKey) continue
    var item = ensure(slotKey, {
      label: win.entryName || prettyLabel(slotKey),
      entryId: win.entryId || "",
      entryIcon: win.entryIcon || "",
      categories: win.categories || [],
      glassIcon: "",
      exec: "",
      pinned: false
    })
    if (!item.entryId && win.entryId) item.entryId = win.entryId
    if (!item.entryIcon && win.entryIcon) item.entryIcon = win.entryIcon
    if (!item.glassIcon) item.glassIcon = glassIconName(item.entryId || win.appId, item.entryIcon, win.categories)
    item.windows.push(win)
    if (win.activated) item.active = true
  }

  for (var k = 0; k < items.length; k++) {
    var it = items[k]
    if (it.windows.length > 0) {
      it.minimizedOnly = it.windows.every(function(w) { return w.minimized === true })
    }
  }
  return items
}

function pickWindow(windows, workspaceId) {
  var list = Array.isArray(windows) ? windows : []
  if (list.length === 0) return -1

  function rank(win) {
    if (win.minimized) return 1
    if (workspaceId > 0 && win.workspaceId === workspaceId) return 0
    return 2
  }

  var order = list.map(function(_, idx) { return idx })
  order.sort(function(a, b) { return rank(list[a]) - rank(list[b]) || a - b })

  for (var i = 0; i < order.length; i++) {
    if (list[order[i]].activated) return order[(i + 1) % order.length]
  }
  return order[0]
}

function safeHexAddress(address) {
  var trimmed = String(address || "").trim()
  if (!trimmed) return ""
  if (trimmed.indexOf("0x") !== 0 && trimmed.indexOf("0X") !== 0) {
    trimmed = "0x" + trimmed
  }
  return /^0x[0-9a-fA-F]+$/.test(trimmed) ? trimmed.toLowerCase() : ""
}

function magnificationFalloff(distanceSlots, radiusSlots) {
  var r = Math.max(0.5, Number(radiusSlots) || 2.35)
  var d = Math.abs(Number(distanceSlots) || 0)
  if (d >= r) return 0
  return Math.pow(0.5 + 0.5 * Math.cos(Math.PI * d / r), 1.35)
}

function computeDockLayout(count, baseSlotSize, baseIconSize, maxScale, radiusSlots, pointerX, gap) {
  var n = Math.max(0, Math.floor(count || 0))
  var slot = Math.max(24, Number(baseSlotSize) || 56)
  var icon = Math.max(24, Number(baseIconSize) || 48)
  var spacing = Math.max(0, Number(gap) || 0)
  var pitch = slot + spacing
  var restTotal = n > 0 ? n * slot + (n - 1) * spacing : 0
  var active = typeof pointerX === "number" && isFinite(pointerX) && pointerX >= 0 && maxScale > 1.0

  var scales = []
  var widths = []
  var restCenters = []
  var centers = []

  var sumWidth = 0
  for (var i = 0; i < n; i++) {
    var restCenter = i * pitch + slot / 2
    restCenters.push(restCenter)
    var s = 1.0
    if (active) {
      var dist = (restCenter - pointerX) / pitch
      s = 1.0 + (maxScale - 1.0) * magnificationFalloff(dist, radiusSlots)
    }
    var extra = (s - 1.0) * icon * 0.68
    var w = slot + extra
    scales.push(s)
    widths.push(w)
    sumWidth += w
  }
  var totalWidth = n > 0 ? sumWidth + (n - 1) * spacing : 0

  // Distribute growth symmetrically outward from the pointer position along the dock
  // so icons stay anchored under the cursor while neighbors glide aside.
  var cursor = 0
  var leftEdge = (restTotal - totalWidth) / 2
  if (active && n > 0) {
    var anchorRatio = clamp(pointerX / Math.max(1, restTotal), 0, 1)
    leftEdge = -(totalWidth - restTotal) * anchorRatio
  }

  for (var j = 0; j < n; j++) {
    centers.push(leftEdge + cursor + widths[j] / 2)
    cursor += widths[j] + spacing
  }

  return {
    restWidth: restTotal,
    totalWidth: totalWidth,
    leftEdge: leftEdge,
    scales: scales,
    widths: widths,
    restCenters: restCenters,
    centers: centers
  }
}

function clampPopupX(centerX, popupWidth, containerWidth, margin) {
  var pad = Math.max(0, Number(margin) || 12)
  var pw = Math.max(0, Number(popupWidth) || 0)
  var cw = Math.max(pw + pad * 2, Number(containerWidth) || 0)
  return Math.max(pad, Math.min(cw - pw - pad, centerX - pw / 2))
}

function splitCommand(commandLine) {
  var input = String(commandLine || "").trim()
  if (!input) return []
  var args = []
  var current = ""
  var quote = ""
  var escaped = false
  for (var i = 0; i < input.length; i++) {
    var ch = input[i]
    if (escaped) {
      current += ch
      escaped = false
      continue
    }
    if (ch === "\\" && quote !== "'") {
      escaped = true
      continue
    }
    if (quote) {
      if (ch === quote) quote = ""
      else current += ch
      continue
    }
    if (ch === "'" || ch === '"') {
      quote = ch
      continue
    }
    if (/\s/.test(ch)) {
      if (current) {
        args.push(current)
        current = ""
      }
      continue
    }
    current += ch
  }
  if (current) args.push(current)
  return args
}

function buildLaunchArgv(entryId, execCommand, runInTerminal, commandArgs) {
  var id = normalizeId(entryId)
  var custom = splitCommand(execCommand)
  if (custom.length > 0) return custom

  if (runInTerminal && Array.isArray(commandArgs) && commandArgs.length > 0) {
    return ["sh", "-c", 'if command -v omarchy-launch-tui >/dev/null 2>&1; then exec omarchy-launch-tui "$@"; fi; exec "$@"', "_", ].concat(commandArgs)
  }

  if (id) {
    return ["sh", "-c", 'if command -v uwsm-app >/dev/null 2>&1 && command -v gtk-launch >/dev/null 2>&1; then exec uwsm-app -- gtk-launch -- "$1"; fi; if command -v gtk-launch >/dev/null 2>&1; then exec gtk-launch -- "$1"; fi; if command -v gio >/dev/null 2>&1; then exec gio launch "$1"; fi; exit 127', "_", id + ".desktop"]
  }
  return []
}

function formatWorkspaceBadge(workspaceId, workspaceName, minimized) {
  if (minimized) return "Minimized"
  var name = String(workspaceName || "").trim()
  if (name && name.indexOf("special:") === 0) return name.slice("special:".length)
  if (workspaceId > 0) return "WS " + workspaceId
  return name || "Open"
}

if (typeof module !== "undefined") {
  module.exports = {
    PROFILES: PROFILES,
    DEFAULT_CONFIG: DEFAULT_CONFIG,
    MINIMIZED_WORKSPACE: MINIMIZED_WORKSPACE,
    GLASS_ICON_NAMES: GLASS_ICON_NAMES,
    GLASS_ICON_RULES: GLASS_ICON_RULES,
    clamp: clamp,
    normalizeId: normalizeId,
    normalizeProfile: normalizeProfile,
    profileTokens: profileTokens,
    normalizeIconMode: normalizeIconMode,
    parseBool: parseBool,
    mergeConfig: mergeConfig,
    formatQmlColor: formatQmlColor,
    isMinimizedWorkspace: isMinimizedWorkspace,
    isDockWindow: isDockWindow,
    glassIconName: glassIconName,
    iconCandidates: iconCandidates,
    findEntryById: findEntryById,
    resolvePinned: resolvePinned,
    prettyLabel: prettyLabel,
    matchPinnedKey: matchPinnedKey,
    buildItems: buildItems,
    pickWindow: pickWindow,
    safeHexAddress: safeHexAddress,
    magnificationFalloff: magnificationFalloff,
    computeDockLayout: computeDockLayout,
    clampPopupX: clampPopupX,
    splitCommand: splitCommand,
    buildLaunchArgv: buildLaunchArgv,
    formatWorkspaceBadge: formatWorkspaceBadge
  }
}
