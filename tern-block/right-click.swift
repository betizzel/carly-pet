import AppKit

// Tern runs each window in its own process. Never consume an event or forward
// a point from another app, an overlapping window, or a modified click.
let owner = getppid()
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
FileHandle.standardInput.readabilityHandler = { input in
    if input.availableData.isEmpty { exit(0) }
}
func rightClick(_ event: NSEvent) {
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == owner,
          event.modifierFlags.intersection([.shift, .control, .option, .command]).isEmpty,
          let point = event.cgEvent?.location,
          let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else { return }
    for window in windows {
        guard let bounds = window[kCGWindowBounds as String] as? NSDictionary,
              let frame = CGRect(dictionaryRepresentation: bounds), frame.contains(point) else { continue }
        guard window[kCGWindowOwnerPID as String] as? pid_t == owner,
              window[kCGWindowLayer as String] as? Int == 0 else { return }
        print(Int(point.x - frame.minX), Int(point.y - frame.minY))
        fflush(stdout)
        return
    }
}

var monitor: Any?
func setActive(_ active: Bool) {
    if active && monitor == nil {
        monitor = NSEvent.addGlobalMonitorForEvents(matching: .rightMouseDown, handler: rightClick)
    } else if !active, let observer = monitor {
        NSEvent.removeMonitor(observer)
        monitor = nil
    }
}

let workspace = NSWorkspace.shared
let notifications = workspace.notificationCenter
let activation = notifications.addObserver(forName: NSWorkspace.didActivateApplicationNotification,
                                           object: nil, queue: .main) { notification in
    let active = notification.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
    setActive(active?.processIdentifier == owner)
}
setActive(workspace.frontmostApplication?.processIdentifier == owner)
app.run()
