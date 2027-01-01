import Foundation

enum Activity: Equatable {
    case idle, working
    case result(failed: Bool, preview: String)
}

struct Observation {
    enum Key: Equatable {
        case idle, working, completed(Int)
    }
    struct Exchange: Equatable {
        let question: String
        let answer: String
        let failed: Bool

        init(_ turn: [String: Any]) {
            question = turn["asked"] as? String ?? ""
            let error = turn["error"] as? String ?? ""
            failed = !error.isEmpty
            answer = failed ? error : turn["answer"] as? String ?? ""
        }
    }

    let key: Key
    let turnIdentity: Int?
    let activity: Activity
    let hasDraft: Bool
    let isOpen: Bool
    let voicePhase: String?
    let conversation: [Exchange]?
    let watches: [Int]
    let workStatus: String?
    let finishedBeforeWork: (count: Int, reply: Exchange)?

    init?(_ data: Data, includeChat: Bool = false) {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              root["ok"] as? Bool == true,
              let carly = root["carly"] as? [String: Any] else { return nil }
        let turns = carly["turns"] as? [[String: Any]] ?? []
        isOpen = carly["open"] as? Bool == true
        // Tern emits null when off; a live session may not have a phase yet.
        voicePhase = (carly["voice"] as? [String: Any]).map {
            let phase = $0["phase"] as? String ?? ""
            return phase.isEmpty ? "connecting" : phase
        }
        hasDraft = !(carly["field"] as? String ?? "").isEmpty || !(carly["attachments"] as? [Any] ?? []).isEmpty
        conversation = includeChat ? turns.suffix(30).compactMap {
            $0["past"] as? Bool == true ? nil : Exchange($0)
        } : nil
        let tasks = carly["tasks"] as? [[String: Any]] ?? []
        watches = tasks.compactMap { task in
            guard task["on"] as? String == "agent_finished",
                  task["paused"] as? Bool == false,
                  let pane = task["pane"] as? Int,
                  task["title"] as? String == "Carly Pet · Agent #\(pane)",
                  let author = task["by"] as? String,
                  author == "carly" || author == "plugin:carly-pet" else { return nil }
            return pane
        }
        let turn = turns.last
        turnIdentity = turn.map {
            var id = Hasher()
            id.combine(turns.count)
            id.combine($0["asked"] as? String ?? "")
            return id.finalize()
        }
        let done = turn?["done"] as? Bool == true
        let working = !done && (carly["phase"] as? String == "thinking" || turn?["started"] as? Bool == true)
        if working {
            // Tern appends queued questions after the turn whose steps are streaming.
            let pending = turns.suffix(from: turns.lastIndex { $0["done"] as? Bool == true }.map { $0 + 1 } ?? 0)
            let active = pending.first
            let queued = max(0, pending.count - (active?["started"] as? Bool == false ? 0 : 1))
            let finished = turns.prefix(upTo: pending.startIndex)
            if let last = finished.last, last["past"] as? Bool != true {
                finishedBeforeWork = (finished.count, Exchange(last))
            } else {
                finishedBeforeWork = nil
            }
            var line = "Working on it…"
            if let steps = active?["steps"] as? [[String: Any]], !steps.isEmpty {
                let count = steps.lazy.filter { $0["state"] as? String == "done" }.count
                line += " (\(count)/\(steps.count) steps done)"
            }
            workStatus = queued > 0 ? "\(line) · \(queued) queued" : line
        } else {
            finishedBeforeWork = nil
            if !watches.isEmpty {
                workStatus = watches.count == 1 ? "Watching agent #\(watches[0])" : "Watching \(watches.count) agents"
            } else {
                workStatus = done && turn?["past"] as? Bool != true ? "Turn ended · No agent watch" : nil
            }
        }
        if working {
            key = .working
            activity = .working
        } else if done, let turn, turn["past"] as? Bool != true {
            let reply = Exchange(turn)
            // No stable turn ID is exposed. Counts can reset, and two requests
            // can have the same answer. Keep only a process-local fingerprint.
            var id = Hasher()
            id.combine(turnIdentity)
            id.combine(reply.failed)
            id.combine(reply.answer)
            key = .completed(id.finalize())
            let preview = reply.answer.prefix(240).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
            activity = .result(failed: reply.failed, preview: preview)
        } else {
            key = .idle
            activity = .idle
        }
    }
}

struct TurnMonitor {
    private var last: Observation.Key?
    private var workingTurn: Int?

    mutating func receive(_ sample: Observation?) -> Activity? {
        let previous = last
        last = sample?.key
        guard let sample else { return previous == nil ? nil : .idle }
        let resumed = workingTurn != nil && workingTurn == sample.turnIdentity
        workingTurn = sample.key == .working ? sample.turnIdentity : nil
        guard previous != last else { return nil }
        // On reconnect only notify for the turn we saw in progress.
        if previous == nil, !resumed, case .completed = sample.key { return .idle }
        return sample.activity
    }
}

struct Tern {
    let executable: URL
    private let socket: URL
    private let route: [String]

    init(home: URL = FileManager.default.homeDirectoryForCurrentUser, controlSocket: URL? = nil) {
        let local = home.appendingPathComponent("Applications/Tern.app/Contents/MacOS/tern")
        executable = FileManager.default.isExecutableFile(atPath: local.path)
            ? local : URL(fileURLWithPath: "/Applications/Tern.app/Contents/MacOS/tern")
        socket = controlSocket ?? home.appendingPathComponent("Library/Application Support/Tern/daemon.sock")
        route = controlSocket.map { ["--control", $0.path] } ?? []
    }

    // Runs only on a worker queue. Drain stdout while the child is running:
    // a window's state can be much bigger than the pipe buffer.
    private func control(_ args: [String], input: Data? = nil) -> Data? {
        guard FileManager.default.fileExists(atPath: socket.path) else { return nil }
        let process = Process()
        process.executableURL = executable
        process.arguments = ["ctl"] + route + args
        process.environment = ["HOME": FileManager.default.homeDirectoryForCurrentUser.path,
                               "PATH": "/usr/bin:/bin", "TERN_PANE_SOCKET": socket.path,
                               "TERN_WINDOW_SOCKET": ""]
        let output = Pipe()
        let stdin = input.map { _ in Pipe() }
        process.standardInput = stdin
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        do { try process.run() } catch { return nil }
        let deadline = DispatchWorkItem { if process.isRunning { process.terminate() } }
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 5, execute: deadline)
        defer { deadline.cancel() }
        if let input, let writer = stdin?.fileHandleForWriting {
            // A disappearing Tern must not take the companion down with SIGPIPE.
            _ = fcntl(writer.fileDescriptor, F_SETNOSIGPIPE, 1)
            defer { try? writer.close() }
            do { try writer.write(contentsOf: input) } catch { return nil }
        }
        let data = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return process.terminationStatus == 0 ? data : nil
    }

    func observe(includeChat: Bool = false) -> Observation? {
        control(["state"]).flatMap { Observation($0, includeChat: includeChat) }
    }

    private func accepted(_ data: Data?) -> Bool {
        guard let data, let result = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
        return result["ok"] as? Bool == true
    }

    func openCarly() -> Bool { accepted(control(["carly", "open"])) }

    func openConversation() -> Bool {
        // The block shares Carly's history but has its own draft. Never start a new conversation.
        func focusedPane() -> Int? {
            guard let data = control(["state"]),
                  let state = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let pane = state["focused"] as? [String: Any] else { return nil }
            return pane["id"] as? Int
        }
        guard let pane = focusedPane(), let data = control(["tree", ".tn-cy-block .cb-editor"]),
              let result = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              result["ok"] as? Bool == true, let count = result["count"] as? Int,
              focusedPane() == pane else { return false }
        if count == 0, !accepted(control(["plugins", "run", "new_carly_block"])) { return false }
        return accepted(control(["click", "\".tn-cy-block .cb-input\""]))
    }

    // Only touched on the serial voice queue. Don't claim an existing Tern
    // session, even if it began while our Start was queued.
    final class VoiceSession {
        private var startedHere = false

        func ended() { startedHere = false }

        func endIfOwned(in tern: Tern) -> Bool {
            !startedHere || set(active: false, in: tern)
        }

        func set(active: Bool, in tern: Tern) -> Bool {
            guard let state = tern.observe() else { return false }
            if state.voicePhase == nil { ended() }
            if (state.voicePhase != nil) == active { return true }
            if active {
                guard !state.hasDraft, state.key != .working, state.isOpen || tern.openCarly(),
                      tern.accepted(tern.control(["click", "\"#carly:not(.live) .cy-mic\""])) else { return false }
                startedHere = true
            } else {
                // The scenario command "voice off" only resets Tern's view.
                guard tern.accepted(tern.control(["click", "\"#carly.live .cy-sphere\""])) else { return false }
            }
            guard let after = tern.observe() else { return false }
            if after.voicePhase == nil { ended() }
            return (after.voicePhase != nil) == active
        }
    }

    enum Submission { case sent, offline, draft, busy, unconfirmed }

    func send(_ message: String, screenshots: [Data] = []) -> Submission {
        // Submitting also clears Tern's own composer, including any attachments.
        guard let state = observe() else { return .offline }
        guard !state.hasDraft else { return .draft }
        // Only the text queue accepts follow-ups while the native editor is disabled.
        guard state.voicePhase == nil, screenshots.isEmpty || state.key != .working else { return .busy }

        // Keep text out of argv. Each quoted argument stays on one scenario line.
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        let text = message.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
        func quote(_ value: String) throws -> String {
            String(decoding: try encoder.encode(value), as: UTF8.self)
        }
        func submit(_ script: String) -> Bool {
            guard let response = control(["--file", "/dev/stdin"], input: Data(script.utf8)) else { return false }
            var sawReply = false
            for line in response.split(separator: 10) where line.starts(with: [60, 32]) {
                guard accepted(line.dropFirst(2)) else { return false }
                sawReply = true
            }
            return sawReply
        }
        do {
            if screenshots.isEmpty {
                return try submit("carly queue \(quote(text))\n") ? .sent : .unconfirmed
            }
            // Queue replaces the composer. Use Tern's native attachment chips
            // and submit only in its focused Carly editor, on one connection.
            let fm = FileManager.default
            let folder = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            try fm.createDirectory(at: folder, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
            defer { try? fm.removeItem(at: folder) }
            var script = text.isEmpty ? "" : try "carly paste text \(quote(text))\n"
            for (index, png) in screenshots.enumerated() {
                let file = folder.appendingPathComponent("Screenshot-\(index + 1).png")
                try png.write(to: file)
                script += try "carly paste file \(quote(file.path))\n"
            }
            script += "expect-node \".cy-input:focus\"\nkey Enter\n"
            if !state.isOpen { script += "carly close\n" }
            guard submit(script), let after = observe(includeChat: true), !after.hasDraft,
                  let question = after.conversation?.last?.question,
                  question.hasSuffix("#\(screenshots.count)") else { return .unconfirmed }
            return .sent
        } catch { return .unconfirmed }
    }
}
