import AppKit
import ImageIO
import SwiftUI

// The small preview beside the @ list: what the highlighted entry looks like,
// so a file, a picture or a part can be told apart without picking it first.
//
// Loading is split from drawing. `MentionPreviewLoader` turns a mention into
// `MentionPreviewContent` and is tested on real files; the view only draws
// what it is handed and asks for it again when the highlight moves.

enum MentionPreviewContent {
    /// A picture, or a part drawn on its own.
    case image(NSImage)
    /// The start of a text file.
    case text(String)
    /// The names in a folder.
    case listing([String])
    /// A line or two about something that cannot be drawn: a STEP file, a
    /// part on a CAD that makes no mesh, a file that has gone.
    case info(String)
}

enum MentionPreviewLoader {
    /// Lines and characters of a text file shown. A preview, not the file.
    nonisolated static let textLines = 12
    nonisolated static let textChars = 600
    nonisolated static let folderEntries = 12
    /// Longest side, in pixels, a picture is decoded to.
    nonisolated static let thumbnailSide = 360
    /// A text file bigger than this is not opened to be previewed.
    nonisolated static let textBytes = 200_000

    /// The preview of a file or folder in *root*. Never throws and never
    /// leaves the project: a path that resolves outside it is shown as gone,
    /// for the reason `mentions.py` gives.
    nonisolated static func load(_ mention: Mention, root: URL?, photo: String? = nil) -> MentionPreviewContent {
        guard mention.kind != .part else { return .info("") }
        // The reference photo is named by its file name only; the path is the
        // attached photo's, wherever on the disk the user took it from.
        // A marked render already sent is the picture that went with the message.
        if mention.kind == .photo || mention.kind == .marked {
            guard let photo, FileManager.default.fileExists(atPath: photo) else {
                return .info("This photo is not attached any more.")
            }
            if let image = thumbnail(URL(fileURLWithPath: photo)) { return .image(image) }
            return .info("A picture that could not be read.")
        }
        guard let root else { return .info("This design has no project folder.") }
        let base = root.resolvingSymlinksInPath()
        let url = base.appendingPathComponent(mention.name).resolvingSymlinksInPath()
        guard url.path.hasPrefix(base.path + "/"),
              FileManager.default.fileExists(atPath: url.path) else {
            return .info("This is not in the project folder any more.")
        }
        if mention.kind == .folder { return folder(url) }
        return file(url)
    }

    nonisolated static func folder(_ url: URL) -> MentionPreviewContent {
        let names = ((try? FileManager.default.contentsOfDirectory(atPath: url.path)) ?? [])
            .filter { !$0.hasPrefix(".") }
            .sorted { $0.localizedStandardCompare($1) == .orderedAscending }
        if names.isEmpty { return .info("Empty folder.") }
        var shown = names.prefix(folderEntries).map { name -> String in
            var isDirectory: ObjCBool = false
            FileManager.default.fileExists(atPath: url.appendingPathComponent(name).path, isDirectory: &isDirectory)
            return isDirectory.boolValue ? name + "/" : name
        }
        if names.count > folderEntries { shown.append("… and \(names.count - folderEntries) more") }
        return .listing(shown)
    }

    nonisolated static func file(_ url: URL) -> MentionPreviewContent {
        let suffix = url.pathExtension.lowercased()
        let size = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
        let weight = ByteCountFormatter.string(fromByteCount: Int64(size), countStyle: .file)
        if ["png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "tiff"].contains(suffix) {
            if let image = thumbnail(url) { return .image(image) }
            return .info("A picture that could not be read. \(weight)")
        }
        if Mention.fileSymbol(url.lastPathComponent) == "cube.transparent" {
            return .info("\(suffix.uppercased()) file · \(weight)\nIts name is passed on; its contents are not read.")
        }
        if size <= textBytes, let handle = try? FileHandle(forReadingFrom: url),
           let data = try? handle.read(upToCount: 4_000), !data.contains(0),
           let text = String(data: data, encoding: .utf8) ?? String(data: data.dropLast(), encoding: .utf8) {
            let lines = text.split(separator: "\n", omittingEmptySubsequences: false).prefix(textLines)
            var shown = lines.joined(separator: "\n")
            if shown.count > textChars { shown = String(shown.prefix(textChars)) }
            return .text(shown)
        }
        return .info("\(suffix.isEmpty ? "File" : suffix.uppercased() + " file") · \(weight)\nNot readable as text.")
    }

    /// The picture, decoded no larger than the preview needs. A phone photo is
    /// tens of megapixels and would stall the list if opened whole.
    nonisolated static func thumbnail(_ url: URL) -> NSImage? {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: thumbnailSide,
        ]
        guard let cg = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
        return NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
    }

    /// The named body of a mesh file, drawn alone from the review angle.
    /// Nil when the file has no body of that name.
    static func partImage(named name: String, meshPath: String, side: CGFloat = 360) -> NSImage? {
        guard let bodies = PartMesh.load(path: meshPath) else { return nil }
        let alone = bodies.filter { $0.name == name }
        guard !alone.isEmpty else { return nil }
        return PartMesh.snapshot(alone, size: CGSize(width: side, height: side))
    }
}

/// The preview box: fixed size, so the list does not jump as the highlight
/// moves between a picture and a line of text.
struct MentionPreview: View {
    let mention: Mention
    let context: MentionContext
    /// What is written under the picture, when it is not the mention's own name.
    var caption: String?
    @State private var content: MentionPreviewContent?

    static let size = CGSize(width: 220, height: 190)

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ZStack {
                switch content {
                case .image(let image):
                    Image(nsImage: image).resizable().scaledToFit()
                case .text(let text):
                    Text(text)
                        .font(.system(size: 11, design: .monospaced))
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                        .padding(8)
                case .listing(let names):
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(names, id: \.self) { Text($0).lineLimit(1) }
                    }
                    .font(.system(size: 12))
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                    .padding(8)
                case .info(let text):
                    VStack(spacing: 8) {
                        Image(systemName: mention.symbol).font(.system(size: 28)).foregroundStyle(.tertiary)
                        if !text.isEmpty {
                            Text(text).font(.system(size: 12)).foregroundStyle(.secondary).multilineTextAlignment(.center)
                        }
                    }
                    .padding(10)
                case nil:
                    ProgressView().controlSize(.small)
                }
            }
            .frame(width: Self.size.width, height: Self.size.height - 22)
            .background(Color.primary.opacity(0.05), in: .rect(cornerRadius: 8))
            .clipShape(.rect(cornerRadius: 8))
            Text(caption ?? mention.title)
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.middle)
                .frame(width: Self.size.width, alignment: .leading)
        }
        .task(id: mention.id) { await load() }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Preview of \(mention.title)")
    }

    private func load() async {
        content = nil
        if mention.kind == .part {
            guard let mesh = context.mesh else {
                content = .info(mention.component.map { "Part of \($0)" } ?? "A part of this design")
                return
            }
            let name = mention.name
            content = MentionPreviewCache.part(named: name, meshPath: mesh)
                .map(MentionPreviewContent.image) ?? .info("A part of this design")
            return
        }
        if mention.kind == .marked, let page = context.drawing(for: mention) {
            // Drawn here, as it will be sent, from the page itself.
            content = CanvasRender.png(page, maxEdge: MentionPreviewLoader.thumbnailSide)
                .flatMap { NSImage(data: $0) }.map(MentionPreviewContent.image)
                ?? .info("This drawing could not be pictured.")
            return
        }
        let mention = mention, root = context.project, photo = context.photo
        let loaded = await Task.detached { MentionPreviewLoader.load(mention, root: root, photo: photo) }.value
        if !Task.isCancelled { content = loaded }
    }
}

/// Drawn parts, kept for the life of the app: scrolling back over a part
/// should not draw it again.
@MainActor
enum MentionPreviewCache {
    private static var parts: [String: NSImage] = [:]

    static func part(named name: String, meshPath: String) -> NSImage? {
        let key = meshPath + "|" + name
        if let hit = parts[key] { return hit }
        guard let image = MentionPreviewLoader.partImage(named: name, meshPath: meshPath) else { return nil }
        parts[key] = image
        return image
    }
}
