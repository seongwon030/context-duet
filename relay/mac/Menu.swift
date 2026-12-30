import AppKit

struct Snapshot: Codable, Equatable {
    let projects: [Project]

    static func read(_ path: String) -> Snapshot? {
        let fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
        guard fd >= 0 else { return nil }
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG,
              info.st_uid == getuid(), info.st_mode & 0o777 == 0o600,
              info.st_size > 0, info.st_size <= 262144 else { return nil }
        let modified = Double(info.st_mtimespec.tv_sec) + Double(info.st_mtimespec.tv_nsec) / 1e9
        let age = Date().timeIntervalSince1970 - modified
        guard (0...30).contains(age),
              let data = try? file.read(upToCount: Int(info.st_size)) else { return nil }
        return try? JSONDecoder().decode(Snapshot.self, from: data)
    }
}

struct Project: Codable, Equatable {
    let project, branch, phase, codex, claude, url: String
    let preview: Bool

    func destination(preview requested: Bool) -> URL? {
        guard !requested || preview,
              url.range(of: #"\Ahttp://127\.0\.0\.1:[1-9][0-9]{3,4}/#[A-Za-z0-9_-]{43}\z"#,
                        options: .regularExpression) != nil,
              var parts = URLComponents(string: url),
              let port = parts.port, (1024...65535).contains(port) else { return nil }
        if requested { parts.query = "preview=1" }
        return parts.url
    }

    // Credentials or preview availability may change while the menu is open.
    func currentDestination(_ path: String, preview: Bool) -> URL? {
        Snapshot.read(path)?.projects.first {
            $0.project == project && $0.branch == branch && $0.url == url
        }?.destination(preview: preview)
    }
}

@MainActor
final class MenuApp: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let state: String
    let probe: String?
    let openMenu: Bool
    let menu = NSMenu(title: "ContextDuet")
    let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private var previous: Snapshot?
    private var tracking = false
    private var lastProbe = Date.distantPast

    init(state: String, probe: String?, openMenu: Bool) {
        self.state = state
        self.probe = probe
        self.openMenu = openMenu
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        menu.autoenablesItems = false
        menu.delegate = self
        menu.minimumWidth = 228
        status.menu = menu
        status.button?.setAccessibilityLabel("ContextDuet 프로젝트")
        if #available(macOS 11, *) {
            status.button?.image = NSImage(systemSymbolName: "bubble.left.and.bubble.right",
                                          accessibilityDescription: "ContextDuet")
        }
        if status.button?.image == nil { status.button?.title = "CD" }
        refresh()
        let timer = Timer(timeInterval: 2, target: self, selector: #selector(refresh),
                          userInfo: nil, repeats: true)
        timer.tolerance = 0.3
        RunLoop.main.add(timer, forMode: .common)
        if openMenu {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                self.status.button?.performClick(nil)
            }
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) { refresh() }
    func menuWillOpen(_ menu: NSMenu) { tracking = true; diagnose() }
    func menuDidClose(_ menu: NSMenu) {
        tracking = false
        diagnose()
        DispatchQueue.main.async { self.refresh() }
    }

    @objc private func refresh() {
        let snapshot = Snapshot.read(state)
        if tracking {
            if previous != nil && snapshot == nil { menu.cancelTracking() }
            return
        }
        guard previous != snapshot || menu.items.isEmpty else {
            if Date().timeIntervalSince(lastProbe) > 12 { diagnose() }
            return
        }
        previous = snapshot
        menu.removeAllItems()
        let projects = snapshot?.projects ?? []
        let heading = projects.isEmpty ? "ContextDuet" : "ContextDuet  ·  프로젝트 \(projects.count)개"
        status.button?.toolTip = heading
        label(heading, in: menu)
        if snapshot == nil {
            label("연결을 기다리고 있어요", in: menu)
        } else if projects.isEmpty {
            label("등록한 프로젝트가 없어요", in: menu)
            label("프로젝트 폴더에서 npx context-duet setup 실행", in: menu)
        }
        for project in projects { add(project) }
        diagnose()
    }

    private func label(_ title: String, in menu: NSMenu) {
        menu.addItem(withTitle: title, action: nil, keyEquivalent: "").isEnabled = false
    }

    private func display(_ text: String) -> String {
        let clean = text.components(separatedBy: .controlCharacters).joined(separator: " ")
        guard !clean.contains("://"),
              clean.range(of: #"[A-Za-z0-9_-]{43}"#, options: .regularExpression) == nil
        else { return "…" }
        return clean.count > 40 ? String(clean.prefix(39)) + "…" : clean
    }

    private func add(_ project: Project) {
        let title = "\(display(project.project))  ·  \(display(project.phase))"
        let item = menu.addItem(withTitle: title, action: nil, keyEquivalent: "")
        if #available(macOS 11, *) {
            item.image = NSImage(systemSymbolName: "folder", accessibilityDescription: nil)
        }
        let details = NSMenu(title: title)
        details.autoenablesItems = false
        details.minimumWidth = 200
        item.submenu = details
        if !project.branch.isEmpty {
            label("브랜치  \(display(project.branch))", in: details)
            details.addItem(.separator())
        }
        label("Codex   ·   \(display(project.codex))", in: details)
        label("Claude  ·   \(display(project.claude))", in: details)
        details.addItem(.separator())
        guard project.destination(preview: false) != nil else {
            label("대화를 시작하면 대시보드를 열 수 있어요", in: details)
            return
        }
        for preview in [false, true] where !preview || project.preview {
            let action = details.addItem(withTitle: preview ? "웹 미리보기 열기" : "대시보드 열기",
                                         action: #selector(openPage(_:)), keyEquivalent: "")
            action.target = self
            action.representedObject = project
            action.tag = preview ? 1 : 0
            if #available(macOS 11, *) {
                action.image = NSImage(systemSymbolName: preview ? "safari" : "rectangle.grid.2x2",
                                       accessibilityDescription: nil)
            }
        }
    }

    @objc private func openPage(_ sender: NSMenuItem) {
        guard let project = sender.representedObject as? Project,
              let url = project.currentDestination(state, preview: sender.tag == 1),
              NSWorkspace.shared.open(url) else { NSSound.beep(); return }
    }

    // Opt-in diagnostics only. Never serialize representedObject or the snapshot.
    private func diagnose() {
        guard let probe = probe, let button = status.button, let window = button.window else { return }
        let frame = window.convertToScreen(button.convert(button.bounds, to: nil))
        let onScreen = NSScreen.screens.contains { $0.frame.contains(frame) }
        let titles = menu.items.flatMap { [$0.title] + ($0.submenu?.items.map(\.title) ?? []) }
        let result: [String: Any] = [
            "visible": status.isVisible && window.isVisible && onScreen,
            "frame": ["x": frame.minX, "y": frame.minY, "width": frame.width, "height": frame.height],
            "titles": titles.filter { !$0.isEmpty }, "open": tracking
        ]
        try? JSONSerialization.data(withJSONObject: result)
            .write(to: URL(fileURLWithPath: probe), options: .atomic)
        if onScreen { lastProbe = Date() }
    }
}

#if !MENU_TEST
let args = CommandLine.arguments
guard args.count >= 2, args[1].hasPrefix("/") else { exit(64) }
var probe: String?
if let i = args.firstIndex(of: "--probe") {
    guard i + 1 < args.count, args[i + 1].hasPrefix("/"), args[i + 1] != args[1] else { exit(64) }
    probe = args[i + 1]
    umask(0o077)
}
MainActor.assumeIsolated {
    let application = NSApplication.shared
    application.setActivationPolicy(.accessory)
    let delegate = MenuApp(state: args[1], probe: probe, openMenu: args.contains("--open-menu"))
    application.delegate = delegate
    withExtendedLifetime(delegate) { application.run() }
}
#endif
