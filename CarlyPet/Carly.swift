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
    let activity: Activity
    let hasDraft: Bool
    let isOpen: Bool
    let voicePhase: String?
    let conversation: [Exchange]?
    let watches: [Int]
    let workStatus: String?

    init?(_ data: Data, includeChat: Bool = false) {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let carly = root["carly"] as? [String: Any] else { return nil }
        let turns = carly["turns"] as? [[String: Any]] ?? []
        isOpen = carly["open"] as? Bool == true
        voicePhase = (carly["voice"] as? [String: Any])?["phase"] as? String
        hasDraft = !(carly["field"] as? String ?? "").isEmpty || !(carly["attachments"] as? [Any] ?? []).isEmpty
        conversation = includeChat ? turns.suffix(8).compactMap {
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
        let done = turn?["done"] as? Bool == true
        if !watches.isEmpty {
            workStatus = watches.count == 1 ? "Watching agent #\(watches[0])" : "Watching \(watches.count) agents"
        } else if done && turn?["past"] as? Bool != true {
            workStatus = "Turn ended · No agent watch"
        } else if let steps = turn?["steps"] as? [[String: Any]], !steps.isEmpty {
            let count = steps.filter { $0["state"] as? String == "done" }.count
            workStatus = "Working · \(count) of \(steps.count) steps complete"
        } else {
            workStatus = nil
        }
        if !done && (carly["phase"] as? String == "thinking" || turn?["started"] as? Bool == true) {
            key = .working
            activity = .working
        } else if done, let turn, turn["past"] as? Bool != true {
            let reply = Exchange(turn)
            // No stable turn ID is exposed. Counts can reset, and two requests
            // can have the same answer. Keep only a process-local fingerprint.
            var id = Hasher()
            id.combine(turns.count)
            id.combine(reply.question)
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

    mutating func receive(_ sample: Observation?) -> Activity? {
        let previous = last
        last = sample?.key
        guard previous != last else { return nil }
        guard let sample else { return .idle }
        // The first read after launch or reconnection is a baseline, not a notification.
        if previous == nil, case .completed = sample.key { return .idle }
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

    // Tern owns the audio session, microphone consent and voice model. Target
    // opposite states explicitly: a stale Stop must never turn the mic on.
    func setVoice(active: Bool) -> Bool {
        guard let state = observe() else { return false }
        if (state.voicePhase != nil) == active { return true }
        if active && (state.hasDraft || state.key == .working) { return false }
        guard state.isOpen || openCarly() else { return false }
        let target = active ? "#carly:not(.live) .cy-mic" : "#carly.live .cy-sphere"
        guard accepted(control(["click", "\"\(target)\""])), let after = observe() else { return false }
        return (after.voicePhase != nil) == active
    }

    enum Submission { case sent, offline, draft, busy, unconfirmed }

    func send(_ message: String, screenshots: [Data] = []) -> Submission {
        // Submitting also clears Tern's own composer, including any attachments.
        guard let state = observe() else { return .offline }
        guard !state.hasDraft else { return .draft }
        guard state.key != .working, state.voicePhase == nil else { return .busy }

        // Keep text out of argv. Each quoted argument stays on one scenario line.
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        let text = message.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
        func quote(_ value: String) throws -> String {
            String(decoding: try encoder.encode(value), as: UTF8.self)
        }
        func submit(_ script: String) -> Bool {
            guard let response = control(["--file", "/dev/stdin"], input: Data(script.utf8)),
                  let line = response.split(separator: 10).last, line.starts(with: [60, 32]) else { return false }
            return accepted(line.dropFirst(2))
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
