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
        let gap = frame.width / 2 + 52
        if screen.contains(frame), hypot(frame.midX - pointer.x, frame.midY - pointer.y) <= gap + 10 {
            next = .stopped
            return Step(arrived: true)
        }
        let canLeft = pointer.x - gap - frame.width / 2 >= screen.minX
        let canRight = pointer.x + gap + frame.width / 2 <= screen.maxX
        let left = canLeft && (frame.midX <= pointer.x || !canRight)
        let goal = CGPoint(x: pointer.x + (left ? -gap : gap) - frame.width / 2,
                           y: pointer.y - frame.height * 0.65)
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
            // Keep her on the shelf where she was dragged, near her home spot.
            let screen = screen()
            let radius = min(480, screen.width * 0.36)
            let left = max(screen.minX, home.x - radius)
            let right = min(screen.maxX - frame.width, home.x + radius)
            let goLeft = frame.minX - left > 125 && (right - frame.minX < 125 || Bool.random())
            let stride = CGFloat.random(in: 140...320)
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
            trip.elapsed += min(0.08, max(0, now - trip.lastTick))
            trip.lastTick = now
            if trip.elapsed >= trip.duration { return finish(trip.purpose, at: trip.to) }
            next = .travel(trip)
            let t = CGFloat(trip.elapsed / trip.duration)
            let progress = t * t * (3 - 2 * t)
            let point = CGPoint(x: trip.from.x + (trip.to.x - trip.from.x) * progress,
                                y: trip.from.y + (trip.to.y - trip.from.y) * progress)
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
