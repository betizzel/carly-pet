import Cocoa

final class PetView: NSView {
    var sheet: SpriteSheet { didSet { show(pose) } }
    var onClick: (() -> Void)?
    var onMove: (() -> Void)?
    var onDrop: (() -> Void)?
    private var anchor = NSPoint.zero
    private var direction: Pose?
    private(set) var pose: Pose = .idle
    private(set) var index = 0
    private var timer: Timer?
    private var motion: MotionCue = .rest
    private var strokeX: CGFloat?
    private var strokeHigh: CGFloat = 0
    private var strokeDirection: CGFloat = 0
    private var lastStroke: TimeInterval = 0
    private var heartTimer: Timer?
    private var heartStart: TimeInterval = 0
    private static let patDuration = 0.9

    var beingPetted: Bool {
        heartTimer != nil || (strokeX != nil && ProcessInfo.processInfo.systemUptime - lastStroke < 0.5)
    }

    private var current: Pose {
        if let direction { return direction }
        guard pose == .idle else { return pose }
        switch motion {
        case .runLeft, .walkLeft: return .left
        case .runRight, .walkRight: return .right
        case .rest, .look, .sit: return .idle
        }
    }
    private var sitting: Bool { current == .idle && motion == .sit && !sheet.seated.isEmpty }
    private var frames: [NSImage] { sitting ? sheet.seated : sheet[current] }

    func move(_ cue: MotionCue) {
        guard motion != cue else { return }
        let previous = current
        let wasSeated = sitting
        motion = cue
        if previous != current || wasSeated != sitting { show(pose) }
        else if current == .idle { needsDisplay = true }
    }

    init(sheet: SpriteSheet) {
        self.sheet = sheet
        super.init(frame: NSRect(x: 0, y: 0, width: 96, height: 104))
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.activeAlways, .inVisibleRect, .mouseMoved,
                                                              .mouseEnteredAndExited], owner: self, userInfo: nil))
    }
    required init?(coder: NSCoder) { fatalError("PetView is created programmatically") }

    func show(_ newPose: Pose, frame: Int = 0) {
        pose = newPose
        index = frame
        needsDisplay = true
        if timer != nil { start() }
    }

    func start() {
        timer?.invalidate()
        let interval: TimeInterval
        if sitting {
            interval = [0.14, 2.2, 0.24, 0.38, 0.28, 1.8, 0.14, 1.5][index]
        } else if pose == .idle && direction == nil && (motion == .walkLeft || motion == .walkRight) {
            interval = 0.15
        } else {
            interval = current.duration(index)
        }
        let next = Timer(timeInterval: interval, target: self,
                         selector: #selector(advance), userInfo: nil, repeats: false)
        next.tolerance = 0.015
        RunLoop.main.add(next, forMode: .common)
        timer = next
    }

    func stop() {
        timer?.invalidate()
        timer = nil
        endPat()
    }

    private func endPat() {
        strokeX = nil
        heartTimer?.invalidate()
        heartTimer = nil
        needsDisplay = true
    }

    override func mouseExited(with event: NSEvent) { strokeX = nil }

    override func mouseMoved(with event: NSEvent) {
        let point = convert(event.locationInWindow, from: nil)
        let x = point.x / bounds.width
        guard NSEvent.pressedMouseButtons == 0, (0.16...0.84).contains(x),
              point.y >= bounds.height * 0.55 else { strokeX = nil; return }
        guard heartTimer == nil else { return }
        let now = ProcessInfo.processInfo.systemUptime
        defer { lastStroke = now }
        guard let start = strokeX, now - lastStroke < 0.5 else {
            strokeX = x
            strokeHigh = x
            strokeDirection = 0
            return
        }
        // Measure the return stroke from the turning point, not the last event.
        let dx = x - start
        if strokeDirection == 0 {
            // The pointer may start in the middle of the first sweep.
            let low = min(start, x)
            strokeHigh = max(strokeHigh, x)
            guard strokeHigh - low >= 0.12 else { strokeX = low; return }
            strokeDirection = x == strokeHigh ? 1 : -1
            strokeX = x
        } else if dx * strokeDirection > 0 {
            strokeX = x
        } else if dx * strokeDirection <= -0.12 {
            strokeX = nil
            heartStart = now
            heartTimer = Timer.scheduledTimer(timeInterval: 1.0 / 30, target: self,
                                               selector: #selector(animatePat), userInfo: nil, repeats: true)
            needsDisplay = true
        }
    }

    @objc private func animatePat() {
        if ProcessInfo.processInfo.systemUptime - heartStart >= Self.patDuration { endPat() }
        else { needsDisplay = true }
    }

    @objc private func advance() {
        index = (index + 1) % frames.count
        // The first seated frame is the transition down, not part of the loop.
        if sitting && index == 0 { index = 1 }
        if index == 0 && (current == .celebrate || current == .error) { pose = .idle }
        needsDisplay = true
        start()
    }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.clear.setFill()
        bounds.fill(using: .copy)
        NSGraphicsContext.current?.imageInterpolation = .none
        let t = heartTimer == nil ? 0 : min(1, (ProcessInfo.processInfo.systemUptime - heartStart) / Self.patDuration)
        var rect = bounds
        if heartTimer != nil { rect.size.height *= 1 - 0.055 * sin(min(1, t * 4) * .pi) }
        if current == .idle, case .look(let angle) = motion, let look = sheet.look(angle) {
            look.draw(in: rect)
        } else if current != .left, current != .right, let window, let screen = window.screen,
                  (window.frame.midX > screen.frame.midX) != sheet.facesLeft,
                  let context = NSGraphicsContext.current?.cgContext {
            // Mirror only the sprite, never the heart or a travel frame.
            context.saveGState()
            context.translateBy(x: bounds.width, y: 0)
            context.scaleBy(x: -1, y: 1)
            frames[index].draw(in: rect)
            context.restoreGState()
        } else {
            frames[index].draw(in: rect)
        }
        guard heartTimer != nil else { return }
        let pixel = max(2, (bounds.width / 48).rounded())
        let x = (bounds.width * 0.83 - 3.5 * pixel).rounded()
        let y = (bounds.height * (0.74 + 0.10 * t)).rounded()
        let alpha = min(1, (1 - t) * 4)
        func row(_ col: CGFloat, _ line: CGFloat, _ width: CGFloat) {
            NSRect(x: x + col * pixel, y: y + line * pixel, width: width * pixel, height: pixel).fill()
        }
        NSColor(srgbRed: 1, green: 0.28, blue: 0.48, alpha: alpha).setFill()
        row(1, 5, 2); row(4, 5, 2)
        row(0, 4, 7); row(0, 3, 7); row(1, 2, 5); row(2, 1, 3); row(3, 0, 1)
        NSColor.white.withAlphaComponent(alpha).setFill()
        row(1, 4, 1)
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }

    override func mouseDown(with event: NSEvent) {
        endPat()
        anchor = event.locationInWindow
    }

    override func mouseDragged(with event: NSEvent) {
        guard let window else { return }
        let dx = event.locationInWindow.x - anchor.x
        let dy = event.locationInWindow.y - anchor.y
        if direction == nil && abs(dx) + abs(dy) < 4 { return }
        let next: Pose = dx < 0 ? .left : .right
        if direction == nil || (abs(dx) > 1 && direction != next) {
            direction = next
            index = 0
            needsDisplay = true
            if timer != nil { start() }
        }
        window.setFrameOrigin(NSPoint(x: window.frame.minX + dx, y: window.frame.minY + dy))
        onMove?()
    }

    override func mouseUp(with event: NSEvent) {
        if direction == nil { onClick?(); return }
        direction = nil
        index = 0
        needsDisplay = true
        onDrop?()
    }
}

final class BubbleView: NSView {
    private let label: NSAttributedString
    private let speaker: NSAttributedString
    var above = true { didSet { if above != oldValue { needsDisplay = true } } }
    var tip: CGFloat = 0 { didSet { if tip != oldValue { needsDisplay = true } } }

    init(_ text: String, failed: Bool, name: String = "Carly") {
        let heading = NSMutableParagraphStyle()
        heading.lineBreakMode = .byTruncatingTail
        speaker = NSAttributedString(string: name, attributes: [
            .font: NSFont.systemFont(ofSize: 12, weight: .semibold),
            .foregroundColor: failed ? NSColor.systemOrange : PetTheme.ink, .paragraphStyle: heading])
        let style = NSMutableParagraphStyle()
        style.lineSpacing = 2
        let font = NSFont.systemFont(ofSize: 13)
        label = NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: PetTheme.ink,
                                                               .paragraphStyle: style])
        let measure = label.boundingRect(with: NSSize(width: 312, height: CGFloat.greatestFiniteMagnitude),
                                         options: [.usesLineFragmentOrigin, .usesFontLeading])
        let w = min(312, max(94, ceil(measure.width) + 2, ceil(speaker.size().width) + 26))
        let h = min(110, ceil(measure.height) + 2)
        super.init(frame: NSRect(x: 0, y: 0, width: w + 28, height: h + 56))
        tip = bounds.midX
    }
    required init?(coder: NSCoder) { fatalError("BubbleView is created programmatically") }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.clear.setFill()
        bounds.fill(using: .copy)
        let box = NSRect(x: 1, y: above ? 8 : 1, width: bounds.width - 2, height: bounds.height - 9)
        let shape = NSBezierPath(roundedRect: box, xRadius: 14, yRadius: 14)
        let x = min(max(tip, 20), bounds.width - 20)
        let base = above ? box.minY : box.maxY
        let tail = NSBezierPath()
        tail.move(to: NSPoint(x: x-7, y: base))
        tail.line(to: NSPoint(x: x, y: above ? 0 : bounds.height))
        tail.line(to: NSPoint(x: x+7, y: base))
        PetTheme.surface.setFill()
        PetTheme.edge.setStroke()
        shape.fill(); shape.stroke()
        tail.fill(); tail.stroke()
        PetTheme.badge(in: NSRect(x: 14, y: box.maxY - 27, width: 16, height: 16))
        speaker.draw(in: NSRect(x: 38, y: box.maxY - 28, width: box.width - 50, height: 17))
        label.draw(with: NSRect(x: 14, y: box.minY + 10, width: bounds.width - 28, height: bounds.height - 56),
                   options: [.usesLineFragmentOrigin, .usesFontLeading, .truncatesLastVisibleLine])
    }
}
