// Draws the installer window's background: the sky, the Intuition CAD name, and an
// arrow from where the app sits to where Applications sits.
//
//   swift Installer/background.swift <clouds.jpg> <out-dir>
//
// Writes background.png (660x420) and background@2x.png (1320x840); the
// caller joins them with `tiffutil -cathidpicheck` so Finder picks the sharp
// one on a Retina display. Icon centres must match make-dmg.sh.
import AppKit

let size = CGSize(width: 660, height: 420)
let appCentre = CGPoint(x: 170, y: 250)       // Finder coordinates: y down
let applicationsCentre = CGPoint(x: 490, y: 250)
let ink = NSColor(white: 0.11, alpha: 1)

let args = CommandLine.arguments
guard args.count == 3, let sky = NSImage(contentsOfFile: args[1]) else {
    FileHandle.standardError.write(Data("usage: background.swift <clouds.jpg> <out-dir>\n".utf8))
    exit(1)
}
let outDir = URL(fileURLWithPath: args[2])

func render(scale: CGFloat) -> Data {
    let pixels = NSSize(width: size.width * scale, height: size.height * scale)
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(pixels.width), pixelsHigh: Int(pixels.height),
                               bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                               colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: size.width, height: size.height)
    NSGraphicsContext.saveGraphicsState()
    let context = NSGraphicsContext(bitmapImageRep: rep)!
    NSGraphicsContext.current = context
    let cg = context.cgContext
    // Flip to Finder's top-left coordinates.
    cg.translateBy(x: 0, y: size.height)
    cg.scaleBy(x: 1, y: -1)
    let flipped = NSGraphicsContext(cgContext: cg, flipped: true)
    NSGraphicsContext.current = flipped

    // The sky, filling the window, framed on the brightest part of the cloud.
    let skySize = sky.size
    let fill = max(size.width / skySize.width, size.height / skySize.height) * 1.08
    let drawn = CGSize(width: skySize.width * fill, height: skySize.height * fill)
    sky.draw(in: CGRect(x: (size.width - drawn.width) * 0.35, y: (size.height - drawn.height) * 0.45,
                        width: drawn.width, height: drawn.height),
             from: .zero, operation: .copy, fraction: 1, respectFlipped: true, hints: nil)

    // A white wash, heavier at the top where the words sit.
    let wash = NSGradient(colors: [NSColor.white.withAlphaComponent(0.62),
                                   NSColor.white.withAlphaComponent(0.18),
                                   NSColor.white.withAlphaComponent(0.35)])!
    wash.draw(in: CGRect(origin: .zero, size: size), angle: 90)

    // Soft pools of light under each icon, so they sit on something.
    for centre in [appCentre, applicationsCentre] {
        let glow = NSGradient(colors: [NSColor.white.withAlphaComponent(0.85), NSColor.white.withAlphaComponent(0)])!
        glow.draw(fromCenter: centre, radius: 0, toCenter: centre, radius: 105, options: [])
    }

    // The name and the one instruction.
    func draw(_ text: String, font: NSFont, color: NSColor, centreY: CGFloat, kern: CGFloat = 0) {
        let attributes: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color, .kern: kern]
        let string = NSAttributedString(string: text, attributes: attributes)
        let bounds = string.size()
        string.draw(at: CGPoint(x: (size.width - bounds.width) / 2, y: centreY - bounds.height / 2))
    }
    draw("Intuition CAD", font: .systemFont(ofSize: 34, weight: .bold), color: ink, centreY: 70, kern: -0.6)
    draw("Drag Intuition CAD into Applications to install it.", font: .systemFont(ofSize: 14, weight: .regular),
         color: NSColor(white: 0.25, alpha: 1), centreY: 108)

    // The arrow: a gentle arc from the app to Applications.
    let start = CGPoint(x: appCentre.x + 92, y: appCentre.y - 6)
    let end = CGPoint(x: applicationsCentre.x - 92, y: applicationsCentre.y - 6)
    let control2 = CGPoint(x: end.x - 50, y: end.y - 38)
    let arc = NSBezierPath()
    arc.move(to: start)
    arc.curve(to: end, controlPoint1: CGPoint(x: start.x + 50, y: start.y - 38), controlPoint2: control2)
    arc.lineWidth = 3
    arc.lineCapStyle = .round
    arc.setLineDash([0.1, 9], count: 2, phase: 0)
    ink.withAlphaComponent(0.55).setStroke()
    arc.stroke()
    // The head follows the curve's direction where it lands.
    let dx = end.x - control2.x, dy = end.y - control2.y
    let length = (dx * dx + dy * dy).squareRoot()
    let (ux, uy) = (dx / length, dy / length)
    let back = CGPoint(x: end.x - ux * 13, y: end.y - uy * 13)
    let head = NSBezierPath()
    head.move(to: CGPoint(x: back.x - uy * 8, y: back.y + ux * 8))
    head.line(to: end)
    head.line(to: CGPoint(x: back.x + uy * 8, y: back.y - ux * 8))
    head.lineWidth = 3
    head.lineCapStyle = .round
    head.lineJoinStyle = .round
    head.stroke()

    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

try render(scale: 1).write(to: outDir.appendingPathComponent("background.png"))
try render(scale: 2).write(to: outDir.appendingPathComponent("background@2x.png"))
