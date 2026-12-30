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

    func stop() { timer?.invalidate(); timer = nil }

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
        if current == .idle, case .look(let angle) = motion, let look = sheet.look(angle) {
            look.draw(in: bounds)
        } else {
            frames[index].draw(in: bounds)
        }
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }

    override func mouseDown(with event: NSEvent) { anchor = event.locationInWindow }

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
        let measure = label.boundingRect(with: NSSize(width: 218, height: CGFloat.greatestFiniteMagnitude),
                                         options: [.usesLineFragmentOrigin, .usesFontLeading])
        let w = min(218, max(94, ceil(measure.width) + 2, ceil(speaker.size().width) + 26))
        let h = min(55, ceil(measure.height) + 2)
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
