import assert from "node:assert/strict"
import { execFileSync, spawnSync } from "node:child_process"
import fs from "node:fs"
import path from "node:path"
import { createRequire } from "node:module"
import { fileURLToPath } from "node:url"

const require = createRequire(import.meta.url)
const testDir = path.dirname(fileURLToPath(import.meta.url))
const dockDir = path.resolve(testDir, "..")
const model = require(path.join(dockDir, "DockModel.js"))

let passed = 0
function test(name, fn) {
  fn()
  passed++
  console.log(`PASS ${name}`)
}

test("profiles and QML color formatting", () => {
  assert.equal(model.normalizeProfile("MIST"), "mist")
  assert.equal(model.normalizeProfile("unknown"), "frost")
  assert.equal(model.profileTokens("ink").shelfAlpha, 0.90)
  assert.equal(model.formatQmlColor("#201c2b", 0.5), "#80201c2b")
  assert.equal(model.formatQmlColor("#fff", 1), "#ffffffff")
  assert.equal(model.formatQmlColor("not-hex", 0), "#00201c2b")
})

test("config merging, clamping, and env overrides", () => {
  const cfg = model.mergeConfig(
    { profile: "mist", iconSize: 120, magnification: 3.0, magnifyRadius: 0.2, slotGap: -4, bottomMargin: 99, pinned: ["foot"] },
    { profile: "ink", iconMode: "system", showPreviews: "0", reducedMotion: "1" }
  )
  assert.equal(cfg.profile, "ink")
  assert.equal(cfg.iconMode, "system")
  assert.equal(cfg.iconSize, 72)
  assert.equal(cfg.magnification, 1.9)
  assert.equal(cfg.magnifyRadius, 1.2)
  assert.equal(cfg.slotGap, 2)
  assert.equal(cfg.bottomMargin, 48)
  assert.equal(cfg.showPreviews, false)
  assert.equal(cfg.reducedMotion, true)
  assert.deepEqual(cfg.pinned, ["foot"])
})

test("safeHexAddress validates and blocks injection", () => {
  assert.equal(model.safeHexAddress("0xAbC123"), "0xabc123")
  assert.equal(model.safeHexAddress("deadbeef"), "0xdeadbeef")
  assert.equal(model.safeHexAddress('0x123"); os.execute("id"), ("'), "")
  assert.equal(model.safeHexAddress(""), "")
})

test("glassIconName matches exact, substring, and categories", () => {
  assert.equal(model.glassIconName("com.mitchellh.ghostty", "", []), "terminal")
  assert.equal(model.glassIconName("org.mozilla.firefox", "", []), "browser")
  assert.equal(model.glassIconName("org.omarchy.nvim", "", []), "editor")
  assert.equal(model.glassIconName("md.obsidian.Obsidian", "", []), "notes")
  assert.equal(model.glassIconName("custom-app", "", ["FileManager"]), "files")
  assert.equal(model.glassIconName("mystery-tool", "", []), "")
})

test("resolvePinned handles aliases, missing entries, and explicit exec", () => {
  const entries = [
    { id: "foot.desktop", name: "Foot", icon: "foot", categories: ["TerminalEmulator"] },
    { id: "firefox", name: "Firefox", icon: "firefox", categories: ["WebBrowser"] }
  ]
  const pinned = model.resolvePinned([
    { id: "terminal", name: "Terminal", icon: "terminal", aliases: ["ghostty", "foot"] },
    { id: "missing", name: "Missing", icon: "notes", aliases: ["not-installed"] },
    { id: "custom", name: "Custom", icon: "generic", exec: "my-tool --gui" },
    "firefox.desktop",
    "uninstalled.desktop"
  ], entries)
  assert.deepEqual(pinned.map(p => p.key), ["terminal", "custom", "firefox"])
  assert.equal(pinned[0].entryId, "foot")
  assert.equal(pinned[1].exec, "my-tool --gui")
  assert.equal(pinned[2].label, "Firefox")
})

test("buildItems groups windows onto pinned aliases and tracks indicators", () => {
  const pins = model.resolvePinned(model.DEFAULT_CONFIG.pinned, [
    { id: "ghostty", name: "Ghostty", icon: "ghostty", categories: ["TerminalEmulator"] },
    { id: "obsidian", name: "Obsidian", icon: "obsidian", categories: ["Office"] }
  ])
  const items = model.buildItems(pins, [
    { source: "hyprland", appId: "com.mitchellh.ghostty", title: "zsh", activated: true, hasParent: false, minimized: false, workspaceId: 1, hasEntry: true, entryId: "ghostty" },
    { source: "hyprland", appId: "ghostty", title: "vim", activated: false, hasParent: false, minimized: false, workspaceId: 2, hasEntry: true, entryId: "ghostty" },
    { source: "hyprland", appId: "md.obsidian.Obsidian", title: "Notes", activated: false, hasParent: false, minimized: true, workspaceId: -99, hasEntry: true, entryId: "obsidian" },
    { source: "hyprland", appId: "dialog-child", title: "Save", activated: false, hasParent: true, minimized: false, workspaceId: 1, hasEntry: true, entryId: "ghostty" },
    { source: "hyprland", appId: "mpv", title: "clip.mkv", activated: false, hasParent: false, minimized: false, workspaceId: 1, hasEntry: true, entryId: "mpv" },
    { source: "wayland", appId: "signal", title: "Chat", activated: false, hasParent: false, minimized: false, workspaceId: -1, hasEntry: true, entryId: "signal" }
  ])

  const term = items.find(i => i.key === "terminal")
  const notes = items.find(i => i.key === "notes")
  const mpv = items.find(i => i.key === "mpv")
  assert.ok(term)
  assert.equal(term.windows.length, 2)
  assert.equal(term.active, true)
  assert.equal(term.minimizedOnly, false)
  assert.ok(notes)
  assert.equal(notes.minimizedOnly, true)
  assert.ok(mpv)
  assert.equal(mpv.pinned, false)
  assert.equal(mpv.glassIcon, "media")
  assert.equal(items.filter(i => i.key === "signal").length, 1)
  assert.equal(items.find(i => i.key === "signal").pinned, false)
  assert.equal(items.find(i => i.key === "signal").glassIcon, "chat")
  assert.equal(items.find(i => i.key === "signal").windows.length, 1)
})

test("pickWindow prefers active workspace, then minimized, and cycles", () => {
  const wins = [
    { workspaceId: 3, minimized: false, activated: false },
    { workspaceId: 1, minimized: false, activated: true },
    { workspaceId: -98, minimized: true, activated: false },
    { workspaceId: 1, minimized: false, activated: false }
  ]
  assert.equal(model.pickWindow(wins, 1), 3)
  assert.equal(model.pickWindow([{ workspaceId: 3, minimized: false, activated: false }, { workspaceId: -98, minimized: true, activated: false }], 1), 1)
  assert.equal(model.pickWindow([], 1), -1)
})

test("magnification curve and dock layout stay symmetric and smooth", () => {
  assert.equal(model.magnificationFalloff(0, 2.3), 1)
  assert.equal(model.magnificationFalloff(2.3, 2.3), 0)
  assert.equal(model.magnificationFalloff(5, 2.3), 0)
  assert.ok(model.magnificationFalloff(1, 2.3) > model.magnificationFalloff(1.8, 2.3))

  const rest = model.computeDockLayout(5, 60, 48, 1.5, 2.35, -1, 6)
  assert.equal(rest.totalWidth, rest.restWidth)
  assert.ok(rest.scales.every(s => s === 1))

  const mid = rest.restCenters[2]
  const mag = model.computeDockLayout(5, 60, 48, 1.5, 2.35, mid, 6)
  assert.ok(mag.totalWidth > rest.restWidth)
  assert.ok(Math.abs(mag.scales[2] - 1.5) < 1e-6)
  assert.ok(Math.abs(mag.scales[1] - mag.scales[3]) < 1e-6)
  assert.ok(Math.abs(mag.scales[0] - mag.scales[4]) < 1e-6)
  assert.ok(mag.scales[2] > mag.scales[1] && mag.scales[1] > mag.scales[0])
})

test("clampPopupX, splitCommand, buildLaunchArgv, and workspace badge", () => {
  assert.equal(model.clampPopupX(10, 200, 1920, 12), 12)
  assert.equal(model.clampPopupX(1915, 200, 1920, 12), 1708)
  assert.deepEqual(model.splitCommand('foot --title "My Shell" -e \'nvim a.txt\''), ["foot", "--title", "My Shell", "-e", "nvim a.txt"])
  const argv = model.buildLaunchArgv("firefox.desktop", "", false, [])
  assert.equal(argv[0], "sh")
  assert.equal(argv[argv.length - 1], "firefox.desktop")
  const tuiArgv = model.buildLaunchArgv("nvim", "", true, ["nvim"])
  assert.equal(tuiArgv[tuiArgv.length - 1], "nvim")
  assert.equal(model.formatWorkspaceBadge(2, "2", false), "WS 2")
  assert.equal(model.formatWorkspaceBadge(-99, "special:minimized", true), "Minimized")
})

test("config.json is valid and references existing glass icons", () => {
  const cfg = JSON.parse(fs.readFileSync(path.join(dockDir, "config.json"), "utf8"))
  assert.equal(cfg.profile, "frost")
  assert.equal(cfg.iconMode, "glass")
  for (const pin of cfg.pinned) {
    assert.ok(fs.existsSync(path.join(dockDir, "icons", `${pin.icon}.svg`)), `missing icon ${pin.icon}.svg`)
  }
})

test("all 12 glass SVG icons are valid XML with unique gradient IDs", () => {
  const py = `
import glob, os, xml.etree.ElementTree as ET
icons_dir = ${JSON.stringify(path.join(dockDir, "icons"))}
files = sorted(glob.glob(os.path.join(icons_dir, "*.svg")))
assert len(files) == 12, f"expected 12 SVGs, found {len(files)}"
seen_ids = set()
for fp in files:
    tree = ET.parse(fp)
    root = tree.getroot()
    assert root.attrib.get("viewBox") == "0 0 64 64", f"bad viewBox in {fp}"
    for elem in root.iter():
        gid = elem.attrib.get("id")
        if gid:
            assert gid not in seen_ids, f"duplicate SVG id {gid} in {fp}"
            seen_ids.add(gid)
print(f"OK {len(files)} SVGs, {len(seen_ids)} unique ids")
`
  const out = execFileSync("python3", ["-c", py], { encoding: "utf8" }).trim()
  assert.match(out, /^OK 12 SVGs/)
})

test("QML files are standalone, balanced, and avoid known Qt Quick pitfalls", () => {
  const qmlFiles = ["shell.qml", "DockSurface.qml", "PreviewPopup.qml"]
  const modelRefs = new Set()

  for (const file of qmlFiles) {
    const src = fs.readFileSync(path.join(dockDir, file), "utf8")
    // Standalone check: must not import Omarchy shell's internal qs.* modules.
    assert.doesNotMatch(src, /import\s+qs\.(Commons|Ui)/, `${file} must remain standalone`)

    // Lex comments and quoted strings without corrupting regex literals like /^file:\/\//.
    const stack = []
    let line = 1
    let inSingle = false
    let inDouble = false
    let inLineComment = false
    let inBlockComment = false
    let inRegex = false
    let inRegexClass = false
    for (let i = 0; i < src.length; i++) {
      const ch = src[i]
      const next = src[i + 1]
      if (ch === "\n") {
        line++
        inLineComment = false
        inRegex = false
        inRegexClass = false
        continue
      }
      if (inLineComment) continue
      if (inBlockComment) {
        if (ch === "*" && next === "/") { inBlockComment = false; i++ }
        continue
      }
      if (inSingle) {
        if (ch === "\\") { i++; continue }
        if (ch === "'") inSingle = false
        continue
      }
      if (inDouble) {
        if (ch === "\\") { i++; continue }
        if (ch === '"') inDouble = false
        continue
      }
      if (inRegex) {
        if (ch === "\\") { i++; continue }
        if (ch === "[") inRegexClass = true
        else if (ch === "]") inRegexClass = false
        else if (ch === "/" && !inRegexClass) inRegex = false
        continue
      }
      if (ch === "/" && next === "/") { inLineComment = true; i++; continue }
      if (ch === "/" && next === "*") { inBlockComment = true; i++; continue }
      if (ch === "'") { inSingle = true; continue }
      if (ch === '"') { inDouble = true; continue }
      if (ch === "/") {
        // Heuristic: regex literal after (, =, :, ,, !, ?, return, or whitespace-preceded start.
        const prev = src.slice(Math.max(0, i - 1), i)
        if ("(=:,!?[&|;".includes(prev)) { inRegex = true; continue }
      }
      if (ch === "{" || ch === "(" || ch === "[") stack.push({ ch, line })
      else if (ch === "}" || ch === ")" || ch === "]") {
        const last = stack.pop()
        const match = last && ((last.ch === "{" && ch === "}") || (last.ch === "(" && ch === ")") || (last.ch === "[" && ch === "]"))
        assert.ok(match, `unbalanced delimiter ${last ? last.ch + "@" + last.line : "none"} / ${ch}@${line} in ${file}`)
      }
    }
    assert.equal(stack.length, 0, `unclosed delimiter(s) in ${file}: ${stack.map(s => s.ch + "@" + s.line).join(", ")}`)

    // Ensure every DockModel.<member> reference actually exists (skip import "DockModel.js").
    for (const m of src.matchAll(/DockModel\.([A-Za-z0-9_]+)/g)) {
      if (m[1] !== "js") modelRefs.add(m[1])
    }

    // Reject invalid padding props directly on Row/Column (without matching child Text items).
    assert.doesNotMatch(src, /\b(Row|Column)\s*\{[^{}]*\b(leftPadding|rightPadding|topPadding|bottomPadding)\s*:/, `invalid padding property on Row/Column in ${file}`)
  }

  for (const ref of modelRefs) {
    assert.ok(Object.prototype.hasOwnProperty.call(model, ref), `missing DockModel export: ${ref}`)
  }

  const previewSrc = fs.readFileSync(path.join(dockDir, "PreviewPopup.qml"), "utf8")
  assert.match(previewSrc, /ScreencopyView\s*\{/)
  assert.match(previewSrc, /captureSource:\s*popup\.liveActive/)
  assert.match(previewSrc, /live:\s*popup\.liveActive/)
  assert.match(previewSrc, /hasContent/)
  assert.match(previewSrc, /constraintSize:/)
})

test("dock/run executable, flags, dry-run, and error handling", () => {
  const runPath = path.join(dockDir, "run")
  fs.accessSync(runPath, fs.constants.X_OK)

  const help = spawnSync(runPath, ["--help"], { encoding: "utf8" })
  assert.equal(help.status, 0)
  assert.match(help.stdout, /Usage: dock\/run/)

  const check = spawnSync(runPath, ["--check", "--profile", "mist", "--icon-mode", "system", "--no-previews", "--reduced-motion"], { encoding: "utf8" })
  assert.equal(check.status, 0)
  assert.match(check.stdout, /profile=mist/)
  assert.match(check.stdout, /icon-mode=system/)
  assert.match(check.stdout, /previews=0/)
  assert.match(check.stdout, /reduced-motion=1/)
  assert.match(check.stdout, new RegExp(`command=.* -p ${dockDir.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`))

  const badProfile = spawnSync(runPath, ["--profile", "neon"], { encoding: "utf8" })
  assert.equal(badProfile.status, 2)

  const missingCfg = spawnSync(runPath, ["--check", "--config", path.join(dockDir, "nope.json")], { encoding: "utf8" })
  assert.equal(missingCfg.status, 1)
})

console.log(`\nAll ${passed} dock checks passed.`)
