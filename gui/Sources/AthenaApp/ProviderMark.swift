import AppKit
import SwiftUI

// MARK: - The company's mark, beside the model
//
// The model switcher (`ComposerControls.swift`) shows who makes each model:
// the host's logo before its name, in the menu and in the closed button. The
// pipeline reports the host as a name (`provider.host`: "Anthropic", "OpenAI",
// "Ollama"), and the mark is looked up by that name, lower-cased and reduced
// to letters and digits, in `Logos/` inside the app's resources
// (`gui/Resources/Logos/<key>.pdf`, `.svg` or `.png`, copied in by
// `build-app.sh`). A PDF or SVG stays sharp at any size; a PNG should be at
// least 3x the size drawn.
//
// THE FILES ARE NOT DRAWN HERE. A company's mark is its own artwork under its
// own usage rules, so each file is the vendor's published one (see
// `Resources/Logos/README.md`), never a redrawing from memory. A host with no
// file gets a monogram: its first letter, plain. A mark NEVER has a background
// (no square, circle or tile behind it), the owner's rule; a vendor file that
// comes with one is not used as it is. The monogram is a stand-in the user can
// see is one, not a lookalike of anybody's mark.
//
// Every mark is a TEMPLATE image, drawn in the menu's own colour, so it is
// right in light and dark and when the row is highlighted. A mark that is only
// legible in its own colours (a multicolour one) is supplied as a single-colour
// file for this reason.

enum ProviderBrand {
    /// "OpenAI" as "openai", " Open-Router" as "openrouter": the file name.
    static func key(_ host: String) -> String {
        String(host.lowercased().unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) })
    }

    /// The edge of a mark, in points, in a menu row and in the closed button.
    static let size: CGFloat = 14

    private static let extensions = ["pdf", "svg", "png"]
    private static var cache: [String: NSImage] = [:]

    /// The folder the marks are read from: the app's resources.
    static var logoFolder: URL? { Bundle.main.resourceURL?.appendingPathComponent("Logos") }

    /// The vendor's file for *host* in *folder*, as a template image of the
    /// switcher's size, or nil when there is none.
    static func logo(forHost host: String, in folder: URL? = logoFolder) -> NSImage? {
        let name = key(host)
        guard !name.isEmpty, let folder else { return nil }
        for ext in extensions {
            let url = folder.appendingPathComponent(name).appendingPathExtension(ext)
            if FileManager.default.fileExists(atPath: url.path), let image = NSImage(contentsOf: url) {
                return template(image)
            }
        }
        return nil
    }

    /// The image to draw for *host*: its logo, else a monogram. Kept by host
    /// name for a folder that is the app's own.
    static func mark(forHost host: String, in folder: URL? = logoFolder) -> NSImage {
        let name = key(host)
        // No maker named: a blank of the same size, so a row lines up and shows
        // no stray letter.
        if name.isEmpty { return blank }
        if folder == logoFolder, let kept = cache[name] { return kept }
        let image = logo(forHost: host, in: folder) ?? monogram(host)
        if folder == logoFolder { cache[name] = image }
        return image
    }

    /// Nothing drawn, at the switcher's size.
    static let blank: NSImage = {
        let image = NSImage(size: NSSize(width: size, height: size), flipped: false) { _ in true }
        image.isTemplate = true
        return image
    }()

    /// The first letter of the host on its own, no square or circle behind it
    /// (a template, so it takes the menu's colour). "?" when the host has no
    /// name.
    static func monogram(_ host: String) -> NSImage {
        let letter = host.trimmingCharacters(in: .whitespaces).first.map { String($0).uppercased() } ?? "?"
        let edge = size
        let image = NSImage(size: NSSize(width: edge, height: edge), flipped: false) { rect in
            let attributes: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: edge * 0.95, weight: .bold),
                .foregroundColor: NSColor.black,
            ]
            let text = NSAttributedString(string: letter, attributes: attributes)
            let box = text.size()
            text.draw(at: NSPoint(x: rect.midX - box.width / 2, y: rect.midY - box.height / 2))
            return true
        }
        image.isTemplate = true
        return image
    }

    /// *image* at the switcher's size, keeping its proportions, as a template.
    private static func template(_ image: NSImage) -> NSImage {
        let source = image.size
        let scale = source.width > 0 && source.height > 0
            ? size / max(source.width, source.height) : 1
        let drawn = NSSize(width: source.width * scale, height: source.height * scale)
        let out = NSImage(size: drawn, flipped: false) { rect in
            image.draw(in: rect)
            return true
        }
        out.isTemplate = true
        return out
    }
}

/// The mark of *host*, for a view that is not a menu row.
struct ProviderMark: View {
    let host: String

    var body: some View {
        // A host with no name has no maker to show: nothing, not a "?".
        if !ProviderBrand.key(host).isEmpty {
            Image(nsImage: ProviderBrand.mark(forHost: host))
                .renderingMode(.template)
                .accessibilityHidden(true)
        }
    }
}
