import AppKit
import Foundation
import UniformTypeIdentifiers

// MARK: - Photos on the board
//
// A photo on the board is a file in a folder the app owns, named by the board
// (CANVAS_BOARD.md section 3: a file NAME, never a path, so nothing names a
// place on this Mac). It is copied in when it is added, downscaled and
// re-encoded, so what is kept is bounded whatever was dropped. It reaches the
// agent only inside the board's one picture; the words say only that it is the
// user's own photo (`board.py`).

enum BoardPhotos {
    /// Where the photos live. The app points it into its own support folder;
    /// tests leave it in a temporary one.
    static var folder = FileManager.default.temporaryDirectory
        .appendingPathComponent("athena-board-photos", isDirectory: true)
    /// The longest edge a photo is kept at, in pixels: enough for the picture
    /// the pipeline is sent (`CanvasRender.maxEdge` across the whole board).
    static let maxEdge = 1600.0
    /// How wide a new photo is on the board, in board points.
    static let width = 280.0

    private static var cache: [String: NSImage] = [:]

    /// Copy the image at *url* into the folder: its new name and its size on
    /// the board, or nil when it is not a picture that can be read.
    static func importImage(at url: URL) -> (file: String, size: CGSize)? {
        guard let image = NSImage(contentsOf: url),
              let source = image.cgImage(forProposedRect: nil, context: nil, hints: nil),
              source.width > 0, source.height > 0 else { return nil }
        let scale = min(1, maxEdge / Double(max(source.width, source.height)))
        let width = max(Int((Double(source.width) * scale).rounded()), 1)
        let height = max(Int((Double(source.height) * scale).rounded()), 1)
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
                                         bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
              let context = NSGraphicsContext(bitmapImageRep: rep) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        context.cgContext.setFillColor(CGColor(gray: 1, alpha: 1))
        context.cgContext.fill(CGRect(x: 0, y: 0, width: width, height: height))
        context.cgContext.draw(source, in: CGRect(x: 0, y: 0, width: width, height: height))
        NSGraphicsContext.restoreGraphicsState()
        guard let data = rep.representation(using: .jpeg, properties: [.compressionFactor: 0.86]) else { return nil }
        let name = UUID().uuidString + ".jpg"
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try data.write(to: folder.appendingPathComponent(name))
        } catch {
            return nil
        }
        let aspect = Double(height) / Double(width)
        return (name, CGSize(width: Self.width, height: (Self.width * aspect).rounded()))
    }

    /// The picture called *name*, read once and kept (a board is drawn on every
    /// pointer move). Nil when it is not there.
    static func image(named name: String) -> NSImage? {
        if let cached = cache[name] { return cached }
        guard !name.contains("/"), let image = NSImage(contentsOf: folder.appendingPathComponent(name)) else {
            return nil
        }
        cache[name] = image
        return image
    }

    /// Whether a file at *url* is one the board can take as a photo.
    static func isImage(_ url: URL) -> Bool {
        UTType(filenameExtension: url.pathExtension)?.conforms(to: .image) ?? false
    }
}
