import Carbon.HIToolbox

// Register a single chord with macOS. No keyboard monitoring or Accessibility grant.
final class VisibilityShortcut {
    private static let id = EventHotKeyID(signature: 0x43504554, id: 1) // CPET
    private var key: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private let toggle: () -> Void
    private var pressed = false

    init?(_ toggle: @escaping () -> Void) {
        self.toggle = toggle
        var events = [kEventHotKeyPressed, kEventHotKeyReleased].map {
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32($0))
        }
        let target = GetApplicationEventTarget()
        let count = events.count
        let installed = InstallEventHandler(target, { _, event, context in
            guard let event, let context else { return OSStatus(eventNotHandledErr) }
            var id = EventHotKeyID()
            guard GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                                    nil, MemoryLayout<EventHotKeyID>.size, nil, &id) == noErr,
                  id.signature == VisibilityShortcut.id.signature, id.id == VisibilityShortcut.id.id
            else { return OSStatus(eventNotHandledErr) }
            let shortcut = Unmanaged<VisibilityShortcut>.fromOpaque(context).takeUnretainedValue()
            let down = GetEventKind(event) == UInt32(kEventHotKeyPressed)
            let shouldToggle = down && !shortcut.pressed
            shortcut.pressed = down
            if shouldToggle { shortcut.toggle() }
            return noErr
        }, count, &events, Unmanaged.passUnretained(self).toOpaque(), &handler)
        guard installed == noErr else { return nil }
        guard RegisterEventHotKey(UInt32(kVK_ANSI_P), UInt32(controlKey | optionKey),
                                  Self.id, target, OptionBits(kEventHotKeyExclusive), &key) == noErr else { return nil }
    }

    deinit {
        if let key { UnregisterEventHotKey(key) }
        if let handler { RemoveEventHandler(handler) }
    }
}
