import Cocoa

final class CarlyPetApp: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let resources = Bundle.main.resourceURL!
    private let defaults = UserDefaults.standard
    private let tern: Tern
    private var chat: ChatPanel?
    private var openingConversation = false
    private var visibilityShortcut: PetShortcut?
    private var snapshotShortcut: PetShortcut?
    private var chatAnchor = CGPoint.zero
    private let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let panel = CarlyPetApp.floatingPanel()
    private let bubble = CarlyPetApp.floatingPanel()
    private var pet: PetView!
    private var monitor = TurnMonitor()
    private var pollTimer: Timer?
    private var motionTimer: Timer?
    private var motion = PetMotion()
    private var home = CGPoint.zero
    private var pending: (failed: Bool, preview: String)?
    private var mode: MovementMode {
        defaults.string(forKey: "movement").flatMap(MovementMode.init(rawValue:)) ?? .wander
    }
    private var inFlight = false
    private var refreshRequested = false
    private var expiry: Timer?
    private var speechTimer: Timer?
    private var progress: String?
    private var finishedCount: Int?
    private var interimReply: (text: String, until: TimeInterval)?
    private var nextChatter = ProcessInfo.processInfo.systemUptime + 15
    private var chatter: Bool { !defaults.bool(forKey: "quietPet") }
    private var previews: Bool { defaults.bool(forKey: "showPreviews") }
    private var installingPlugin = false
    private var petName: String { defaults.string(forKey: "petName") ?? "Carly" }

    private func updateName() {
        pet.toolTip = "Click to ask \(petName) · Rub head to pat · Drag to move · Right-click for options"
        status.button?.toolTip = petName
    }
    private var scale: CGFloat {
        let value = defaults.double(forKey: "petScale")
        return value == 0 ? 2 : CGFloat(value)
    }

    init(tern: Tern = Tern()) {
        self.tern = tern
        super.init()
    }

    private static func floatingPanel() -> NSPanel {
        let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                            backing: .buffered, defer: false)
        panel.level = .floating
        panel.isOpaque = false
        panel.hasShadow = false
        panel.hidesOnDeactivate = false
        panel.backgroundColor = .clear
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.animationBehavior = .none
        return panel
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let pets = Pet.available(in: resources)
        if defaults.string(forKey: "petID") == nil {
            NSApp.activate()
            guard let choice = Welcome.choose(from: Pet.available(in: resources, folders: [])) else {
                NSApp.terminate(nil)
                return
            }
            defaults.set(choice.id, forKey: "petID")
        }
        let saved = pets.first { $0.id == defaults.string(forKey: "petID") }
        guard let sheet = saved.flatMap(SpriteSheet.init) ?? pets.lazy.compactMap(SpriteSheet.init).first else {
            let error = NSAlert()
            error.messageText = "No readable Carly Pet artwork"
            error.informativeText = "Reinstall the app to restore its built-in pets."
            error.runModal()
            NSApp.terminate(nil)
            return
        }
        pet = PetView(sheet: sheet)
        pet.onClick = { [weak self] in
            guard let self else { return }
            if self.chat?.isVisible == true { self.chat?.dismiss() } else { self.openChat() }
        }
        pet.onMove = { [weak self] in
            guard let self else { return }
            self.chatAnchor = self.panel.frame.origin
            self.positionWindows()
        }
        pet.onDrop = { [weak self] in self?.setHome() }
        updateName()
        panel.contentView = pet
        panel.acceptsMouseMovedEvents = true
        panel.setContentSize(NSSize(width: 96 * scale, height: 104 * scale))
        bubble.ignoresMouseEvents = true
        bubble.hasShadow = true

        if defaults.object(forKey: "petX") != nil {
            panel.setFrameOrigin(NSPoint(x: defaults.double(forKey: "petX"), y: defaults.double(forKey: "petY")))
        } else if let screen = NSScreen.main {
            panel.setFrameOrigin(NSPoint(x: screen.visibleFrame.maxX - panel.frame.width - 32,
                                         y: screen.visibleFrame.minY + 24))
        }
        status.button?.image = NSImage(systemSymbolName: "pawprint.fill", accessibilityDescription: "Carly Pet")
        status.menu = NSMenu()
        status.menu?.delegate = self
        pet.menu = NSMenu()
        pet.menu?.delegate = self
        visibilityShortcut = PetShortcut(.visibility) { [weak self] in self?.toggleVisibility() }
        snapshotShortcut = PetShortcut(.snapshot) { [weak self] in self?.quickSnapshot() }
        showPet()
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let chat else { return .terminateNow }
        chat.endPetVoice { sender.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showPet()
        return true
    }

    func applicationDidChangeScreenParameters(_ notification: Notification) {
        guard pet != nil else { return }
        panel.setFrameOrigin(home)
        setHome()
    }

    private func setHome() {
        stopMotion()
        placeAndSave()
        if pending != nil { deliverHere() } else { resumeMotion() }
    }

    private func placeAndSave() {
        guard let screen = panel.screen ?? NSScreen.main else { return }
        let frame = panel.frame, visible = screen.visibleFrame
        let x = min(max(frame.minX, visible.minX), visible.maxX - frame.width)
        let y = min(max(frame.minY, visible.minY), visible.maxY - frame.height)
        home = NSPoint(x: x, y: y)
        panel.setFrameOrigin(home)
        chatAnchor = home
        defaults.set(Double(x), forKey: "petX")
        defaults.set(Double(y), forKey: "petY")
        positionWindows()
    }

    private func positionWindows() {
        guard let visible = (panel.screen ?? NSScreen.main)?.visibleFrame else { return }
        if let chat, chat.isVisible { chat.place(under: panel, anchor: chatAnchor, on: visible) }
        guard let view = bubble.contentView as? BubbleView else { return }
        let x = min(max(panel.frame.midX - bubble.frame.width / 2, visible.minX + 4),
                    visible.maxX - bubble.frame.width - 4)
        let above = chat?.isVisible == true || panel.frame.maxY + bubble.frame.height <= visible.maxY
        view.above = above
        view.tip = panel.frame.midX - x
        let y = above ? min(panel.frame.maxY, visible.maxY - bubble.frame.height) : panel.frame.minY - bubble.frame.height
        bubble.setFrameOrigin(NSPoint(x: x, y: y))
    }

    private func showPet() {
        guard pollTimer == nil else { panel.orderFrontRegardless(); return }
        placeAndSave()
        panel.orderFrontRegardless()
        pet.start()
        pollTimer = Timer.scheduledTimer(timeInterval: 1.5, target: self, selector: #selector(poll),
                                         userInfo: nil, repeats: true)
        pollTimer?.tolerance = 0.25
        resumeMotion()
        poll()
    }

    @objc private func toggleVisibility() {
        guard chat?.capturing != true else { return }
        if panel.isVisible {
            chat?.dismiss()
            stopMotion()
            pending = nil
            dismiss()
            pet.stop()
            pet.show(.idle)
            panel.orderOut(nil)
            panel.setFrameOrigin(home)
            pollTimer?.invalidate()
            pollTimer = nil
            monitor = TurnMonitor()
            progress = nil
            finishedCount = nil
            interimReply = nil
        } else { showPet() }
    }

    @objc private func selectMovement(_ item: NSMenuItem) {
        guard let value = item.representedObject as? String else { return }
        defaults.set(value, forKey: "movement")
        setHome()
    }

    private var homeScreen: CGRect {
        let center = CGPoint(x: home.x + panel.frame.width / 2, y: home.y + panel.frame.height / 2)
        return (NSScreen.screens.first { $0.frame.contains(center) } ?? panel.screen ?? NSScreen.main)?.visibleFrame ?? panel.frame
    }

    private func pointer() -> (point: CGPoint, screen: CGRect) {
        let point = NSEvent.mouseLocation
        return (point, NSScreen.screens.first { $0.frame.contains(point) }?.visibleFrame ?? homeScreen)
    }

    private func stopMotion() {
        if speechTimer != nil { dismiss() }
        motionTimer?.invalidate()
        motionTimer = nil
        pet.move(.rest)
    }

    private func resumeMotion(returning: Bool = false) {
        guard panel.isVisible, chat?.isVisible != true, pending == nil, expiry == nil, pet.pose != .working else { return }
        let step = motion.resume(mode, at: ProcessInfo.processInfo.systemUptime, frame: panel.frame,
                                 home: home, screen: homeScreen, returning: returning)
        apply(step)
    }

    private func scheduleMotion(after delay: TimeInterval?) {
        let repeats = (delay ?? 1) <= 0.1
        if repeats, motionTimer?.isValid == true, motionTimer?.timeInterval == delay { return }
        motionTimer?.invalidate()
        motionTimer = nil
        guard let delay else { return }
        motionTimer = Timer.scheduledTimer(timeInterval: delay, target: self, selector: #selector(tick),
                                          userInfo: nil, repeats: repeats)
        motionTimer?.tolerance = min(0.1, delay * 0.08)
    }

    @objc private func tick() {
        if NSEvent.pressedMouseButtons != 0 || (pending == nil && pet.beingPetted) {
            scheduleMotion(after: 0.15)
            return
        }
        let step = motion.advance(at: ProcessInfo.processInfo.systemUptime, frame: panel.frame,
                                  home: home, screen: homeScreen, cursor: pointer)
        apply(step)
    }

    private func apply(_ step: PetMotion.Step) {
        pet.move(step.cue)
        if let origin = step.origin, origin != panel.frame.origin { panel.setFrameOrigin(origin) }
        scheduleMotion(after: step.delay)
        if step.arrived { deliverHere() }
        if step.cue == .sit, chatter, ProcessInfo.processInfo.systemUptime >= nextChatter {
            let lines = ["One more chapter…", "Saved you a seat.", "This stack is surprisingly comfy.",
                         "I think I left my bookmark here.", "A little reading break.", "Best view on the desktop."]
            speak(lines.randomElement()!, seconds: 4)
            nextChatter = ProcessInfo.processInfo.systemUptime + .random(in: 105...210)
        }
    }

    private func refreshChat() {
        if inFlight { refreshRequested = true } else { poll() }
    }

    @objc private func poll() {
        guard panel.isVisible, !inFlight else { return }
        if motionTimer != nil, NSEvent.pressedMouseButtons == 0,
           motion.shouldYield(frame: panel.frame, pointer: NSEvent.mouseLocation, home: home, screen: homeScreen) {
            if speechTimer != nil { dismiss() }
            tick()
        }
        if let sheet = pet.sheet.replacement(in: resources) { applyArtwork(sheet) }
        inFlight = true
        let includeChat = chat?.isVisible == true
        DispatchQueue.global(qos: .utility).async { [weak self, tern] in
            let sample = tern.observe(includeChat: includeChat)
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.inFlight = false
                if self.refreshRequested {
                    self.refreshRequested = false
                    self.poll()
                } else {
                    self.receive(sample)
                }
            }
        }
    }

    // The next queued turn can start before the poll that sees the previous reply.
    private func progressLine(_ sample: Observation?) -> String? {
        guard let sample, sample.key == .working, sample.voicePhase == nil else {
            finishedCount = nil
            interimReply = nil
            return nil
        }
        let now = ProcessInfo.processInfo.systemUptime
        let finished = sample.finishedBeforeWork
        if let finishedCount, let finished, finished.count > finishedCount {
            let preview = finished.reply.answer.prefix(240).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
            let summary = finished.reply.failed ? "A reply failed. Open chat for details." : "Reply ready. Open chat to read it."
            interimReply = (previews && !preview.isEmpty ? preview : summary, now + 15)
        }
        finishedCount = finished?.count ?? 0
        let line = sample.workStatus ?? "Working on it…"
        if let interimReply, now < interimReply.until { return line + "\n" + interimReply.text }
        interimReply = nil
        return line
    }

    func receive(_ sample: Observation?) {
        // Streaming text may change many times during a single working state.
        chat?.update(sample)
        // Losing the relay must not recall an answer already on its way.
        if sample == nil && (pending != nil || expiry != nil) { return }
        guard panel.isVisible else { return }
        let line = progressLine(sample)
        if progress != line {
            if progress != nil { dismiss() }
            progress = line
            chat?.progressAbove = line != nil
        }
        guard let change = monitor.receive(sample) else { showProgress(); return }
        // A newer turn supersedes both an in-flight delivery and a visible notice.
        stopMotion()
        pending = nil
        dismiss()
        switch change {
        case .idle:
            pet.show(.idle)
            resumeMotion(returning: true)
        case .working:
            pet.show(.working)
            showProgress()
        case let .result(failed, preview):
            if chat?.isVisible == true {
                if previews, !preview.isEmpty, panel.alphaValue > 0 {
                    notify(preview, failed: failed)
                } else {
                    pet.show(failed ? .error : .celebrate)
                }
                return
            }
            pet.show(.idle)
            pending = (failed, preview)
            guard mode != .stay else { deliverHere(); return }
            let target = pointer()
            let step = motion.deliver(at: ProcessInfo.processInfo.systemUptime, frame: panel.frame,
                                      pointer: target.point, screen: target.screen)
            apply(step)
        }
    }

    private func deliverHere() {
        guard let result = pending else { return }
        pending = nil
        let summary = result.failed ? "Something went wrong. Click to open \(petName)." : "Reply ready. Click to open \(petName)."
        notify(previews && !result.preview.isEmpty ? result.preview : summary, failed: result.failed)
    }

    private func showProgress() {
        guard let progress, panel.isVisible, panel.alphaValue > 0, !bubble.isVisible else { return }
        showBubble(progress, failed: false)
    }

    private func showBubble(_ text: String, failed: Bool) {
        let view = BubbleView(text, failed: failed, name: petName)
        bubble.setContentSize(view.frame.size)
        bubble.contentView = view
        positionWindows()
        bubble.orderFrontRegardless()
    }

    // Speech never starts a delivery, changes a pose or resets a resting timer.
    private func speak(_ text: String, seconds: TimeInterval) {
        guard expiry == nil, panel.alphaValue > 0 else { return }
        speechTimer?.invalidate()
        showBubble(text, failed: false)
        speechTimer = Timer.scheduledTimer(timeInterval: seconds, target: self, selector: #selector(dismiss),
                                           userInfo: nil, repeats: false)
    }

    private func notify(_ text: String, failed: Bool, seconds: TimeInterval = 15) {
        pet.show(failed ? .error : .celebrate)
        showBubble(text, failed: failed)
        expiry = Timer.scheduledTimer(timeInterval: seconds, target: self, selector: #selector(finishNotice),
                                      userInfo: nil, repeats: false)
    }

    @objc private func finishNotice() {
        dismiss()
        resumeMotion(returning: true)
    }

    @objc private func dismiss() {
        speechTimer?.invalidate()
        speechTimer = nil
        expiry?.invalidate()
        expiry = nil
        bubble.orderOut(nil)
        bubble.contentView = nil
    }

    @objc private func quickSnapshot() {
        guard NSApp.modalWindow == nil else { return }
        chatWindow().capture()
    }

    private func chatWindow() -> ChatPanel {
        if let chat { return chat }
        let window = ChatPanel(tern: tern, name: petName)
        chat = window
        window.onReveal = { [weak self] in self?.openChat() }
        window.onOpenConversation = { [weak self] in self?.openCarly() }
        window.onRename = { [weak self] name in
            guard let self else { return }
            self.defaults.set(name, forKey: "petName")
            self.updateName()
            if self.speechTimer != nil { self.dismiss() }
        }
        window.onLayout = { [weak self] in
            guard let self else { return }
            if self.chat?.expanded == true { self.dismiss() }
            self.positionWindows()
            self.showProgress()
        }
        window.onCapture = { [weak self] capturing in
            guard let self else { return }
            self.panel.alphaValue = (capturing || self.chat?.expanded == true) ? 0 : 1
            self.bubble.alphaValue = capturing ? 0 : 1
            if !capturing { self.showProgress() }
        }
        window.onDismiss = { [weak self] timedOut in
            guard let self else { return }
            self.panel.ignoresMouseEvents = false
            self.panel.alphaValue = 1
            self.panel.setFrameOrigin(self.chatAnchor)
            if timedOut, self.expiry != nil { self.positionWindows(); return }
            self.dismiss()
            guard self.pet.pose != .working else { self.showProgress(); return }
            self.pet.show(.idle)
            self.resumeMotion(returning: true)
        }
        window.onSubmit = { [weak self] in self?.refreshChat() }
        return window
    }

    @objc private func openChat() {
        if !panel.isVisible { showPet() }
        stopMotion()
        pending = nil
        dismiss()
        if pet.pose != .working { pet.show(.idle) }
        let window = chatWindow()
        window.showPortrait(pet.sheet)
        window.progressAbove = progress != nil
        if !window.isVisible { chatAnchor = panel.frame.origin }
        if let screen = panel.screen ?? NSScreen.main {
            window.place(under: panel, anchor: chatAnchor, on: screen.visibleFrame)
        }
        window.present()
        showProgress()
        refreshChat()
    }

    @objc private func renamePet() {
        if chat?.isVisible != true { openChat() }
        chat?.rename()
    }

    @objc private func openCarly() {
        guard !openingConversation else { return }
        openingConversation = true
        let presentation = chat?.presentationID
        DispatchQueue.global(qos: .userInitiated).async { [weak self, tern] in
            let opened = tern.openConversation()
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.openingConversation = false
                guard self.panel.isVisible, self.chat?.presentationID == presentation else { return }
                if opened {
                    self.chat?.conversationOpened()
                    if self.pending != nil || self.expiry != nil {
                        self.stopMotion()
                        self.pending = nil
                        self.finishNotice()
                    }
                    NSWorkspace.shared.runningApplications.first {
                        $0.bundleURL?.lastPathComponent == "Tern.app"
                    }?.activate(options: [])
                } else if let chat = self.chat, chat.isVisible, chat.attachedSheet == nil {
                    let alert = NSAlert()
                    alert.messageText = "Couldn’t open the Carly block"
                    alert.informativeText = "Check that Tern is running. Your draft is still here."
                    alert.beginSheetModal(for: chat)
                } else if self.pending == nil && self.expiry == nil && self.pet.pose != .working {
                    self.stopMotion()
                    self.notify("Open Tern, then try again.", failed: true, seconds: 8)
                }
            }
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        func add(_ title: String, _ action: Selector, to parent: NSMenu, checked: Bool = false) -> NSMenuItem {
            let item = parent.addItem(withTitle: title, action: action, keyEquivalent: "")
            item.target = self
            item.state = checked ? .on : .off
            return item
        }
        _ = add("Ask \(petName)…", #selector(openChat), to: menu)
        let snapshot = snapshotShortcut == nil ? "Shortcut unavailable" : "⌃."
        _ = add("Take Screenshot…    \(snapshot)", #selector(quickSnapshot), to: menu)
        _ = add("Rename…", #selector(renamePet), to: menu)
        _ = add("Open in Tern…", #selector(openCarly), to: menu)
        let plugin = add(installingPlugin ? "Installing agent alerts…" : "Install agent alerts…",
                         #selector(installAlerts), to: menu)
        menu.autoenablesItems = false
        plugin.isEnabled = !installingPlugin
        menu.addItem(.separator())
        let pets = NSMenu()
        for option in Pet.available(in: resources) {
            let item = add(option.name, #selector(selectPet(_:)), to: pets, checked: option.id == pet.sheet.pet.id)
            item.representedObject = option
        }
        pets.addItem(.separator())
        _ = add("Open Pets Folder…", #selector(openFolder), to: pets)
        menu.addItem(withTitle: "Pet", action: nil, keyEquivalent: "").submenu = pets
        let sizes = NSMenu()
        for percent in [75, 100, 125, 150, 175, 200, 225, 250, 300] {
            let item = add("\(percent)%", #selector(resize(_:)), to: sizes, checked: CGFloat(percent) == 100 * scale)
            item.tag = percent
        }
        menu.addItem(withTitle: "Size", action: nil, keyEquivalent: "").submenu = sizes
        let movement = NSMenu()
        for choice in MovementMode.allCases {
            let item = add(choice.title, #selector(selectMovement(_:)), to: movement, checked: mode == choice)
            item.representedObject = choice.rawValue
        }
        menu.addItem(withTitle: "Movement", action: nil, keyEquivalent: "").submenu = movement
        _ = add("Little chatter", #selector(toggleChatter), to: menu, checked: chatter)
        _ = add("Show reply previews", #selector(togglePreviews), to: menu, checked: previews)
        let shortcut = visibilityShortcut == nil ? "Shortcut unavailable" : "⌃⌥P"
        let action = panel.isVisible ? "Hide pet" : "Show pet"
        _ = add("\(action)    \(shortcut)", #selector(toggleVisibility), to: menu)
        menu.addItem(.separator())
        let quit = menu.addItem(withTitle: "Quit Carly Pet", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
    }

    @objc private func installAlerts() {
        guard !installingPlugin else { return }
        let alert = NSAlert()
        alert.messageText = "Install agent alerts in Tern?"
        alert.informativeText = "This optional plugin adds delegation instructions to Carly. When Carly watches an agent, its final reply can appear in your Tern chat. Existing plugins won’t be overwritten."
        alert.addButton(withTitle: "Install")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        installingPlugin = true
        let source = resources.appendingPathComponent("plugin")
        DispatchQueue.global(qos: .userInitiated).async { [self, tern] in
            let task = Process()
            task.executableURL = tern.executable
            task.arguments = ["plugin", "install", source.path]
            task.standardOutput = FileHandle.nullDevice
            task.standardError = FileHandle.nullDevice
            let success: Bool
            do {
                try task.run()
                task.waitUntilExit()
                success = task.terminationStatus == 0
            } catch { success = false }
            DispatchQueue.main.async {
                self.installingPlugin = false
                let result = NSAlert()
                result.messageText = success ? "Agent alerts installed" : "Couldn’t install agent alerts"
                result.informativeText = success ? "Look for “Watching agent” when Carly delegates a task." :
                    "Check that Tern is installed and the carly-pet plugin isn’t already installed. See Tern’s plugin list for details."
                result.runModal()
            }
        }
    }

    @objc private func selectPet(_ item: NSMenuItem) {
        guard let option = item.representedObject as? Pet else { return }
        guard let sheet = SpriteSheet(option) else {
            let alert = NSAlert()
            alert.messageText = "Could not load \(option.name)"
            alert.informativeText = "Choose an eight-column PNG or WebP pet sheet with 192 × 208 or 96 × 104 pixel frames."
            alert.runModal()
            return
        }
        applyArtwork(sheet)
        if !panel.isVisible { showPet() }
    }

    private func applyArtwork(_ sheet: SpriteSheet) {
        if defaults.string(forKey: "petID") != sheet.pet.id { defaults.set(sheet.pet.id, forKey: "petID") }
        pet.sheet = sheet
        chat?.showPortrait(sheet)
    }

    @objc private func resize(_ item: NSMenuItem) {
        let center = home.x + panel.frame.width / 2
        defaults.set(Double(item.tag) / 100, forKey: "petScale")
        panel.setContentSize(NSSize(width: 96 * scale, height: 104 * scale))
        panel.setFrameOrigin(NSPoint(x: center - panel.frame.width / 2, y: home.y))
        setHome()
    }

    @objc private func toggleChatter() {
        defaults.set(chatter, forKey: "quietPet")
        if speechTimer != nil { dismiss() }
    }

    @objc private func togglePreviews() {
        defaults.set(!previews, forKey: "showPreviews")
        if interimReply != nil {
            interimReply = nil
            progress = nil
            chat?.progressAbove = false
            dismiss()
            refreshChat()
        }
        if expiry != nil { finishNotice() }
        else if speechTimer != nil { dismiss() }
    }

    @objc private func openFolder() {
        do {
            try FileManager.default.createDirectory(at: Pet.userFolder, withIntermediateDirectories: true)
            NSWorkspace.shared.open(Pet.userFolder)
        } catch { NSApp.presentError(error) }
    }
}
