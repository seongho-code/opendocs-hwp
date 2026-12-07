// Draws the app icon (this project's own design: a page with 가 on a green rounded square) into an .iconset folder;
// macos/build.sh turns it into AppIcon.icns with iconutil.  usage: make_icon OUT.iconset
import Cocoa

func draw(_ size: CGFloat) -> Data {
    let px = Int(size)
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let ctx = NSGraphicsContext.current!.cgContext
    let s = size / 1024

    // the rounded square of the macOS icon grid (824 of 1024, corner 185), with a soft shadow
    let body = CGRect(x: 100 * s, y: 100 * s, width: 824 * s, height: 824 * s)
    let shape = CGPath(roundedRect: body, cornerWidth: 185 * s, cornerHeight: 185 * s, transform: nil)
    ctx.saveGState()
    ctx.setShadow(offset: CGSize(width: 0, height: -10 * s), blur: 28 * s, color: NSColor(white: 0, alpha: 0.28).cgColor)
    ctx.addPath(shape)
    ctx.setFillColor(NSColor(srgbRed: 0.07, green: 0.42, blue: 0.31, alpha: 1).cgColor)
    ctx.fillPath()
    ctx.restoreGState()
    ctx.saveGState()
    ctx.addPath(shape)
    ctx.clip()
    let gradient = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: [
        NSColor(srgbRed: 0.16, green: 0.64, blue: 0.45, alpha: 1).cgColor,
        NSColor(srgbRed: 0.05, green: 0.36, blue: 0.27, alpha: 1).cgColor] as CFArray, locations: [0, 1])!
    ctx.drawLinearGradient(gradient, start: CGPoint(x: 0, y: body.maxY), end: CGPoint(x: 0, y: body.minY), options: [])
    ctx.restoreGState()

    // the page, its folded corner
    let page = CGRect(x: 292 * s, y: 196 * s, width: 440 * s, height: 600 * s)
    let fold = 112 * s
    let p = CGMutablePath()
    p.move(to: CGPoint(x: page.minX, y: page.minY))
    p.addLine(to: CGPoint(x: page.maxX, y: page.minY))
    p.addLine(to: CGPoint(x: page.maxX, y: page.maxY - fold))
    p.addLine(to: CGPoint(x: page.maxX - fold, y: page.maxY))
    p.addLine(to: CGPoint(x: page.minX, y: page.maxY))
    p.closeSubpath()
    ctx.saveGState()
    ctx.setShadow(offset: CGSize(width: 0, height: -8 * s), blur: 18 * s, color: NSColor(white: 0, alpha: 0.25).cgColor)
    ctx.addPath(p)
    ctx.setFillColor(NSColor(white: 0.99, alpha: 1).cgColor)
    ctx.fillPath()
    ctx.restoreGState()
    let corner = CGMutablePath()
    corner.move(to: CGPoint(x: page.maxX, y: page.maxY - fold))
    corner.addLine(to: CGPoint(x: page.maxX - fold, y: page.maxY - fold))
    corner.addLine(to: CGPoint(x: page.maxX - fold, y: page.maxY))
    corner.closeSubpath()
    ctx.addPath(corner)
    ctx.setFillColor(NSColor(srgbRed: 0.80, green: 0.88, blue: 0.84, alpha: 1).cgColor)
    ctx.fillPath()

    // 가, then three lines of text
    let fontSize = 250 * s
    let font = NSFont(name: "AppleSDGothicNeo-Heavy", size: fontSize) ?? NSFont.boldSystemFont(ofSize: fontSize)
    let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: NSColor(srgbRed: 0.05, green: 0.36, blue: 0.27, alpha: 1)]
    let text = NSAttributedString(string: "가", attributes: attrs)
    let ts = text.size()
    text.draw(at: CGPoint(x: page.minX + 62 * s, y: page.maxY - 70 * s - ts.height))
    ctx.setFillColor(NSColor(srgbRed: 0.62, green: 0.74, blue: 0.69, alpha: 1).cgColor)
    for (k, w) in [340.0, 300.0, 220.0].enumerated() {
        let y = page.minY + (196 - CGFloat(k) * 70) * s
        ctx.addPath(CGPath(roundedRect: CGRect(x: page.minX + 62 * s, y: y, width: CGFloat(w) * s, height: 30 * s),
                           cornerWidth: 15 * s, cornerHeight: 15 * s, transform: nil))
        ctx.fillPath()
    }
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

let out = URL(fileURLWithPath: CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "AppIcon.iconset")
try? FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
for base in [16, 32, 128, 256, 512] {
    try! draw(CGFloat(base)).write(to: out.appendingPathComponent("icon_\(base)x\(base).png"))
    try! draw(CGFloat(base * 2)).write(to: out.appendingPathComponent("icon_\(base)x\(base)@2x.png"))
}
