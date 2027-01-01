import Carbon.HIToolbox

// Independent registrations keep one conflicting chord from disabling the other.
final class PetShortcut {
    enum Action: UInt32 { case visibility = 1, snapshot }
    private let id: EventHotKeyID
    private var key: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private let perform: () -> Void
    private var pressed = false

    init?(_ action: Action, perform: @escaping () -> Void) {
        id = EventHotKeyID(signature: 0x43504554, id: action.rawValue) // CPET
        self.perform = perform
        var events = [kEventHotKeyPressed, kEventHotKeyReleased].map {
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32($0))
        }
        let target = GetApplicationEventTarget()
        let count = events.count
        let installed = InstallEventHandler(target, { _, event, context in
            guard let event, let context else { return OSStatus(eventNotHandledErr) }
            let shortcut = Unmanaged<PetShortcut>.fromOpaque(context).takeUnretainedValue()
            var id = EventHotKeyID()
            guard GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                                    nil, MemoryLayout<EventHotKeyID>.size, nil, &id) == noErr,
                  id.signature == shortcut.id.signature, id.id == shortcut.id.id
            else { return OSStatus(eventNotHandledErr) }
            let down = GetEventKind(event) == UInt32(kEventHotKeyPressed)
            let firstPress = down && !shortcut.pressed
            shortcut.pressed = down
            if firstPress { shortcut.perform() }
            return noErr
        }, count, &events, Unmanaged.passUnretained(self).toOpaque(), &handler)
        guard installed == noErr else { return nil }
        let code = action == .snapshot ? kVK_ANSI_Period : kVK_ANSI_P
        let modifiers = action == .snapshot ? controlKey : controlKey | optionKey
        guard RegisterEventHotKey(UInt32(code), UInt32(modifiers), id, target,
                                  OptionBits(kEventHotKeyExclusive), &key) == noErr else { return nil }
    }

    deinit {
        if let key { UnregisterEventHotKey(key) }
        if let handler { RemoveEventHandler(handler) }
    }
}
