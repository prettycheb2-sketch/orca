// Muse 리모컨 for macOS: a window and a menu-bar item around the web app. Built by build.sh.
import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate {
    // Tried in order: the hub on the Mac Studio, then the PC itself.
    let urls = (Bundle.main.object(forInfoDictionaryKey: "MuseURLs") as? [String] ?? []).compactMap(URL.init(string:))
    var window: NSWindow!
    var web: WKWebView!
    var status: NSStatusItem!
    let message = NSTextField(wrappingLabelWithString: "연결하는 중이에요")
    var home: URL?
    var left = Date()

    func applicationDidFinishLaunching(_ note: Notification) {
        web = WKWebView(frame: .zero)
        web.navigationDelegate = self
        web.isHidden = true
        message.alignment = .center
        message.font = .systemFont(ofSize: 16)

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 820),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Muse 리모컨"
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 360, height: 480)
        window.delegate = self
        let content = window.contentView!
        for view in [message, web] as [NSView] {
            view.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(view)
        }
        NSLayoutConstraint.activate([
            web.topAnchor.constraint(equalTo: content.topAnchor), web.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            web.leadingAnchor.constraint(equalTo: content.leadingAnchor), web.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            message.centerYAnchor.constraint(equalTo: content.centerYAnchor),
            message.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 24),
            message.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
        ])
        if !window.setFrameUsingName("main") { window.center() }
        window.setFrameAutosaveName("main")

        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        status.button?.image = NSImage(systemSymbolName: "switch.2", accessibilityDescription: "Muse 리모컨")
        let tray = NSMenu()
        tray.addItem(withTitle: "열기", action: #selector(open), keyEquivalent: "").target = self
        tray.addItem(withTitle: "완전히 닫기", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        status.menu = tray

        let bar = NSMenu(), item = NSMenuItem(), menu = NSMenu()
        menu.addItem(withTitle: "새로고침", action: #selector(connect), keyEquivalent: "r").target = self
        menu.addItem(withTitle: "창 닫기", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        menu.addItem(withTitle: "Muse 리모컨 종료", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.submenu = menu
        bar.addItem(item)
        NSApp.mainMenu = bar
        open()
        connect()
    }

    func applicationDidResignActive(_ note: Notification) { left = Date() }

    // The page stays loaded for as long as the app runs, so fetch it again after a while to pick up updates.
    func applicationDidBecomeActive(_ note: Notification) {
        if home != nil && Date().timeIntervalSince(left) > 600 { connect() }
    }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool { open(); return true }

    @objc func open() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func connect() { tryNext(urls[...]) }

    func tryNext(_ rest: ArraySlice<URL>) {
        guard let url = rest.first else { return lost() }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 4)
        request.httpMethod = "GET"
        URLSession.shared.dataTask(with: request) { _, response, _ in
            DispatchQueue.main.async {
                guard (response as? HTTPURLResponse)?.statusCode == 200 else { return self.tryNext(rest.dropFirst()) }
                self.home = url
                self.web.load(URLRequest(url: url))
            }
        }.resume()
    }

    func lost() {
        web.isHidden = true
        message.stringValue = "연결할 수 없어요.\nTailscale이 켜져 있는지 확인해 주세요.\n5초마다 다시 시도해요."
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { [weak self] in
            if self?.web.isHidden == true { self?.connect() }
        }
    }

    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) { web.isHidden = false }
    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { lost() }
    func webViewWebContentProcessDidTerminate(_ view: WKWebView) { connect() }
    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        decisionHandler(url?.host == home?.host && url?.port == home?.port ? .allow : .cancel)
    }
}

// Another copy of the app, even from a different folder: show that one instead.
if let id = Bundle.main.bundleIdentifier,
   let other = NSRunningApplication.runningApplications(withBundleIdentifier: id).first(where: { $0 != .current }) {
    other.activate(options: [.activateAllWindows])
    exit(0)
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
