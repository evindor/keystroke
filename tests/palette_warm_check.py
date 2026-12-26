#!/usr/bin/env python3
"""Warm PanelWindow lifecycle, screen reassignment safety, idle graphics loss
and deferred catalog prewarming on the real palette offscreen."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="keystroke-palette-warm-") as temp:
    work = Path(temp)
    project = work / "project"
    shutil.copytree(root, project, ignore=shutil.ignore_patterns(".git", ".claude", ".agents", ".codex", "tests", "__pycache__"))
    (work / "qs").symlink_to("/usr/share/omarchy/shell")
    source = project / "Keystroke.qml"
    qml = source.read_text()
    qml = qml.replace(
        "  id: root\n",
        "  id: root\n  property alias testPanel: panel\n  property alias testScrim: scrimRect\n  property alias testCard: card\n  property alias testMask: panelMask\n  property alias testWarmStartup: warmStartup\n  property alias testPrewarm: prewarm\n",
        1,
    )
    assert qml.count("  PanelWindow {") == 1, "Keystroke.qml no longer has exactly one PanelWindow"
    # Stand-in Window with `mask`, `screen` (whose change emits `closed()`
    # while visible, mirroring Quickshell's ProxyWindowBase::setScreen()), and
    # `testLayer` rewritten from the real `WlrLayershell.layer` binding so we
    # observe the exact layer present whenever `visible` transitions false->true.
    qml = qml.replace(
        "  PanelWindow {",
        "  Window {\n    transientParent: null\n    property var mask: null\n    property var screen: null\n    property var mappedLayers: []\n    onVisibleChanged: if (visible) mappedLayers = mappedLayers.concat([testLayer])\n    onScreenChanged: if (visible) closed()\n    signal resourcesLost()\n    signal closed()\n    width: 1000; height: 800",
    )
    qml = qml.replace("    anchors { top: true; bottom: true; left: true; right: true }\n", "")
    assert "WlrLayershell.layer:" in qml, "Keystroke.qml no longer binds WlrLayershell.layer"
    qml = qml.replace("WlrLayershell.layer:", "property int testLayer:", 1)
    source.write_text("\n".join(line for line in qml.splitlines() if "exclusionMode:" not in line and "WlrLayershell." not in line))

    (work / "bin").mkdir()
    notify = work / "bin/omarchy-notification-send"
    notify.write_text('#!/bin/sh\nprintf "notification\\n" >> "$HOME/notifications"\n')
    notify.chmod(0o755)

    (work / "shell.qml").write_text('''import QtQuick
import Quickshell
import Quickshell.Wayland
import "project"
ShellRoot {
  id: test
  property var steps: []
  property int step: 0
  function check(ok, msg) { if (!ok) { console.log("FAIL", msg); Qt.quit(); throw Error(msg) } }
  function after(ms, fn) { steps.push({ ms: ms, fn: fn }) }
  function next() {
    if (step >= steps.length) { console.log("PASS palette warm"); Qt.quit(); return }
    var s = steps[step++]
    stepTimer.interval = s.ms; stepTimer.fn = s.fn; stepTimer.restart()
  }
  Timer { id: stepTimer; property var fn: null; onTriggered: { fn(); test.next() } }

  Keystroke { id: palette; omarchyPath: Quickshell.env("HOME") }

  Timer { interval: 250; running: true; onTriggered: {
    // 1. Default keepWindowWarm=false: unmaps on close, mask binding inactive
    palette.applyConfigText(JSON.stringify({ version: 1, voice: { enabled: false }, matching: { mode: "off" },
      palette: { animations: "off", windowTransition: "instant" } }))
    test.check(palette.panelWarmCapable, "stand-in Window exercises warm capability")
    test.check(!palette.keepWindowWarm, "keepWindowWarm defaults to false")
    test.check(palette.testPanel.mask === null, "mask binding is inactive when keepWindowWarm is off")
    palette.open('{}')
    test.check(palette.opened && palette.testPanel.visible, "default open maps window")
    palette.cancel()
    test.check(!palette.opened && !palette.testPanel.visible && !palette.panelWarm, "default close unmaps window")

    // 2. Enable keepWindowWarm=true: cold open before warmStartup maps directly on Overlay, stops warmStartup, and drops to Bottom on close
    palette.applyConfigText(JSON.stringify({ version: 1, voice: { enabled: false }, matching: { mode: "off" },
      palette: { animations: "off", windowTransition: "instant", keepWindowWarm: true } }))
    test.check(palette.keepWindowWarm, "keepWindowWarm enabled")
    test.check(palette.testPanel.mask === palette.testMask, "mask binding activates when keepWindowWarm is on")
    test.check(palette.testWarmStartup.running, "enabling keepWindowWarm while closed arms warmStartup")
    palette.testPanel.mappedLayers = []
    palette.open('{}')
    test.check(!palette.testWarmStartup.running, "opening stops pending warmStartup")
    test.check(palette.opened && palette.panelWarm && palette.testPanel.visible, "warm open maps window")
    test.check(palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay,
      "cold warm open maps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    test.check(palette.testPanel.testLayer === WlrLayer.Overlay, "open warm window is on Overlay")
    test.check(palette.testScrim.visible && palette.testCard.visible && palette.testMask.item === palette.testScrim, "open warm window shows content and sets input mask")
    palette.cancel()
    test.check(!palette.opened && palette.panelWarm && palette.testPanel.visible, "warm close keeps window mapped")
    test.check(palette.testPanel.testLayer === WlrLayer.Bottom, "warm close drops to Bottom")
    test.check(!palette.testScrim.visible && !palette.testCard.visible && palette.testMask.item === null, "warm close hides content and clears input mask")

    // 2b. Reopen already-warm on same screen does not remap and raises to Overlay;
    //     screen-switch remap during openRoute/openDmenu maps directly on Overlay.
    palette.testPanel.mappedLayers = []
    palette.open('{}')
    test.check(palette.testPanel.mappedLayers.length === 0 && palette.testPanel.testLayer === WlrLayer.Overlay, "same-screen warm reopen stays mapped and raises to Overlay")
    palette.setPanelScreen({ name: "DP-1" })
    palette.cancel()
    test.check(palette.panelWarm && palette.panelScreenPinned && palette.testPanel.testLayer === WlrLayer.Bottom, "closed pinned warm window is on Bottom")
    palette.testPanel.mappedLayers = []
    palette.open('{}')
    test.check(palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay,
      "screen-switch remap in openRoute maps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.setPanelScreen({ name: "DP-1" })
    palette.cancel()
    palette.testPanel.mappedLayers = []
    palette.open(JSON.stringify({ mode: "input", prompt: "Name" }))
    test.check(palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay,
      "screen-switch remap in openDmenu maps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.cancel()

    // 3. Reopen warm and toggle keepWindowWarm off live -> unmaps cleanly and unpins screen
    palette.open('{}')
    palette.setPanelScreen({ name: "DP-1" })
    test.check(palette.panelScreenPinned && palette.testPanel.screen && palette.testPanel.screen.name === "DP-1", "screen pinned without canceling open palette")
    test.check(palette.opened, "intentional screen switch did not cancel open palette")
    palette.cancel()
    palette.applyConfigText(JSON.stringify({ version: 1, voice: { enabled: false }, matching: { mode: "off" },
      palette: { animations: "off", windowTransition: "instant", keepWindowWarm: false } }))
    test.check(!palette.panelWarm && !palette.testPanel.visible && !palette.panelScreenPinned && palette.testPanel.screen === null, "toggling keepWindowWarm off unmaps and clears pinned screen")

    // 4. Cold openDmenu maps directly on Overlay, and screen switch during active dmenu replacement must not cancel the new request
    palette.applyConfigText(JSON.stringify({ version: 1, voice: { enabled: false }, matching: { mode: "off" },
      palette: { animations: "off", windowTransition: "instant", keepWindowWarm: true } }))
    var home = Quickshell.env("HOME")
    palette.testPanel.mappedLayers = []
    palette.open(JSON.stringify({ mode: "select", options: ["First"], doneFile: home + "/d1-done", selectionFile: home + "/d1-sel" }))
    test.check(palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay,
      "cold openDmenu maps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.setPanelScreen({ name: "DP-1" })
    test.check(palette.opened && palette.requestActive, "first dmenu request survives screen pin")
    // Replace with a second dmenu request and switch screens: d1 is canceled, d2 stays active
    palette.open(JSON.stringify({ mode: "select", options: ["Second"], doneFile: home + "/d2-done", selectionFile: home + "/d2-sel" }))
    palette.setPanelScreen({ name: "DP-2" })
    test.check(palette.opened && palette.requestActive && palette.doneFile === home + "/d2-done", "screen switch does not cancel incoming dmenu request")
    palette.activate()
    test.check(!palette.opened && !palette.requestActive, "activating second dmenu request finishes cleanly")

    // 5. Idle warm graphics loss drops panelWarm silently (no notification, no errorMessage) and next open maps on Overlay
    test.check(palette.panelWarm && palette.testPanel.visible, "still warm after dmenu selection")
    palette.testPanel.resourcesLost()
    test.check(!palette.panelWarm && !palette.testPanel.visible, "idle graphics loss unmaps warm window")
    test.check(palette.errorMessage === "", "idle graphics loss sets no visible errorMessage")
    palette.testPanel.mappedLayers = []
    palette.open('{}')
    test.check(palette.opened && palette.panelWarm && palette.testPanel.visible, "next open recovers after idle graphics loss")
    test.check(palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay,
      "post-graphicsLost open maps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))

    // 6. Active graphics loss (closed then resourcesLost) still notifies once
    palette.testPanel.closed()
    palette.testPanel.resourcesLost()
    test.check(!palette.opened && !palette.panelWarm && !palette.testPanel.visible, "active graphics loss unmaps")
    test.check(palette.errorMessage.indexOf("graphics resources") >= 0, "active graphics loss reports error")

    // 7. Unsolicited closed() stops a pending warmStartup timer, and post-closed open maps directly on Overlay
    palette.open('{}')
    palette.cancel()
    palette.testWarmStartup.restart()
    test.check(palette.testWarmStartup.running, "warmStartup armed")
    palette.testPanel.closed()
    test.check(!palette.testWarmStartup.running && !palette.panelWarm && !palette.testPanel.visible, "unsolicited closed stops pending warmStartup")
    palette.testPanel.mappedLayers = []
    palette.open('{}')
    test.check(palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay,
      "post-closed openRoute maps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.cancel()
    palette.testPanel.closed()
    palette.testPanel.mappedLayers = []
    palette.open(JSON.stringify({ mode: "input", prompt: "After closed" }))
    test.check(palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay,
      "post-closed openDmenu maps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.cancel()
    // Background warmStartup while closed prewarms on Bottom (unsettled until first frameSwapped):
    // opening before frameSwapped remaps directly onto Overlay; opening after frameSwapped stays mapped.
    palette.testPanel.closed()
    palette.testPanel.mappedLayers = []
    palette.testWarmStartup.triggered()
    test.check(palette.panelWarm && palette.testPanel.visible && palette.panelBottomUnsettled && palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Bottom,
      "background warmStartup maps unsettled on Bottom, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.testPanel.mappedLayers = []
    palette.open('{}')
    test.check(!palette.panelBottomUnsettled && palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay && palette.testPanel.testLayer === WlrLayer.Overlay,
      "openRoute before warmStartup frameSwapped remaps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.cancel()
    palette.testPanel.closed()
    palette.testWarmStartup.triggered()
    test.check(palette.panelBottomUnsettled, "warmStartup marks Bottom surface unsettled again")
    palette.testPanel.mappedLayers = []
    palette.open(JSON.stringify({ mode: "input", prompt: "Pre-commit" }))
    test.check(!palette.panelBottomUnsettled && palette.testPanel.mappedLayers.length === 1 && palette.testPanel.mappedLayers[0] === WlrLayer.Overlay && palette.testPanel.testLayer === WlrLayer.Overlay,
      "openDmenu before warmStartup frameSwapped remaps directly on Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.cancel()
    palette.testPanel.closed()
    palette.testWarmStartup.triggered()
    test.check(palette.panelBottomUnsettled, "warmStartup marks unsettled before frameSwapped")
    palette.testPanel.frameSwapped()
    test.check(!palette.panelBottomUnsettled, "frameSwapped settles warm Bottom surface")
    palette.testPanel.mappedLayers = []
    palette.open('{}')
    test.check(palette.testPanel.mappedLayers.length === 0 && palette.testPanel.testLayer === WlrLayer.Overlay,
      "open after warmStartup frameSwapped stays mapped and raises to Overlay, got " + JSON.stringify(palette.testPanel.mappedLayers))
    palette.cancel()

    // 7b. keepWindowWarm=true with windowTransition="fade": stays on Overlay while closing, then drops to Bottom
    palette.applyConfigText(JSON.stringify({ version: 1, voice: { enabled: false }, matching: { mode: "off" },
      palette: { animations: "snappy", windowTransition: "fade", keepWindowWarm: true } }))
    test.check(palette.windowDuration > 0, "fade transition has non-zero duration")
    palette.open('{}')
    test.check(palette.opened && palette.testPanel.testLayer === WlrLayer.Overlay, "fade warm open is on Overlay")
    palette.cancel()
    test.check(!palette.opened && palette.closing && palette.panelShown && palette.testPanel.testLayer === WlrLayer.Overlay && palette.testMask.item === null,
      "fade warm close stays on Overlay with cleared mask while closing")
    test.after(palette.windowDuration + 160, function() {
      test.check(!palette.closing && !palette.panelShown && palette.panelWarm && palette.testPanel.visible && palette.testPanel.testLayer === WlrLayer.Bottom,
        "fade warm close drops to Bottom once closing finishes")

      // 8. Deferred prewarm (120 ms): close before expiry skips catalog; staying open populates it; typing before expiry builds on demand
      palette.applyConfigText(JSON.stringify({ version: 1, voice: { enabled: false }, matching: { mode: "all" },
        palette: { animations: "off", windowTransition: "instant", keepWindowWarm: false } }))
      palette.open('{}')
      test.check(palette.catalogCache === null && palette.testPrewarm.running, "open defers prewarm rather than enumerating immediately")
      palette.cancel()
    })
    test.after(180, function() {
      test.check(palette.catalogCache === null, "closing before prewarm expiry does not build catalog")
      palette.open('{}')
      test.check(palette.catalogCache === null && palette.testPrewarm.running, "reopen arms deferred prewarm")
    })
    test.after(180, function() {
      test.check(palette.catalogCache !== null, "staying open past 120ms populates catalog via prewarm")
      palette.cancel()
      palette.open('{}')
      test.check(palette.catalogCache === null, "next open starts with empty catalog cache")
      palette.setQuery("settings")
      palette.runQuery()
      test.check(palette.catalogCache !== null, "typing before prewarm expiry builds catalog on demand")
      palette.cancel()
    })
    test.after(400, function() {
      // Let dmenu selection writer finish before checking files
    })
    test.next()
  } }
  Timer { interval: 10000; running: true; onTriggered: { console.log("FAIL timeout at step", test.step); Qt.quit() } }
}
''')
    env = dict(os.environ, PATH=str(work / "bin") + os.pathsep + os.environ["PATH"], HOME=str(work), XDG_RUNTIME_DIR=str(work), QT_QPA_PLATFORM="offscreen", QT_QPA_PLATFORMTHEME="generic", QT_QUICK_BACKEND="software", QML_IMPORT_PATH=str(work), OMARCHY_PATH="/usr/share/omarchy")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    result = subprocess.run(["quickshell", "-p", str(work / "shell.qml")], env=env, capture_output=True, text=True, timeout=20)
    output = result.stdout + result.stderr
    assert "PASS palette warm" in output and "FAIL" not in output, output
    assert not any(err in output for err in ["TypeError", "ReferenceError", "Binding loop"]), output
    assert (work / "d1-done").exists() and not (work / "d1-sel").exists(), "replaced first dmenu must cancel"
    assert (work / "d2-done").exists() and (work / "d2-sel").read_text().strip() == "Second", "second dmenu must deliver its selection after screen switch"
    notifs = (work / "notifications").read_text().splitlines() if (work / "notifications").exists() else []
    assert notifs == ["notification"], f"expected exactly 1 notification (active graphics loss only, not idle), got {notifs}"
    print("PASS palette warm: default off, warm lifecycle, screen-switch dmenu safety, silent idle graphics loss, warmStartup cancellation and deferred prewarm")
