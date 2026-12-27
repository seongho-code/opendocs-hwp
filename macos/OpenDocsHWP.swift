// OpenDocs HWP: the opendocs-hwp editor as a Mac application.
//
// The app starts the editor server (python3 -m opendocs_hwp edit, the package copied into the app's Resources/python)
// as its child process and shows the page in a WKWebView. It adds what a page in a browser cannot do:
//   - files opened from the Finder (double click, 다음으로 열기, dropped on the Dock icon) open in a tab of the editor
//     (appApi.openPath), the system's recent documents (파일 > 최근 문서, the Dock menu);
//   - printing with the system print panel (js/host.js `hostPrint`; PDF from the panel's PDF button);
//   - PDF로 저장 without a panel (js/host.js `hostPdf`, PDFRenderer);
//   - the window's title bar: the document's name, its file icon, the dot of unsaved changes (js/host.js `hostState`);
//   - quitting asks when a tab has unsaved changes (tabsUi.anyDirty), and the server goes with the app;
//   - alert/confirm/prompt, <input type=file>, downloads (<a download>) and links to other sites (the default browser).
// Nothing leaves the computer: the server listens on 127.0.0.1 with a per-run token, as `opendocs-hwp edit` does.
//
// Built by macos/build.sh (swiftc, no Xcode project). The released app has its own Python (Resources/runtime); one built
// without it needs Python 3.10 or later on the computer. The app looks in the `PythonPath` default (defaults write
// <bundle id> PythonPath /path/to/python3), OPENDOCS_HWP_PYTHON, its own, then the usual places (Homebrew, python.org,
// /usr/bin).

import Cocoa
import WebKit

let appName = "OpenDocs HWP"

func log(_ text: String) {
    FileHandle.standardError.write((text + "\n").data(using: .utf8)!)
}

func jsString(_ s: String) -> String {
    let data = try! JSONSerialization.data(withJSONObject: [s])
    let array = String(data: data, encoding: .utf8)!
    return String(array.dropFirst().dropLast())
}

// MARK: - Python and the server

struct PythonFinder {
    static let candidates = [
        "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
        "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
        "/opt/homebrew/bin/python3.14", "/opt/homebrew/bin/python3.13", "/opt/homebrew/bin/python3.12",
        "/opt/homebrew/bin/python3.11", "/opt/homebrew/bin/python3.10", "/usr/bin/python3",
    ]

    /// The Python inside a released app.
    static var bundled: String? { Bundle.main.resourceURL?.appendingPathComponent("runtime/bin/python3").path }

    /// The first Python 3.10+ found, or nil.
    static func find() -> String? {
        var list: [String] = []
        if let p = UserDefaults.standard.string(forKey: "PythonPath"), !p.isEmpty { list.append(p) }
        if let p = ProcessInfo.processInfo.environment["OPENDOCS_HWP_PYTHON"], !p.isEmpty { list.append(p) }
        if let own = bundled { list.append(own) }
        list += candidates
        for path in list where FileManager.default.isExecutableFile(atPath: path) {
            if isRecent(path) { return path }
        }
        return nil
    }

    static func isRecent(_ path: String) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = ["-B", "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"]  // -B: no cache files in the app, they would break its signature
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return false }
        p.waitUntilExit()
        return p.terminationStatus == 0
    }
}

final class EditorServer {
    let process = Process()
    private var buffer = ""
    private var announced = false
    var onURL: ((URL) -> Void)?
    var onExit: ((Int32) -> Void)?
    let logURL: URL

    init(python: String, file: String?) {
        let res = Bundle.main.resourceURL!
        let logs = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/\(appName)")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        logURL = logs.appendingPathComponent("server.log")
        let caches = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Caches/\(appName)/pycache")

        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = ["-u", "-m", "opendocs_hwp", "edit", "--no-browser"] + (file.map { [$0] } ?? [])
        var env = ProcessInfo.processInfo.environment
        let pkg = res.appendingPathComponent("python").path
        env["PYTHONPATH"] = [pkg, env["PYTHONPATH"]].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ":")
        env["PYTHONPYCACHEPREFIX"] = caches.path  // never write into the app
        env["PYTHONIOENCODING"] = "utf-8"
        env["OPENDOCS_HWP_EXIT_WITH_PARENT"] = "1"  // the server goes when the app goes (also when it is killed)
        process.environment = env
        process.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser

        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        let logHandle = try? FileHandle(forWritingTo: logURL)
        process.standardError = logHandle ?? FileHandle.nullDevice
        let out = Pipe()
        process.standardOutput = out
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            guard let self = self, !data.isEmpty, let text = String(data: data, encoding: .utf8) else { return }
            logHandle?.write(data)
            self.read(text)
        }
        process.terminationHandler = { [weak self] p in
            DispatchQueue.main.async { self?.onExit?(p.terminationStatus) }
        }
    }

    // `opendocs-hwp 편집기: http://127.0.0.1:PORT/?t=TOKEN[#doc=ID]` is the first line the server prints
    private func read(_ text: String) {
        buffer += text
        guard !announced, let r = buffer.range(of: #"http://127\.0\.0\.1:\d+/\S*"#, options: .regularExpression),
              let url = URL(string: String(buffer[r])) else { return }
        announced = true
        DispatchQueue.main.async { self.onURL?(url) }
    }

    func start() throws { try process.run() }

    func stop() {
        guard process.isRunning else { return }
        process.terminate()
    }
}

// MARK: - PDF

/// PDF로 저장 without any panel and without a browser: the print pages (a whole HTML page, js/pdf.js) are loaded in a web
/// view of their own, which no window shows; each page is captured with `createPDF` and put into one PDF file at its
/// exact paper size. (NSPrintOperation cannot do that: WebKit knows no `@page` sizes, so every sheet gets one paper.)
final class PDFRenderer: NSObject, WKNavigationDelegate {
    /// Shows the print pages on the screen (their style sheet is for printing), waits for fonts and pictures, and
    /// returns [left, top, width, height in CSS pixels, width, height in points] for each page.
    static let prepare = """
        const style = [...document.querySelectorAll('style')].find(s => s.textContent.includes('@media print'));
        style.textContent = style.textContent.replace(/@media screen \\{ #print-root \\{ display: none; \\} \\}/, '')
          .replace('@media print {', '@media screen {');
        const limit = new Promise(done => setTimeout(done, 20000));
        await Promise.race([limit, Promise.all([...document.fonts].map(f => f.load().catch(() => {})))]);
        await Promise.race([limit, document.fonts.ready]);
        const urls = [...new Set([...document.querySelectorAll('#print-root image[href], #print-root img[src]')]
          .map(e => e.getAttribute('href') || e.getAttribute('src')))];
        await Promise.race([limit, Promise.all(urls.map(src => new Promise(done => {
          const img = new Image(); img.onload = img.onerror = () => done(); img.src = src;
        })))]);
        const pt = v => v.endsWith('in') ? parseFloat(v) * 72 : parseFloat(v) * 0.75;
        return [...document.querySelectorAll('#print-root > .print-page')].map(e => {
          const r = e.getBoundingClientRect();
          return [r.left + scrollX, r.top + scrollY, r.width, r.height, pt(e.style.width), pt(e.style.height)];
        });
        """

    private var web: WKWebView?
    private var done: ((Result<Data, Error>) -> Void)?
    private var timer: Timer?

    struct Failure: LocalizedError {
        let errorDescription: String?
        init(_ text: String) { errorDescription = text }
    }

    func render(html: String, base: URL?, timeout: TimeInterval = 120, done: @escaping (Result<Data, Error>) -> Void) {
        self.done = done
        let conf = WKWebViewConfiguration()
        conf.websiteDataStore = .nonPersistent()
        let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1400, height: 1400), configuration: conf)
        view.navigationDelegate = self
        web = view
        timer = Timer.scheduledTimer(withTimeInterval: timeout, repeats: false) { [weak self] _ in
            self?.finish(.failure(Failure("PDF를 만드는 데 너무 오래 걸립니다.")))
        }
        view.loadHTMLString(html, baseURL: base)
    }

    private func finish(_ result: Result<Data, Error>) {
        timer?.invalidate()
        web = nil
        let reply = done
        done = nil
        reply?(result)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { finish(.failure(error)) }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { finish(.failure(Failure("쪽을 그리는 프로세스가 끝났습니다."))) }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.callAsyncJavaScript(Self.prepare, arguments: [:], in: nil, in: .defaultClient) { [weak self] result in
            guard let self = self else { return }
            switch result {
            case .failure(let error): self.finish(.failure(error))
            case .success(let value):
                guard let rects = value as? [[Double]], !rects.isEmpty, rects.allSatisfy({ $0.count == 6 }) else {
                    self.finish(.failure(Failure("인쇄할 쪽이 없습니다.")))
                    return
                }
                webView.evaluateJavaScript("document.title") { title, _ in
                    self.capture(rects, pages: [], title: title as? String ?? "")
                }
            }
        }
    }

    private func capture(_ rects: [[Double]], pages: [Data], title: String) {
        guard let view = web else { return }
        if pages.count == rects.count {
            do { finish(.success(try Self.join(pages, rects: rects, title: title))) } catch { finish(.failure(error)) }
            return
        }
        let r = rects[pages.count]
        let conf = WKPDFConfiguration()
        conf.rect = CGRect(x: r[0], y: r[1], width: r[2], height: r[3])
        view.createPDF(configuration: conf) { [weak self] result in
            switch result {
            case .failure(let error): self?.finish(.failure(error))
            case .success(let data): self?.capture(rects, pages: pages + [data], title: title)
            }
        }
    }

    /// One PDF of the captured pages, each scaled to its paper size.
    static func join(_ pages: [Data], rects: [[Double]], title: String) throws -> Data {
        let out = NSMutableData()
        let info = [kCGPDFContextTitle as String: title, kCGPDFContextCreator as String: appName] as CFDictionary
        guard let consumer = CGDataConsumer(data: out as CFMutableData),
              let context = CGContext(consumer: consumer, mediaBox: nil, info) else { throw Failure("PDF를 만들 수 없습니다.") }
        for (data, r) in zip(pages, rects) {
            guard let provider = CGDataProvider(data: data as CFData), let document = CGPDFDocument(provider),
                  let page = document.page(at: 1) else { throw Failure("PDF를 만들 수 없습니다.") }
            let source = page.getBoxRect(.mediaBox)
            var box = CGRect(x: 0, y: 0, width: r[4], height: r[5])
            context.beginPage(mediaBox: &box)
            context.scaleBy(x: box.width / source.width, y: box.height / source.height)
            context.translateBy(x: -source.minX, y: -source.minY)
            context.clip(to: source)  // the capture draws past its rectangle (the pages next to this one)
            context.drawPDFPage(page)
            context.endPage()
        }
        context.closePDF()
        return out as Data
    }
}

// MARK: - The application

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate, WKNavigationDelegate,
                         WKUIDelegate, WKScriptMessageHandlerWithReply, WKDownloadDelegate, NSMenuItemValidation {
    var window: NSWindow!
    var web: WKWebView!
    var server: EditorServer?
    var origin: String?           // http://127.0.0.1:PORT of the running server
    var ready = false             // the page finished starting (body.ready)
    var pending: [String] = []    // files asked for before the page was ready
    var quitting = false
    var printReply: ((Any?, String?) -> Void)?
    var pdfRenderer: PDFRenderer?
    var downloadTargets: [ObjectIdentifier: URL] = [:]
    let recentMenu = NSMenu(title: "최근 문서")

    // MARK: launch

    func applicationWillFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = buildMenu()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        makeWindow()
        // the files a Finder launch asks for arrive around now: start on the next turn, the first one goes to the server
        DispatchQueue.main.async { self.startServer() }
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        // Finder and the open panel give Hangul names decomposed (NFD); the page and the server compare and show composed
        // names (NFC), as typed ones are; the file system finds the file either way
        let paths = urls.filter { $0.isFileURL }.map { $0.path.precomposedStringWithCanonicalMapping }
        if ready { paths.forEach(openInPage) } else { pending += paths }
        window?.makeKeyAndOrderFront(nil)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }

    func makeWindow() {
        let conf = WKWebViewConfiguration()
        conf.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "odhHost")
        conf.preferences.javaScriptCanOpenWindowsAutomatically = false
        conf.preferences.setValue(true, forKey: "developerExtrasEnabled")  // 웹 속성 보기 (for reporting problems)
        conf.websiteDataStore = .default()  // the editor's settings (localStorage) stay between runs
        web = WKWebView(frame: .zero, configuration: conf)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsMagnification = false
        web.setValue(false, forKey: "drawsBackground")
        if #available(macOS 13.3, *) { web.isInspectable = true }
        web.loadHTMLString(Self.waitingPage("편집기를 준비하고 있습니다…"), baseURL: nil)

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = appName
        window.appearance = NSAppearance(named: .aqua)  // the editor has light colours only: a light title bar to match
        window.minSize = NSSize(width: 720, height: 480)
        window.contentView = web
        window.delegate = self
        window.tabbingMode = .disallowed
        window.center()
        window.setFrameAutosaveName("OpenDocsHWPMain")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        web.addObserver(self, forKeyPath: "title", options: .new, context: nil)
    }

    static func waitingPage(_ message: String) -> String {
        """
        <!doctype html><meta charset="utf-8"><style>
        html,body{height:100%;margin:0;font:15px -apple-system,"Apple SD Gothic Neo",sans-serif;background:#eef0f3;color:#445}
        @media (prefers-color-scheme: dark){html,body{background:#1e1f22;color:#ccd}}
        body{display:flex;align-items:center;justify-content:center}</style><p>\(message)</p>
        """
    }

    override func observeValue(forKeyPath keyPath: String?, of object: Any?, change: [NSKeyValueChangeKey: Any]?,
                               context: UnsafeMutableRawPointer?) {
        guard keyPath == "title", let t = web.title, !t.isEmpty, ready else { return }
        // the page's title is "* name - opendocs-hwp"; the window shows the name (the dot shows the changes)
        var name = t.replacingOccurrences(of: " - opendocs-hwp", with: "")
        if name.hasPrefix("* ") { name.removeFirst(2) }
        window.title = name
    }

    func startServer() {
        guard let python = PythonFinder.find() else {
            fail("Python 3.10 이상이 필요합니다",
                 "이 앱은 컴퓨터에 설치된 Python으로 편집기를 실행합니다. Homebrew(brew install python)나 python.org에서 Python을 설치한 뒤 다시 여세요.\n\n다른 위치의 Python을 쓰려면 터미널에서:\ndefaults write \(Bundle.main.bundleIdentifier ?? "") PythonPath /경로/python3",
                 quit: true)
            return
        }
        let first = pending.isEmpty ? nil : pending.removeFirst()
        let s = EditorServer(python: python, file: first)
        s.onURL = { [weak self] url in self?.load(url) }
        s.onExit = { [weak self] status in self?.serverExited(status) }
        server = s
        do { try s.start() } catch {
            fail("편집기를 시작하지 못했습니다", "\(python): \(error.localizedDescription)", quit: true)
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { [weak self] in
            guard let self = self, self.origin == nil, !self.quitting else { return }
            self.fail("편집기가 응답하지 않습니다", "기록: \(s.logURL.path)", quit: true)
        }
    }

    func load(_ url: URL) {
        guard let host = url.host, let port = url.port else { return }
        origin = "http://\(host):\(port)"
        web.load(URLRequest(url: url))
    }

    func serverExited(_ status: Int32) {
        guard !quitting else { return }
        ready = false
        let log = server?.logURL.path ?? ""
        let alert = NSAlert()
        alert.messageText = "편집기 서버가 멈췄습니다"
        alert.informativeText = "종료 코드 \(status). 기록: \(log)\n\n저장하지 않은 내용은 다시 시작한 뒤 파일 > 자동 저장본 불러오기로 찾을 수 있습니다."
        alert.addButton(withTitle: "다시 시작")
        alert.addButton(withTitle: "끝내기")
        if alert.runModal() == .alertFirstButtonReturn {
            web.loadHTMLString(Self.waitingPage("편집기를 다시 시작하고 있습니다…"), baseURL: nil)
            startServer()
        } else {
            quitting = true
            NSApp.terminate(nil)
        }
    }

    func fail(_ title: String, _ detail: String, quit: Bool) {
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = title
        alert.informativeText = detail
        alert.runModal()
        if quit { quitting = true; NSApp.terminate(nil) }
    }

    // MARK: the page

    func whenReady() {
        guard !ready else { return }
        web.evaluateJavaScript("!!(document.body && document.body.classList.contains('ready') && window.appApi)") { [weak self] r, _ in
            guard let self = self else { return }
            if (r as? Bool) == true {
                self.ready = true
                let files = self.pending
                self.pending = []
                files.forEach(self.openInPage)
                if let t = self.web.title { self.window.title = t.replacingOccurrences(of: " - opendocs-hwp", with: "").replacingOccurrences(of: "* ", with: "") }
                self.runTestScript()
            } else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { self.whenReady() }
            }
        }
    }

    /// Tests only (tests/test_macos_app.py). ODH_TEST_SCRIPT names a JSON list of steps run once the page is ready:
    /// {"js": "body of an async function"} (its value is kept), {"keys": ["cmd+a", "cmd+c", "right", "cmd+v"]} (key
    /// events sent through the application, as typed: menus' key equivalents, then the web view), {"sleep": seconds},
    /// {"quit": true} (quits as ⌘Q does: asks about unsaved changes). The values, the window's title, edited dot and file
    /// go to ODH_TEST_OUT as JSON; with ODH_TEST_QUIT=1 the app quits afterwards without asking.
    var testSteps: [[String: Any]] = []
    var testResults: [Any] = []

    func runTestScript() {
        let env = ProcessInfo.processInfo.environment
        guard let script = env["ODH_TEST_SCRIPT"], env["ODH_TEST_OUT"] != nil,
              let data = FileManager.default.contents(atPath: script),
              let steps = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] else { return }
        testSteps = steps
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(web)
        nextTestStep()
    }

    func nextTestStep() {
        let env = ProcessInfo.processInfo.environment
        guard !testSteps.isEmpty else {
            let answer: [String: Any] = ["results": testResults, "windowTitle": window.title, "edited": window.isDocumentEdited,
                                         "representedFile": window.representedURL?.path ?? ""]
            let data = (try? JSONSerialization.data(withJSONObject: answer)) ?? Data("{}".utf8)
            try? data.write(to: URL(fileURLWithPath: env["ODH_TEST_OUT"]!))
            if env["ODH_TEST_QUIT"] == "1" { quitting = true; NSApp.terminate(nil) }
            return
        }
        let step = testSteps.removeFirst()
        if let js = step["js"] as? String {
            web.callAsyncJavaScript(js, arguments: [:], in: nil, in: .page) { result in
                switch result {
                case .success(let v): self.testResults.append(v)
                case .failure(let e): self.testResults.append(["error": (e as NSError).userInfo["WKJavaScriptExceptionMessage"] ?? e.localizedDescription])
                }
                self.nextTestStep()
            }
        } else if let keys = step["keys"] as? [String] {
            for k in keys { sendKey(k) }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { self.nextTestStep() }
        } else if let secs = step["sleep"] as? Double {
            DispatchQueue.main.asyncAfter(deadline: .now() + secs) { self.nextTestStep() }
        } else if step["quit"] != nil {
            let out = env["ODH_TEST_OUT"]!
            try? JSONSerialization.data(withJSONObject: ["results": testResults, "quitAsked": true]).write(to: URL(fileURLWithPath: out))
            NSApp.terminate(nil)
        } else {
            nextTestStep()
        }
    }

    func sendKey(_ spec: String) {
        let parts = spec.lowercased().split(separator: "+").map(String.init)
        var flags: NSEvent.ModifierFlags = []
        for m in parts.dropLast() {
            switch m { case "cmd": flags.insert(.command); case "shift": flags.insert(.shift)
            case "alt", "opt": flags.insert(.option); case "ctrl": flags.insert(.control); default: break }
        }
        let key = parts.last ?? ""
        let codes: [String: (UInt16, String)] = ["a": (0, "a"), "c": (8, "c"), "v": (9, "v"), "x": (7, "x"), "z": (6, "z"),
            "s": (1, "s"), "right": (124, String(UnicodeScalar(NSRightArrowFunctionKey)!)), "left": (123, String(UnicodeScalar(NSLeftArrowFunctionKey)!)),
            "end": (119, String(UnicodeScalar(NSEndFunctionKey)!))]
        guard let (code, chars) = codes[key] else { return }
        for type in [NSEvent.EventType.keyDown, .keyUp] {
            if let e = NSEvent.keyEvent(with: type, location: .zero, modifierFlags: flags, timestamp: ProcessInfo.processInfo.systemUptime,
                                        windowNumber: window.windowNumber, context: nil,
                                        characters: flags.contains(.shift) ? chars.uppercased() : chars,
                                        charactersIgnoringModifiers: chars, isARepeat: false, keyCode: code) {
                NSApp.sendEvent(e)
            }
        }
    }

    func openInPage(_ path: String) {
        web.evaluateJavaScript("appApi.openPath(\(jsString(path))); 0", completionHandler: nil)
    }

    func runCommand(_ id: String) {
        guard ready else { return }
        web.evaluateJavaScript("registry.run(\(jsString(id))); 0", completionHandler: nil)
    }

    // messages from js/host.js
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard let body = message.body as? [String: Any], let op = body["op"] as? String else { replyHandler(nil, "bad message"); return }
        log("host: \(op)")
        switch op {
        case "print":
            printPage(replyHandler)
        case "pdf":
            savePDF(body, replyHandler)
        case "state":
            window.isDocumentEdited = (body["dirty"] as? Bool) ?? false
            let path = (body["path"] as? String) ?? ""
            window.representedURL = path.isEmpty ? nil : URL(fileURLWithPath: path)
            replyHandler(true, nil)
        case "recent":
            if let path = body["path"] as? String, !path.isEmpty {
                NSDocumentController.shared.noteNewRecentDocumentURL(URL(fileURLWithPath: path))
            }
            replyHandler(true, nil)
        default:
            replyHandler(nil, "unknown op \(op)")
        }
    }

    // MARK: printing

    /// {op: "pdf", path, html}: answers {ok: true} or {ok: false, error}.
    func savePDF(_ body: [String: Any], _ reply: @escaping (Any?, String?) -> Void) {
        guard let path = body["path"] as? String, path.hasPrefix("/"), path.lowercased().hasSuffix(".pdf"),
              let html = body["html"] as? String, let base = origin, pdfRenderer == nil else {
            reply(["ok": false, "error": pdfRenderer == nil ? "PDF를 만들 수 없습니다." : "다른 PDF를 만들고 있습니다."], nil)
            return
        }
        let renderer = PDFRenderer()
        pdfRenderer = renderer
        renderer.render(html: html, base: URL(string: base + "/print-job")) { [weak self] result in
            self?.pdfRenderer = nil
            do {
                try result.get().write(to: URL(fileURLWithPath: path), options: .atomic)
                reply(["ok": true], nil)
            } catch {
                log("pdf: \(error)")
                reply(["ok": false, "error": error.localizedDescription], nil)
            }
        }
    }

    func printPage(_ reply: @escaping (Any?, String?) -> Void) {
        if printReply != nil { reply(false, "busy"); return }
        let info = (NSPrintInfo.shared.copy() as! NSPrintInfo)
        // the print root sets the paper and margins itself (@page)
        info.topMargin = 0; info.bottomMargin = 0; info.leftMargin = 0; info.rightMargin = 0
        info.isHorizontallyCentered = false
        info.isVerticallyCentered = false
        info.horizontalPagination = .automatic
        info.verticalPagination = .automatic
        // (tests: no panels, straight to a PDF; set on the info before the operation copies it, never a printer)
        let pdf = ProcessInfo.processInfo.environment["ODH_PRINT_TO_PDF"]
        if let pdf = pdf {
            info.jobDisposition = .save
            info.dictionary()[NSPrintInfo.AttributeKey.jobSavingURL] = URL(fileURLWithPath: pdf)
        }
        let op = web.printOperation(with: info)
        op.view?.frame = web.bounds
        op.jobTitle = window.title
        log("print: \(pdf ?? "panel"), view \(String(describing: op.view))")
        if pdf != nil {
            guard op.printInfo.jobDisposition == .save else { reply(false, "not a PDF job"); return }
            op.showsPrintPanel = false
            op.showsProgressPanel = false
        } else {
            op.showsPrintPanel = true
            op.showsProgressPanel = true
            op.printPanel.options.formUnion([.showsPaperSize, .showsOrientation, .showsScaling, .showsPreview])
        }
        printReply = reply
        op.runModal(for: window, delegate: self, didRun: #selector(printOperationDidRun(_:success:contextInfo:)), contextInfo: nil)
    }

    @objc func printOperationDidRun(_ op: NSPrintOperation, success: Bool, contextInfo: UnsafeMutableRawPointer?) {
        log("print done: \(success)")
        let reply = printReply
        printReply = nil
        reply?(success, nil)
    }

    // MARK: navigation

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if action.shouldPerformDownload { decisionHandler(.download); return }
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        let scheme = url.scheme ?? ""
        if scheme == "about" || scheme == "blob" || scheme == "data" { decisionHandler(.allow); return }
        if let o = origin, url.absoluteString.hasPrefix(o) { decisionHandler(.allow); return }
        // a link to another site: the default browser
        if ["http", "https", "mailto"].contains(scheme), action.navigationType == .linkActivated || action.targetFrame == nil {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(response.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if origin != nil, webView.url?.absoluteString.hasPrefix(origin!) == true { whenReady() }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { log("navigation: \(error)") }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        // the page's process died (memory): load it again; the server still has the open documents
        ready = false
        webView.reload()
    }

    // MARK: downloads (<a download>: 매크로·단축키 내보내기)

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.beginSheetModal(for: window) { r in
            guard r == .OK, let url = panel.url else { completionHandler(nil); return }
            try? FileManager.default.removeItem(at: url)  // the panel already asked about replacing it
            completionHandler(url)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        log("download: \(error)")
    }

    // MARK: alert, confirm, prompt, file inputs, new windows

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.addButton(withTitle: "확인")
        a.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.addButton(withTitle: "확인")
        a.addButton(withTitle: "취소")
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let a = NSAlert()
        a.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        field.stringValue = defaultText ?? ""
        a.accessoryView = field
        a.addButton(withTitle: "확인")
        a.addButton(withTitle: "취소")
        a.window.initialFirstResponder = field
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn ? field.stringValue : nil) }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.beginSheetModal(for: window) { r in completionHandler(r == .OK ? panel.urls : nil) }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, ["http", "https", "mailto"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        return nil
    }

    // MARK: quitting

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)  // one window: closing it is quitting (asks about unsaved changes there)
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if quitting || !ready { return .terminateNow }
        web.evaluateJavaScript("window.tabsUi ? tabsUi.anyDirty() : false") { [weak self] r, _ in
            guard let self = self else { return }
            guard (r as? Bool) == true else { self.quitting = true; NSApp.reply(toApplicationShouldTerminate: true); return }
            let a = NSAlert()
            a.messageText = "저장하지 않은 문서가 있습니다"
            a.informativeText = "끝내면 저장하지 않은 변경 내용을 잃습니다. 문서 탭의 ● 표시가 저장하지 않은 문서입니다."
            a.addButton(withTitle: "취소")
            a.addButton(withTitle: "저장하지 않고 끝내기")
            a.beginSheetModal(for: self.window) { r in
                let quit = r == .alertSecondButtonReturn
                if quit { self.quitting = true }
                NSApp.reply(toApplicationShouldTerminate: quit)
            }
        }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        server?.stop()
    }

    // MARK: menus

    func buildMenu() -> NSMenu {
        let main = NSMenu()
        func item(_ title: String, _ action: Selector?, _ key: String = "", _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
            i.keyEquivalentModifierMask = mods
            return i
        }
        func submenu(_ title: String, _ items: [NSMenuItem]) -> NSMenuItem {
            let top = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            let m = NSMenu(title: title)
            items.forEach(m.addItem)
            top.submenu = m
            main.addItem(top)
            return top
        }

        let services = item("서비스", nil)
        services.submenu = NSMenu(title: "서비스")
        NSApp.servicesMenu = services.submenu
        let hideOthers = item("기타 가리기", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option])
        _ = submenu(appName, [
            item("\(appName)에 관하여", #selector(showAbout)), .separator(),
            item("설정…", #selector(showPrefs), ","), .separator(),
            services, .separator(),
            item("\(appName) 가리기", #selector(NSApplication.hide(_:)), "h"), hideOthers,
            item("모두 보기", #selector(NSApplication.unhideAllApplications(_:))), .separator(),
            item("\(appName) 끝내기", #selector(NSApplication.terminate(_:)), "q"),
        ])

        // 파일: the editor's own shortcuts (⌘N, ⌘O, ⌘S, ⌘P ...) work in the page, so these items show none
        let recent = item("최근 문서", nil)
        recentMenu.delegate = self
        recent.submenu = recentMenu
        _ = submenu("파일", [
            item("새 문서", #selector(newDocument)),
            item("열기…", #selector(openDocument)),
            recent, .separator(),
            item("저장하기", #selector(saveDocument)),
            item("다른 이름으로 저장하기…", #selector(saveDocumentAs)), .separator(),
            item("인쇄…", #selector(printDocument)),
            item("PDF로 저장…", #selector(savePDFDocument)),
        ])

        // 편집: the system's editing commands, which the dialogs' text fields and the page's copy/paste events need
        _ = submenu("편집", [
            item("실행 취소", Selector(("undo:")), "z"),
            item("실행 복귀", Selector(("redo:")), "z", [.command, .shift]), .separator(),
            item("오려 두기", #selector(NSText.cut(_:)), "x"),
            item("복사하기", #selector(NSText.copy(_:)), "c"),
            item("붙이기", #selector(NSText.paste(_:)), "v"),
            item("모두 선택", #selector(NSText.selectAll(_:)), "a"),
        ])

        let fullScreen = item("전체 화면", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])
        _ = submenu("보기", [fullScreen])

        let windowMenu = submenu("윈도우", [
            item("최소화", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("확대/축소", #selector(NSWindow.performZoom(_:))),
        ])
        NSApp.windowsMenu = windowMenu.submenu

        let helpMenu = submenu("도움말", [
            item("\(appName) 정보와 고지", #selector(showAbout)),
            item("편집기 서버 기록 보기", #selector(showLog)),
        ])
        NSApp.helpMenu = helpMenu.submenu
        return main
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        guard menu === recentMenu else { return }
        menu.removeAllItems()
        let urls = NSDocumentController.shared.recentDocumentURLs
        for url in urls {
            let i = NSMenuItem(title: url.lastPathComponent, action: #selector(openRecent(_:)), keyEquivalent: "")
            i.representedObject = url
            i.image = NSWorkspace.shared.icon(forFile: url.path)
            i.image?.size = NSSize(width: 16, height: 16)
            i.toolTip = url.path
            menu.addItem(i)
        }
        if !urls.isEmpty { menu.addItem(.separator()) }
        let clear = NSMenuItem(title: "목록 지우기", action: #selector(clearRecent), keyEquivalent: "")
        clear.isEnabled = !urls.isEmpty
        menu.addItem(clear)
    }

    @objc func openRecent(_ sender: NSMenuItem) {
        if let url = sender.representedObject as? URL { application(NSApp, open: [url]) }
    }
    @objc func clearRecent() { NSDocumentController.shared.clearRecentDocuments(nil) }

    @objc func showAbout() { runCommand("help.about") }
    @objc func showPrefs() { runCommand("tools.prefs") }
    @objc func newDocument() { runCommand("file.new") }
    @objc func saveDocument() { runCommand("file.save") }
    @objc func saveDocumentAs() { runCommand("file.saveas") }
    @objc func printDocument() { runCommand("file.print") }
    @objc func savePDFDocument() { runCommand("file.pdf") }
    @objc func showLog() {
        if let url = server?.logURL { NSWorkspace.shared.open(url) }
    }

    @objc func openDocument() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.message = "열 문서를 고르세요 (HWPX, HWP, HWP 3.0, 그리고 TXT·HTML·Markdown·DOCX·ODT 가져오기)"
        panel.beginSheetModal(for: window) { r in
            guard r == .OK else { return }
            self.application(NSApp, open: panel.urls)
        }
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if [#selector(newDocument), #selector(openDocument), #selector(saveDocument), #selector(saveDocumentAs),
            #selector(printDocument), #selector(savePDFDocument), #selector(showPrefs), #selector(showAbout)].contains(item.action) { return ready }
        return true
    }
}

let app = NSApplication.shared
let env = ProcessInfo.processInfo.environment
if let page = env["ODH_PDF_HTML"], let out = env["ODH_PDF_OUT"] {
    // Tests only (tests/test_pdf_mac.py): the PDF of a print page from a file, with no window and no server, then quit.
    app.setActivationPolicy(.prohibited)
    let renderer = PDFRenderer()
    guard let html = try? String(contentsOfFile: page, encoding: .utf8) else { log("cannot read \(page)"); exit(2) }
    renderer.render(html: html, base: env["ODH_PDF_BASE"].flatMap { URL(string: $0) }) { result in
        do { try result.get().write(to: URL(fileURLWithPath: out)) } catch { log("pdf: \(error)"); exit(1) }
        exit(0)
    }
    app.run()
} else {
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.regular)
    app.run()
}
