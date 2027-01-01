import Cocoa
import UniformTypeIdentifiers

final class ChatPanel: NSPanel, NSTextFieldDelegate {
    private let strip = ScreenshotStrip(frame: NSRect(x: 16, y: 94, width: 340, height: 52))
    private let attachButton = NSButton()
    private let expandButton = NSButton()
    private let micButton = NSButton()
    private let portrait = NSImageView()
    private let background = ChatGlass(radius: 34)
    private let composer = ChatGlass(radius: 21, light: true)
    private let voiceGlass = ChatGlass(radius: 21, light: true)
    private let expandGlass = ChatGlass(radius: 21, light: true)
    private let recent = ChatGlass(radius: 28)
    private let recentTitle = NSTextField(labelWithString: "")
    private let recentDetail = NSTextField(labelWithString: "")
    private let clock = NSImageView()
    private let openRecent = NSButton()
    private var skin = ""
    private(set) var expanded = false
    private(set) var presentationID = 0
    var progressAbove = false {
        didSet { if oldValue != progressAbove && !expanded { arrange() } }
    }
    private var idleTimer: Timer?
    private var screenSize = NSSize(width: 620, height: 840)
    private let openButton = NSButton()
    var onOpenConversation: (() -> Void)?
    var onLayout: (() -> Void)?
    private let voiceButton = NSButton()
    private let voiceQueue = DispatchQueue(label: "io.github.betizzel.carly-pet.voice", qos: .userInitiated)
    private var voicePending = false
    private var voicePhase: String?
    private let voiceSession = Tern.VoiceSession()
    private var voiceWarning: String?
    private(set) var capturing = false
    var onReveal: (() -> Void)?
    var onCapture: ((Bool) -> Void)?
    private let nameButton = NSButton()
    var onRename: ((String) -> Void)?
    private var petName = "Carly"
    private let status = NSTextField(labelWithString: "")
    private let scroll = NSScrollView()
    private let dialogue = DialogueView()
    private let input = NSTextField()
    private let sendButton = NSButton()
    private let tern: Tern
    private var displayed: [Observation.Exchange]?
    private var workStatus: String?
    private var connected = false
    private var sending = false
    private enum SendMode { case blocked, followUp, ready }
    private var sendMode = SendMode.blocked
    private var unconfirmed = false {
        didSet { if oldValue != unconfirmed { arrange() } }
    }
    var onDismiss: ((_ timedOut: Bool) -> Void)?
    var onSubmit: (() -> Void)?
    override var canBecomeKey: Bool { true }

    init(tern: Tern, name: String) {
        self.tern = tern
        petName = name
        let rect = NSRect(x: 0, y: 0, width: 340, height: 110)
        super.init(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        level = .floating
        isOpaque = false
        hasShadow = true
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        backgroundColor = .clear
        appearance = NSAppearance(named: .darkAqua)
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        animationBehavior = .none
        let card = NSView(frame: rect)
        contentView = card
        for view in [background, recent, composer, voiceGlass, expandGlass] { card.addSubview(view) }
        card.addSubview(portrait)
        nameButton.isBordered = false
        nameButton.font = .systemFont(ofSize: 14, weight: .semibold)
        nameButton.contentTintColor = .white
        nameButton.cell?.lineBreakMode = .byTruncatingTail
        nameButton.toolTip = "Rename…"
        nameButton.target = self
        nameButton.action = #selector(rename)
        nameButton.wantsLayer = true
        nameButton.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.13).cgColor
        nameButton.layer?.cornerRadius = 14
        nameButton.layer?.borderColor = PetTheme.edge.cgColor
        nameButton.layer?.borderWidth = 1
        card.addSubview(nameButton)
        status.font = .systemFont(ofSize: 11.5)
        status.alignment = .center
        status.lineBreakMode = .byTruncatingTail
        card.addSubview(status)
        clock.image = NSImage(systemSymbolName: "clock", accessibilityDescription: "Recent conversation")
        clock.contentTintColor = PetTheme.muted
        clock.frame = NSRect(x: 16, y: 28, width: 16, height: 16)
        recentTitle.font = .systemFont(ofSize: 13.5, weight: .semibold)
        recentTitle.textColor = PetTheme.ink
        recentTitle.frame = NSRect(x: 36, y: 25, width: 284, height: 20)
        recentDetail.font = .systemFont(ofSize: 13.5)
        recentDetail.frame = NSRect(x: 15, y: 9, width: 310, height: 18)
        for label in [recentTitle, recentDetail] {
            label.lineBreakMode = .byTruncatingTail
            card.addSubview(label)
        }
        card.addSubview(clock)
        openRecent.isBordered = false
        openRecent.title = ""
        openRecent.toolTip = "Open conversation"
        openRecent.target = self
        openRecent.action = #selector(toggleExpanded)
        card.addSubview(openRecent)
        scroll.drawsBackground = false
        scroll.borderType = .noBorder
        scroll.hasVerticalScroller = true
        scroll.scrollerStyle = .overlay
        scroll.autohidesScrollers = true
        scroll.documentView = dialogue
        card.addSubview(scroll)
        card.addSubview(strip)
        strip.changed = { [weak self] in
            self?.unconfirmed = false
            self?.arrange()
            self?.updateControls()
            self?.syncIdleTimer(activity: true)
        }
        input.font = .systemFont(ofSize: 14.5)
        input.textColor = .white
        input.lineBreakMode = .byClipping
        input.cell?.wraps = false
        input.cell?.isScrollable = true
        input.usesSingleLineMode = true
        input.isBordered = false
        input.drawsBackground = false
        input.focusRingType = .none
        input.delegate = self
        card.addSubview(input)
        func icon(_ button: NSButton, _ symbol: String, _ label: String, _ action: Selector, size: CGFloat) {
            button.title = ""
            button.isBordered = false
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: label)
            button.imagePosition = .imageOnly
            button.symbolConfiguration = .init(pointSize: size, weight: .medium)
            button.contentTintColor = .white
            button.toolTip = label
            button.target = self
            button.action = action
            card.addSubview(button)
        }
        icon(attachButton, "plus", "Add screenshot or image", #selector(attachments), size: 16)
        icon(voiceButton, "waveform", "Start voice chat", #selector(toggleVoice), size: 16)
        icon(micButton, "mic", "Start voice chat", #selector(toggleVoice), size: 14)
        icon(expandButton, "chevron.down", "Expand conversation", #selector(toggleExpanded), size: 14)
        icon(openButton, "arrow.up.right.square", "Open this conversation in a Carly block in Tern",
             #selector(openConversation), size: 14)
        openButton.title = "Open in Tern"
        openButton.font = .systemFont(ofSize: 13, weight: .medium)
        openButton.wantsLayer = true
        openButton.layer?.cornerRadius = 16
        openButton.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.12).cgColor
        icon(sendButton, "arrow.up", "Send (Return)", #selector(send), size: 15)
        sendButton.wantsLayer = true
        sendButton.layer?.cornerRadius = 13
        initialFirstResponder = input
        updateName()
        arrange()
        updateControls()
    }

    func showPortrait(_ sheet: SpriteSheet) {
        portrait.image = sheet[.idle].first
        skin = sheet.pet.name.components(separatedBy: " — ").last ?? sheet.pet.name
        refreshSummary()
    }

    private var greeting: String { "Hi, I’m \(petName) (\(skin))" }

    private func updateName() {
        title = "Ask \(petName)"
        nameButton.title = petName
        input.setAccessibilityLabel("Message \(petName)")
        let w = min(206, ceil((petName as NSString).size(withAttributes: [.font: nameButton.font!]).width) + 24)
        nameButton.frame = NSRect(x: (frame.width - w) / 2, y: frame.height - 68, width: w, height: 28)
        refreshSummary()
    }

    private func refreshSummary() {
        let latest = displayed?.last
        let question = latest?.question ?? ""
        recentTitle.stringValue = question.isEmpty ? greeting : question
        let answer = latest?.answer ?? ""
        recentDetail.stringValue = connected ? (answer.isEmpty ? "What’s on your mind?" : answer) : status.stringValue
        if connected, let workStatus { recentTitle.stringValue = workStatus }
        recentDetail.textColor = connected ? NSColor.white.withAlphaComponent(0.65) : status.textColor
        let hint: String
        if sendMode == .followUp {
            hint = strip.images.isEmpty ? "Follow up with \(petName)" : "Send images after reply"
        } else {
            hint = expanded ? "Send a message" : (latest == nil ? "Start new chat" : "Message \(petName)")
        }
        if input.placeholderString != hint { input.placeholderString = hint }
        status.isHidden = !expanded || (connected && workStatus == nil)
    }

    @objc private func attachments() {
        let menu = NSMenu()
        for (title, action) in [("Take Screenshot…", #selector(capture)), ("Choose Images…", #selector(chooseImages))] {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: attachButton.bounds.maxY), in: attachButton)
    }

    @objc private func openConversation() { onOpenConversation?() }

    func conversationOpened() {
        if !voicePending && voicePhase == nil && !capturing && attachedSheet == nil { dismiss() }
    }

    @objc private func toggleExpanded() {
        expanded.toggle()
        arrange()
        if expanded { dialogue.scrollToEnd(in: scroll) }
        syncIdleTimer(activity: true)
        makeFirstResponder(input)
    }

    private func arrange() {
        let extra: CGFloat = strip.images.isEmpty ? 0 : 62
        let width: CGFloat = expanded ? min(600, screenSize.width - 20) : 340
        let compact = progressAbove && !unconfirmed
        let h = expanded ? min(820, screenSize.height - 20) : (compact ? 54 : 110) + extra
        setContentSize(NSSize(width: width, height: h))
        for view in [background, scroll, nameButton, portrait, micButton, openButton] { view.isHidden = !expanded }
        for view in [recent, recentTitle, recentDetail, openRecent, clock] { view.isHidden = expanded || compact }
        background.frame = NSRect(x: 0, y: 0, width: width, height: h)
        openButton.imagePosition = width < 408 ? .imageOnly : .imageRight
        openButton.frame = NSRect(x: 54, y: h - 44, width: width < 408 ? 36 : 124, height: 32)
        recent.frame = NSRect(x: 0, y: 0, width: 340, height: 56)
        openRecent.frame = recent.frame
        let y: CGFloat = expanded ? 10 : h - 42
        let x: CGFloat = expanded ? 10 : 0
        let w: CGFloat = expanded ? width - 20 : 242
        let height: CGFloat = expanded ? 38 : 42
        composer.frame = NSRect(x: x, y: y, width: w, height: height)
        attachButton.frame = NSRect(x: x + 3, y: composer.frame.midY - 16, width: 32, height: 32)
        input.frame = NSRect(x: x + 36, y: composer.frame.midY - 10.5, width: w - (expanded ? 104 : 74), height: 21)
        sendButton.frame = NSRect(x: x + w - 32, y: composer.frame.midY - 13, width: 26, height: 26)
        micButton.frame = NSRect(x: x + w - 68, y: composer.frame.midY - 15, width: 30, height: 30)
        voiceGlass.frame = expanded ? NSRect(x: width - 46, y: h - 46, width: 36, height: 36) : NSRect(x: 250, y: y, width: 42, height: 42)
        expandGlass.frame = expanded ? NSRect(x: 10, y: h - 46, width: 36, height: 36) : NSRect(x: 298, y: y, width: 42, height: 42)
        voiceButton.frame = voiceGlass.frame
        expandButton.frame = expandGlass.frame
        expandButton.toolTip = expanded ? "Back to quick chat" : "Expand conversation"
        portrait.frame = NSRect(x: width / 2 - 18, y: h - 43, width: 36, height: 38)
        status.frame = NSRect(x: 14, y: h - 86, width: width - 28, height: 16)
        strip.setFrameOrigin(NSPoint(x: 6, y: expanded ? 55 : (compact ? 5 : 61)))
        let bottom: CGFloat = 57 + extra
        scroll.frame = NSRect(x: 12, y: bottom, width: width - 24, height: max(1, h - bottom - 88))
        updateName()
        updateVoiceIcons()
        if expanded {
            dialogue.display(displayed ?? [], greeting: greeting, in: scroll)
        }
        if isVisible { onLayout?() }
    }

    @objc func rename() {
        guard attachedSheet == nil else { return }
        let prompt = NSAlert()
        prompt.messageText = "Rename pet"
        prompt.informativeText = "This changes her name on this Mac. Leave it blank to go back to Carly."
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 250, height: 25))
        field.stringValue = petName
        field.placeholderString = "Carly"
        field.usesSingleLineMode = true
        field.setAccessibilityLabel("Pet name")
        prompt.accessoryView = field
        prompt.addButton(withTitle: "Save")
        prompt.addButton(withTitle: "Cancel")
        prompt.window.initialFirstResponder = field
        prompt.beginSheetModal(for: self) { [weak self] response in
            guard let self else { return }
            if response == .alertFirstButtonReturn {
                let cleaned = field.stringValue.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
                self.petName = cleaned.isEmpty ? "Carly" : cleaned
                self.updateName()
                self.onRename?(self.petName)
            }
            self.makeFirstResponder(self.input)
        }
        field.selectText(nil)
    }

    @objc private func toggleVoice() {
        guard !voicePending else { return }
        let start = voicePhase == nil
        guard !start || (sendMode == .ready && !sending && !capturing) else { return }
        voiceWarning = nil
        voicePending = true
        showStatus(start ? "Connecting voice…" : "Ending voice…")
        voiceQueue.async { [weak self, tern, voiceSession] in
            let confirmed = voiceSession.set(active: start, in: tern)
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.voicePending = false
                if !confirmed {
                    self.voiceWarning = start ? "Voice unavailable · check Tern" : "Still active · stop voice in Tern"
                }
                self.onSubmit?()
            }
        }
    }

    private func syncVoice(_ phase: String?) {
        guard voicePhase != phase else { return }
        voicePhase = phase
        voiceWarning = nil
        updateVoiceIcons()
    }

    private func updateVoiceIcons() {
        let label = voicePhase == nil ? "Start voice chat" : "Stop voice chat"
        voiceButton.toolTip = label
        micButton.toolTip = label
        voiceButton.image = NSImage(systemSymbolName: voicePhase == nil ? (expanded ? "phone" : "waveform") : "phone.down.fill",
                                    accessibilityDescription: label)
        micButton.image = NSImage(systemSymbolName: voicePhase == nil ? "mic" : "stop.circle.fill", accessibilityDescription: label)
        voiceButton.contentTintColor = voicePhase == nil ? .white : PetTheme.pink
        micButton.contentTintColor = voiceButton.contentTintColor
    }

    func endPetVoice(completion: (() -> Void)? = nil) {
        // Serialize with Start so a quick close cannot leave a late mic running.
        voiceQueue.async { [tern, voiceSession] in
            let stopped = voiceSession.endIfOwned(in: tern)
            DispatchQueue.main.async {
                if !stopped {
                    let alert = NSAlert()
                    alert.messageText = "Could not confirm voice stopped"
                    alert.informativeText = "Check the microphone in Tern."
                    alert.runModal()
                }
                completion?()
            }
        }
    }

    private func imageError(_ text: String) {
        let alert = NSAlert()
        alert.messageText = text
        alert.beginSheetModal(for: self)
    }

    @objc private func chooseImages() {
        let picker = NSOpenPanel()
        picker.allowedContentTypes = [.image]
        picker.allowsMultipleSelection = true
        picker.prompt = "Attach"
        picker.beginSheetModal(for: self) { [weak self] response in
            guard let self, response == .OK else { return }
            for url in picker.urls {
                if self.strip.full { self.imageError("Attach up to four images per message."); break }
                if !self.strip.append(CGImageSourceCreateWithURL(url as CFURL, nil)) {
                    self.imageError("Couldn’t read that image. Try a PNG or JPEG.")
                    break
                }
            }
            self.makeFirstResponder(self.input)
        }
    }

    func pasteImage(from board: NSPasteboard) -> Bool {
        guard let data = board.data(forType: .png) ?? board.data(forType: .tiff) else { return false }
        if !strip.append(CGImageSourceCreateWithData(data as CFData, nil)) {
            imageError(strip.full ? "Attach up to four images per message." : "Couldn’t read that image.")
        }
        return true
    }

    @objc func capture() {
        guard !capturing, !sending, !voicePending, attachedSheet == nil else { return }
        guard !strip.full else {
            if !isVisible { onReveal?() }
            imageError("Attach up to four images per message.")
            return
        }
        let wasVisible = isVisible, wasKey = isKeyWindow
        capturing = true
        updateControls()
        alphaValue = 0
        onCapture?(true)
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let result = Result { try RegionCapture.select() }
            DispatchQueue.main.async { [weak self] in
                self?.finishCapture(result, wasVisible: wasVisible, wasKey: wasKey)
            }
        }
    }

    private func finishCapture(_ result: Result<Data?, Error>, wasVisible: Bool, wasKey: Bool) {
        capturing = false
        alphaValue = 1
        onCapture?(false)
        updateControls()
        guard !wasVisible || isVisible else { return }
        if case .success(nil) = result, CGPreflightScreenCaptureAccess() {
            if wasKey { present() }
            return
        }
        // Leave closed chat alone until we have an attachment or an error to show.
        if isVisible { present() } else { onReveal?() }
        switch result {
        case .success(let data?):
            if !strip.append(CGImageSourceCreateWithData(data as CFData, nil)) {
                imageError("Couldn’t read this selection. Try pasting with ⌘V.")
            }
        case .success(nil):
            imageError("No screenshot taken. Allow Screen Recording in System Settings, or use ⇧⌃⌘4 and paste with ⌘V.")
        case .failure:
            imageError("Couldn’t start screen capture. Try ⇧⌃⌘4 and paste with ⌘V.")
        }
    }

    func place(under pet: NSPanel, anchor: CGPoint, on screen: NSRect) {
        if screenSize != screen.size {
            screenSize = screen.size
            if expanded { arrange() }
        }
        let inset = frame.width / 2 + 6
        let x = min(max(anchor.x + pet.frame.width / 2, screen.minX + inset), screen.maxX - inset)
        let y = max(screen.minY + frame.height + 10, min(anchor.y, screen.maxY - pet.frame.height - 172))
        pet.ignoresMouseEvents = expanded
        pet.alphaValue = (capturing || expanded) ? 0 : 1
        if !expanded { pet.setFrameOrigin(NSPoint(x: x - pet.frame.width / 2, y: y)) }
        let bottom = expanded ? min(max(anchor.y - frame.height / 2 + pet.frame.height / 2, screen.minY + 10),
                                  screen.maxY - frame.height - 10) : y - frame.height - 4
        setFrameOrigin(NSPoint(x: x - frame.width / 2, y: bottom))
    }

    func present() {
        presentationID += 1
        if !isVisible {
            sendMode = .blocked
            showStatus(sending ? "Sending…" : "Connecting to Tern…")
        }
        makeKeyAndOrderFront(nil)
        makeFirstResponder(input)
        syncIdleTimer(activity: true)
    }

    // Polls and changing step counts are not user activity.
    private func syncIdleTimer(activity: Bool = false) {
        guard isVisible, !expanded, !sending, !capturing, !voicePending, voicePhase == nil else {
            idleTimer?.invalidate()
            idleTimer = nil
            return
        }
        if let idleTimer {
            if activity { idleTimer.fireDate = Date(timeIntervalSinceNow: 60) }
        } else {
            idleTimer = Timer.scheduledTimer(timeInterval: 60, target: self, selector: #selector(idleExpired),
                                             userInfo: nil, repeats: false)
        }
    }

    @objc private func idleExpired() {
        idleTimer = nil
        if attachedSheet == nil { dismiss(timedOut: true) } else { syncIdleTimer() }
    }

    override func sendEvent(_ event: NSEvent) {
        switch event.type {
        case .keyDown, .leftMouseDown, .rightMouseDown, .scrollWheel: syncIdleTimer(activity: true)
        default: break
        }
        super.sendEvent(event)
    }

    @objc func dismiss() { dismiss(timedOut: false) }

    private func dismiss(timedOut: Bool) {
        guard isVisible else { return }
        idleTimer?.invalidate()
        idleTimer = nil
        endPetVoice()
        orderOut(nil)
        displayed = nil
        workStatus = nil
        dialogue.subviews.forEach { $0.removeFromSuperview() }
        expanded = false
        arrange()
        onDismiss?(timedOut)
    }

    override func cancelOperation(_ sender: Any?) { dismiss() }

    // Accessory apps have no Edit menu to dispatch the standard key equivalents.
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        if event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command,
           let editor = firstResponder as? NSTextView {
            switch event.charactersIgnoringModifiers {
            case "a": editor.selectAll(nil)
            case "x": editor.cut(nil)
            case "c": editor.copy(nil)
            case "v":
                if !sending && !capturing && !pasteImage(from: .general) { editor.pasteAsPlainText(nil) }
            case "z": editor.undoManager?.undo()
            default: return super.performKeyEquivalent(with: event)
            }
            return true
        }
        return super.performKeyEquivalent(with: event)
    }

    func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
        switch selector {
        case #selector(NSResponder.insertNewline(_:)): send()
        case #selector(NSResponder.cancelOperation(_:)): dismiss()
        default: return false
        }
        return true
    }

    private var message: String { input.stringValue.trimmingCharacters(in: .whitespacesAndNewlines) }

    func controlTextDidChange(_ obj: Notification) {
        if unconfirmed {
            unconfirmed = false
            showStatus("Draft edited")
        }
        syncIdleTimer(activity: true)
        updateControls()
    }

    private func updateControls() {
        syncIdleTimer()
        strip.locked = sending || capturing
        attachButton.isEnabled = !strip.locked && !strip.full
        voiceButton.isEnabled = !voicePending && !strip.locked && (voicePhase != nil || sendMode == .ready)
        micButton.isEnabled = voiceButton.isEnabled
        let waitingForImages = sendMode == .followUp && !strip.images.isEmpty
        sendButton.toolTip = waitingForImages ? "Send images after this reply" :
            (sendMode == .followUp ? "Queue follow-up (Return)" : "Send (Return)")
        sendButton.isEnabled = sendMode != .blocked && !unconfirmed && !waitingForImages && !voicePending && !strip.locked &&
            (!message.isEmpty || !strip.images.isEmpty)
        sendButton.layer?.backgroundColor = NSColor(srgbRed: 0.37, green: 0.64, blue: 0.95,
                                                   alpha: sendButton.isEnabled ? 0.92 : 0.32).cgColor
    }

    private func showStatus(_ text: String, warning: Bool = false, connected: Bool = false) {
        self.connected = connected
        status.stringValue = text
        status.textColor = warning ? .systemOrange : PetTheme.muted
        status.toolTip = text
        refreshSummary()
        updateControls()
    }

    func update(_ sample: Observation?) {
        guard !voicePending else { return }
        if let sample, sample.voicePhase == nil {
            syncVoice(nil)
            voiceQueue.async { [voiceSession] in voiceSession.ended() }
        }
        guard isVisible, !sending else { return }
        guard let sample else {
            sendMode = .blocked
            showStatus("Open a Tern window to connect.", warning: true)
            return
        }
        if let turns = sample.conversation, turns != displayed {
            displayed = turns
            if expanded { dialogue.display(turns, greeting: greeting, in: scroll) }
        }
        workStatus = sample.workStatus
        syncVoice(sample.voicePhase)
        sendMode = sample.hasDraft || voicePhase != nil ? .blocked : (sample.key == .working ? .followUp : .ready)
        if let voiceWarning {
            showStatus(voiceWarning, warning: true)
        } else if let phase = voicePhase {
            let description = phase == "error" ? "Voice error · check Tern" : "Voice · \(phase.capitalized)"
            showStatus(description, warning: phase == "error")
        } else if sample.hasDraft {
            showStatus("Finish your draft in Tern first.", warning: true)
        } else if unconfirmed {
            showStatus("Not confirmed. Check Tern, then edit to retry.", warning: true)
        } else if sample.key == .working {
            showStatus(sample.workStatus ?? "Thinking…")
        } else {
            showStatus(sample.workStatus ?? "Connected to Tern", connected: true)
        }
    }

    @objc private func send() {
        let text = message
        let screenshots = strip.images
        guard sendButton.isEnabled else { return }
        voiceWarning = nil
        sending = true
        sendMode = .blocked
        input.isEditable = false
        showStatus("Sending…")
        DispatchQueue.global(qos: .userInitiated).async { [weak self, tern] in
            let result = tern.send(text, screenshots: screenshots)
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.sending = false
                self.input.isEditable = true
                self.unconfirmed = result == .unconfirmed
                if result == .sent {
                    self.input.stringValue = ""
                    self.strip.clear()
                    self.showStatus("Waiting for \(self.petName)…")
                }
                if self.isVisible { self.makeFirstResponder(self.input) }
                self.onSubmit?()
            }
        }
    }

}
