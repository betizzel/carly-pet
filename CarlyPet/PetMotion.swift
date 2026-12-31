import Foundation

enum MotionCue: Equatable {
    case rest, sit, walkLeft, walkRight, runLeft, runRight, look(Int)
}

enum MovementMode: String, CaseIterable {
    case wander, stay, follow

    var title: String {
        switch self {
        case .wander: return "Wander & rest"
        case .stay: return "Stay put"
        case .follow: return "Follow cursor"
        }
    }
}

/// A rest schedules one wake-up. Only travel and explicit follow mode need ticks.
struct PetMotion {
    struct Step {
        var cue: MotionCue = .rest
        var origin: CGPoint?
        var delay: TimeInterval?
        var arrived = false
    }

    private enum Event {
        case stopped, walk, sit, rise, curiosity, follow, travel(Journey)
    }
    private enum Purpose { case stroll, reply, home }
    private struct Journey {
        let from: CGPoint
        let to: CGPoint
        let purpose: Purpose
        let duration: TimeInterval
        var lastTick: TimeInterval
        var elapsed: TimeInterval = 0
    }

    private var next: Event = .stopped
    private var nextCuriosity: TimeInterval?
    private var follower = CursorFollower()

    // Keep a few lines and some room to type beside the pointer. The existing
    // observation timer can wake a seated pet without another polling timer.
    private static let margin: CGFloat = 112
    private static let lineMargin: CGFloat = 64

    func shouldYield(frame: CGRect, pointer: CGPoint, home: CGPoint, screen: @autoclosure () -> CGRect) -> Bool {
        guard case .rise = next, !frame.contains(pointer),
              frame.insetBy(dx: -Self.margin, dy: -Self.lineMargin).contains(pointer) else { return false }
        return walkBounds(frame, home, screen(), pointer) != nil
    }

    private func walkBounds(_ frame: CGRect, _ home: CGPoint, _ screen: CGRect, _ point: CGPoint)
        -> (left: CGFloat, right: CGFloat)? {
        // Leave the middle third for work. A home placed further in is
        // still reachable, but strolls from there only go outwards.
        let radius = min(320, screen.width * 0.24)
        var left = max(screen.minX, home.x - radius)
        var right = min(screen.maxX - frame.width, home.x + radius)
        if home.x + frame.width / 2 < screen.midX {
            right = min(right, max(home.x, screen.minX + screen.width / 3 - frame.width))
        } else {
            left = max(left, min(home.x, screen.maxX - screen.width / 3))
        }
        if abs(point.y - frame.midY) < frame.height / 2 + Self.lineMargin {
            if point.x < frame.midX { left = max(left, point.x + Self.margin) }
            else { right = min(right, point.x - frame.width - Self.margin) }
        }
        let canLeft = frame.minX - left >= 48, canRight = right - frame.minX >= 48
        return left <= right && (canLeft || canRight) ? (left, right) : nil
    }

    mutating func resume(_ mode: MovementMode, at now: TimeInterval, frame: CGRect,
                         home: CGPoint, screen: CGRect, returning: Bool) -> Step {
        switch mode {
        case .stay:
            next = .stopped
            return Step()
        case .follow:
            follower = CursorFollower()
            next = .follow
            return Step(delay: 0.1)
        case .wander:
            if nextCuriosity == nil { nextCuriosity = now + .random(in: 12...22) }
            if returning {
                return travel(.home, from: frame, to: home, on: screen, at: now)
            }
            next = .walk
            return Step(delay: .random(in: 3...6))
        }
    }

    // A delivery uses one snapshot of the cursor, not a moving target. Approach
    // from the nearer side, leaving a clear patch for the user's pointer.
    mutating func deliver(at now: TimeInterval, frame: CGRect, pointer: CGPoint, screen: CGRect) -> Step {
        let gap = frame.width / 2 + Self.margin
        if screen.contains(frame), abs(frame.midX - pointer.x) >= gap,
           hypot(frame.midX - pointer.x, frame.midY - pointer.y) <= gap + 10 {
            next = .stopped
            return Step(arrived: true)
        }
        let canLeft = pointer.x - gap - frame.width / 2 >= screen.minX
        let canRight = pointer.x + gap + frame.width / 2 <= screen.maxX
        let left = canLeft && (frame.midX <= pointer.x || !canRight)
        let goal = CGPoint(x: pointer.x + (left ? -gap : gap) - frame.width / 2,
                           y: pointer.y + frame.height * 0.15)
        return travel(.reply, from: frame, to: goal, on: screen, at: now)
    }

    mutating func advance(at now: TimeInterval, frame: CGRect, home: CGPoint, screen: @autoclosure () -> CGRect,
                          cursor: () -> (point: CGPoint, screen: CGRect)) -> Step {
        switch next {
        case .stopped: return Step()
        case .follow:
            let target = cursor()
            if follower.atRest(pointer: target.point, now: now) { return Step(delay: 0.1) }
            let result = follower.step(pointer: target.point, frame: frame, visible: target.screen, now: now)
            return Step(cue: result.cue, origin: result.origin, delay: follower.running ? 1.0 / 60 : 0.1)
        case .walk:
            let screen = screen()
            guard let (left, right) = walkBounds(frame, home, screen, cursor().point) else {
                return finish(.stroll, at: frame.origin)
            }
            let goLeft = frame.minX - left >= 48 && (right - frame.minX < 48 || Bool.random())
            let stride = CGFloat.random(in: 100...240)
            let x = goLeft ? max(left, frame.minX - stride) : min(right, frame.minX + stride)
            return travel(.stroll, from: frame, to: CGPoint(x: x, y: home.y), on: screen, at: now)
        case .sit:
            next = .rise
            return Step(cue: .sit, delay: .random(in: 17...32))
        case .rise:
            next = .curiosity
            return Step(delay: 0.65)
        case .curiosity:
            next = .walk
            if let due = nextCuriosity, now >= due {
                nextCuriosity = now + .random(in: 55...100)
                let target = cursor().point
                let dx = target.x - frame.midX, dy = target.y - frame.midY
                if screen().contains(target), hypot(dx, dy) > 40 {
                    return Step(cue: .look(CursorFollower.direction(dx: dx, dy: dy)), delay: 0.75)
                }
            }
            return Step(delay: .random(in: 1.5...3))
        case .travel(var trip):
            // A menu, drag or sleeping Mac must not turn the next step into a teleport.
            let elapsed = trip.elapsed + min(0.08, max(0, now - trip.lastTick))
            trip.lastTick = now
            let t = min(1, CGFloat(elapsed / trip.duration))
            let progress = t * t * (3 - 2 * t)
            let point = CGPoint(x: trip.from.x + (trip.to.x - trip.from.x) * progress,
                                y: trip.from.y + (trip.to.y - trip.from.y) * progress)
            if trip.purpose != .reply {
                let p = cursor().point
                let dx = p.x - frame.midX, dy = p.y - frame.midY
                let sx = point.x - frame.minX, sy = point.y - frame.minY
                if abs(dx - sx) < frame.width / 2 + Self.margin,
                   abs(dy - sy) < frame.height / 2 + Self.lineMargin, dx * sx + dy * sy > 0 {
                    // A blocked return retries the same step, not a new run.
                    next = trip.purpose == .home ? .travel(trip) : .walk
                    return Step(delay: 1.5)
                }
            }
            if t == 1 { return finish(trip.purpose, at: trip.to) }
            trip.elapsed = elapsed
            next = .travel(trip)
            return movement(trip, at: point)
        }
    }

    private mutating func travel(_ purpose: Purpose, from frame: CGRect, to goal: CGPoint,
                                 on screen: CGRect, at now: TimeInterval) -> Step {
        func fit(_ p: CGPoint) -> CGPoint {
            CGPoint(x: min(max(p.x, screen.minX), screen.maxX - frame.width),
                    y: min(max(p.y, screen.minY), screen.maxY - frame.height))
        }
        var start = fit(frame.origin)
        let end = fit(goal)
        if !screen.contains(CGPoint(x: frame.midX, y: frame.midY)) {
            // Cross displays at an edge, not through the dead space between them.
            start.x = end.x < screen.midX ? screen.maxX - frame.width : screen.minX
            start.y = end.y
        }
        let distance = Double(hypot(end.x - start.x, end.y - start.y))
        if distance < 8 { return finish(purpose, at: end) }
        let duration: Double
        switch purpose {
        case .reply: duration = min(1.65, max(0.42, distance / 940))
        case .home: duration = min(3, max(0.6, distance / 510))
        case .stroll: duration = max(1.2, distance / 107)
        }
        let trip = Journey(from: start, to: end, purpose: purpose, duration: duration, lastTick: now)
        next = .travel(trip)
        return movement(trip, at: start)
    }

    private func movement(_ trip: Journey, at point: CGPoint) -> Step {
        let left = trip.to.x < trip.from.x
        if trip.purpose == .stroll {
            return Step(cue: left ? .walkLeft : .walkRight, origin: point, delay: 1.0 / 30)
        }
        return Step(cue: left ? .runLeft : .runRight, origin: point, delay: 1.0 / 60)
    }

    private mutating func finish(_ purpose: Purpose, at origin: CGPoint) -> Step {
        if purpose == .reply {
            next = .stopped
            return Step(origin: origin, arrived: true)
        }
        next = .sit
        return Step(origin: origin, delay: 0.65)
    }
}
