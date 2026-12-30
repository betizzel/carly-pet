import Foundation

struct CursorFollower {
    private(set) var running = false
    private var right = true
    private var lastPointer: CGPoint?
    private var lastTick: TimeInterval = 0
    private var lookUntil: TimeInterval = 0

    func atRest(pointer: CGPoint, now: TimeInterval) -> Bool {
        !running && pointer == lastPointer && now >= lookUntil
    }

    // AppKit's Y axis points up. Atlas direction zero is up, increasing clockwise.
    static func direction(dx: CGFloat, dy: CGFloat) -> Int {
        (Int((atan2(dx, dy) * 8 / .pi).rounded()) + 16) % 16
    }

    mutating func step(pointer: CGPoint, frame: CGRect, visible: CGRect,
                       now: TimeInterval) -> (origin: CGPoint, cue: MotionCue) {
        // Time spent parked is not movement time. Begin a new chase with one frame.
        let dt = CGFloat(running ? min(1.0 / 24, max(0, now - lastTick)) : 1.0 / 60)
        lastTick = now
        if lastPointer != pointer || running { lookUntil = now + 1.6 }
        lastPointer = pointer

        let halfW = frame.width / 2, halfH = frame.height / 2
        let gap = hypot(halfW, halfH) + 26
        let limits = visible.insetBy(dx: halfW, dy: halfH)
        func clamp(_ point: CGPoint) -> CGPoint {
            CGPoint(x: min(max(point.x, limits.minX), limits.maxX),
                    y: min(max(point.y, limits.minY), limits.maxY))
        }
        let target = clamp(pointer)
        let current = CGPoint(x: frame.midX, y: frame.midY)
        var center = clamp(current)
        // On a display change, enter at the nearest edge, never on top of the pointer.
        if !visible.contains(current), hypot(center.x - target.x, center.y - target.y) < gap {
            center.x = target.x < limits.midX ? target.x + gap : target.x - gap
            center = clamp(center)
        }

        let dx = target.x - center.x, dy = target.y - center.y
        let distance = hypot(dx, dy)
        let remaining = distance - gap
        // A wider start threshold lets the user move toward the pet to click or drag it.
        running = remaining > (running ? 1 : 24)
        let cue: MotionCue
        if running {
            let speed = min(1350, max(95, remaining * 7))
            let fraction = min(remaining, speed * dt) / distance
            center.x += dx * fraction
            center.y += dy * fraction
            if abs(dx) > 3 { right = dx > 0 }
            cue = right ? .runRight : .runLeft
        } else if now < lookUntil && pointer != center {
            cue = .look(Self.direction(dx: pointer.x - center.x, dy: pointer.y - center.y))
        } else {
            cue = .rest
        }
        return (CGPoint(x: center.x - halfW, y: center.y - halfH), cue)
    }
}
