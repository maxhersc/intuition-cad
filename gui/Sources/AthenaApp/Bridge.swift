import Foundation
import Observation

/// The pipeline, as a child process speaking JSON Lines (see gui_bridge.py).
///
/// One long-lived `python gui_bridge.py` per app session. Commands go to its
/// stdin; events come back on its stdout, one JSON object per line; its stderr
/// is kept as the log the Pipeline Log window shows.
@Observable
final class BridgeProcess {
    enum State: Equatable {
        case stopped
        case starting
        case running
        case exited(String)
    }

    private(set) var state: State = .stopped
    private(set) var log: [String] = []
    var onEvent: (([String: Any]) -> Void)?

    private var process: Process?
    private var input: FileHandle?
    private static let maxLogLines = 3000

    func start(python: String, root: String) {
        stop()
        let script = URL(fileURLWithPath: root).appendingPathComponent("gui_bridge.py")
        guard FileManager.default.fileExists(atPath: script.path) else {
            state = .exited("There is no gui_bridge.py in \(root). Choose the project folder in Settings.")
            return
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = [script.path]
        process.currentDirectoryURL = URL(fileURLWithPath: root)
        var env = ProcessInfo.processInfo.environment
        // An app launched from the Finder gets a bare PATH; the pipeline
        // shells out to caffeinate and osascript.
        let extra = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
        env["PATH"] = (extra + [env["PATH"] ?? ""]).joined(separator: ":")
        env["PYTHONUNBUFFERED"] = "1"
        // The interpreter inside the app has its own packages. A PYTHONPATH,
        // PYTHONHOME or user site-packages on this Mac must not shadow them.
        if let resources = Bundle.main.resourcePath, python.hasPrefix(resources) {
            env["PYTHONNOUSERSITE"] = "1"
            // The app is sealed: a .pyc written into it breaks its signature.
            // `paths.py` says the same, but only after the standard library has
            // been imported, so the interpreter is told from the start.
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env.removeValue(forKey: "PYTHONPATH")
            env.removeValue(forKey: "PYTHONHOME")
        }
        process.environment = env

        let stdin = Pipe(), stdout = Pipe(), stderr = Pipe()
        process.standardInput = stdin
        process.standardOutput = stdout
        process.standardError = stderr

        let events = LineReader { [weak self] line in
            Task { @MainActor in self?.receive(line) }
        }
        let logs = LineReader { [weak self] line in
            Task { @MainActor in self?.appendLog(line) }
        }
        stdout.fileHandleForReading.readabilityHandler = { events.feed($0.availableData) }
        stderr.fileHandleForReading.readabilityHandler = { logs.feed($0.availableData) }
        process.terminationHandler = { [weak self] finished in
            let code = finished.terminationStatus
            Task { @MainActor in self?.terminated(code: code) }
        }

        do {
            try process.run()
        } catch {
            state = .exited("Couldn't start \(python): \(error.localizedDescription)")
            return
        }
        self.process = process
        self.input = stdin.fileHandleForWriting
        state = .starting
        appendLog("── started \(python) \(script.path)")
        send(["cmd": "hello"])
    }

    func stop() {
        guard let process else { return }
        self.process = nil
        try? input?.close()
        input = nil
        if process.isRunning { process.terminate() }
        state = .stopped
    }

    func send(_ command: [String: Any]) {
        guard let input,
              var data = try? JSONSerialization.data(withJSONObject: command) else { return }
        data.append(0x0A)
        do {
            try input.write(contentsOf: data)
        } catch {
            appendLog("── could not write to the pipeline: \(error.localizedDescription)")
        }
    }

    private func receive(_ line: String) {
        guard let data = line.data(using: .utf8),
              let event = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            appendLog("── not JSON on the protocol stream: \(line)")
            return
        }
        if event["kind"] as? String == "ready" { state = .running }
        onEvent?(event)
    }

    private func appendLog(_ line: String) {
        log.append(line)
        if log.count > Self.maxLogLines { log.removeFirst(log.count - Self.maxLogLines) }
    }

    private func terminated(code: Int32) {
        guard process != nil else { return }        // stopped on purpose
        process = nil
        input = nil
        let tail = log.suffix(4).joined(separator: "\n")
        state = .exited("The pipeline exited (status \(code)).\n\(tail)")
    }
}

/// Splits a byte stream into lines. Fed from a pipe's background queue.
nonisolated final class LineReader: @unchecked Sendable {
    private var buffer = Data()
    private let lock = NSLock()
    private let onLine: @Sendable (String) -> Void

    init(onLine: @escaping @Sendable (String) -> Void) {
        self.onLine = onLine
    }

    func feed(_ data: Data) {
        guard !data.isEmpty else { return }
        var lines: [String] = []
        lock.lock()
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 0x0A) {
            let chunk = buffer[buffer.startIndex..<newline]
            buffer.removeSubrange(buffer.startIndex...newline)
            if let line = String(data: chunk, encoding: .utf8), !line.isEmpty {
                lines.append(line)
            }
        }
        lock.unlock()
        for line in lines { onLine(line) }
    }
}
