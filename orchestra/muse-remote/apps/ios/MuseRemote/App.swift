// Muse 리모컨 for iPhone and iPad: the web app from the hub, full screen.
import SwiftUI
import WebKit

@main
struct MuseRemoteApp: App {
    @StateObject private var page = Page()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            ZStack {
                Color("Paper").ignoresSafeArea()
                if page.lost {
                    VStack(spacing: 16) {
                        Text("연결할 수 없어요").font(.title2.bold())
                        Text("Tailscale 앱이 켜져 있는지 확인해 주세요.").foregroundStyle(.secondary)
                        Button("다시 연결", action: page.connect).buttonStyle(.borderedProminent)
                    }.padding()
                } else {
                    WebPage(view: page.view).ignoresSafeArea()
                }
            }
            .onChange(of: phase) { if $0 == .active && page.lost { page.connect() } }
        }
    }
}

final class Page: NSObject, ObservableObject, WKNavigationDelegate {
    @Published var lost = false
    let view = WKWebView()
    private let home = (Bundle.main.object(forInfoDictionaryKey: "MuseURL") as? String).flatMap(URL.init(string:))

    override init() {
        super.init()
        view.navigationDelegate = self
        view.isOpaque = false
        view.scrollView.contentInsetAdjustmentBehavior = .never
        connect()
    }

    func connect() {
        guard let home else { lost = true; return }
        lost = false
        view.load(URLRequest(url: home, timeoutInterval: 8))
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { lost = true }
    func webViewWebContentProcessDidTerminate(_ view: WKWebView) { connect() }
    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        decisionHandler(url?.host == home?.host && url?.port == home?.port ? .allow : .cancel)
    }
}

struct WebPage: UIViewRepresentable {
    let view: WKWebView
    func makeUIView(context: Context) -> WKWebView { view }
    func updateUIView(_ view: WKWebView, context: Context) {}
}
