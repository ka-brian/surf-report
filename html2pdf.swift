// html2pdf <in.html> <out.pdf>
// Renders each `.page` element (816x1056 CSS px = US Letter at 96dpi) as one PDF page,
// using the system WebKit. No browser or third-party dependencies.
import Cocoa
import PDFKit
import WebKit

let args = CommandLine.arguments
guard args.count == 3 else { fputs("usage: html2pdf in.html out.pdf\n", stderr); exit(64) }
let input = URL(fileURLWithPath: args[1])
let output = URL(fileURLWithPath: args[2])
let pageW: CGFloat = 816, pageH: CGFloat = 1056

final class Renderer: NSObject, WKNavigationDelegate {
    func webView(_ web: WKWebView, didFinish navigation: WKNavigation!) {
        web.evaluateJavaScript("document.querySelectorAll('.page').length") { res, _ in
            let n = max(1, (res as? Int) ?? 1)
            web.setFrameSize(NSSize(width: pageW, height: pageH * CGFloat(n)))
            let doc = PDFDocument()
            var i = 0
            func next() {
                if i >= n {
                    exit(doc.write(to: output) ? 0 : 1)
                }
                let cfg = WKPDFConfiguration()
                cfg.rect = CGRect(x: 0, y: CGFloat(i) * pageH, width: pageW, height: pageH)
                web.createPDF(configuration: cfg) { result in
                    if case .success(let data) = result, let page = PDFDocument(data: data)?.page(at: 0) {
                        doc.insert(page, at: doc.pageCount)
                    }
                    i += 1
                    next()
                }
            }
            // let fonts/emoji settle
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { next() }
        }
    }

    func webView(_ web: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        fputs("load failed: \(error)\n", stderr); exit(1)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let web = WKWebView(frame: CGRect(x: 0, y: 0, width: pageW, height: pageH))
let renderer = Renderer()
web.navigationDelegate = renderer
web.loadFileURL(input, allowingReadAccessTo: input.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline: .now() + 60) { fputs("timeout\n", stderr); exit(2) }
app.run()
