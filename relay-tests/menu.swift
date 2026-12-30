// Compiled with Menu.swift in place of its GUI entry point.
let file = CommandLine.arguments[1]
let token = "a_-b" + String(repeating: "a", count: 39)
let base = "http://127.0.0.1:50001/"
let valid = base + "#" + token
func row(_ url: String, preview: Bool = true) -> Project {
    Project(project: "booking", branch: "main", phase: "작업 중",
            codex: "편집 중", claude: "대기", url: url, preview: preview)
}
func writeState(_ url: String, preview: Bool = true) throws {
    try JSONEncoder().encode(Snapshot(projects: [row(url, preview: preview)]))
        .write(to: URL(fileURLWithPath: file))
    chmod(file, 0o600)
}

precondition(Snapshot.read(file) == nil)
try writeState(valid)
let selected = Snapshot.read(file)!.projects[0]
precondition(selected.destination(preview: false)?.absoluteString == valid)
precondition(selected.destination(preview: true)?.absoluteString == base + "?preview=1#" + token)
precondition(row(valid, preview: false).destination(preview: true) == nil)
for invalid in ["", "file:///tmp/#", "http://localhost:5555/#", "http://127.0.0.1:65536/#",
                "http://127.0.0.1:0/#", "http://127.0.0.1:5010@evil.test/#", base + "x#",
                base + "?arg=1#", base + "#a", base + "#%"] {
    precondition(row(invalid + token).destination(preview: false) == nil)
}
precondition(row("").destination(preview: false) == nil)
precondition(row(valid + "\n").destination(preview: true) == nil)
precondition(row(String(valid.dropLast())).destination(preview: true) == nil)

// A menu may remain open while a project stops or rotates credentials.
precondition(selected.currentDestination(file, preview: true) != nil)
try writeState(valid, preview: false)
precondition(selected.currentDestination(file, preview: true) == nil)
try writeState(base + "#" + String(repeating: "z", count: 43))
precondition(selected.currentDestination(file, preview: false) == nil)
try writeState(valid)
chmod(file, 0o644)
precondition(Snapshot.read(file) == nil)
chmod(file, 0o600)
symlink(file, file + ".symlink")
precondition(Snapshot.read(file + ".symlink") == nil)
try FileManager.default.setAttributes([.modificationDate: Date(timeIntervalSinceNow: -31)],
                                      ofItemAtPath: file)
precondition(Snapshot.read(file) == nil)
try FileManager.default.removeItem(atPath: file)
precondition(selected.currentDestination(file, preview: false) == nil)
