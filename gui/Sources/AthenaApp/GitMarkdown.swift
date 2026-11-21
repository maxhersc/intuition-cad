import SwiftUI
import Charts

/// A GitHub comment, pull request or release body as GitHub draws it, not as
/// its source. Bots write these in GitHub-flavoured markdown mixed with HTML:
/// hidden `<!-- -->` state, `<details>` folds, pipe tables, `<br/>` inside
/// cells and `<relative-time>`. Shown as plain text, all of that was markup on
/// the page. The parser is pure (`GitMarkdown.blocks`) so the tests read its
/// output; `MarkdownBody` draws it.
enum GitMarkdown {
    indirect enum Block: Equatable {
        case paragraph(String)
        case heading(Int, String)
        case list([Item])
        case code(String)
        /// A fenced block tagged `chart`, drawn as a small chart (`ChartSpec`).
        case chart(ChartSpec)
        case quote([Block])
        case table(header: [String], rows: [[String]])
        case details(summary: String, body: [Block])
        case rule
    }

    struct Item: Equatable {
        var level: Int
        var marker: String
        var text: String
    }

    // MARK: Blocks

    static func blocks(_ source: String) -> [Block] {
        var lines = normalised(source)
        var i = 0
        return parse(&lines, &i, inDetails: false)
    }

    /// Strips hidden comments and puts every `<details>`, `</details>` and
    /// `<summary>` on a line of its own, outside fenced code.
    static func normalised(_ source: String) -> [String] {
        let text = source.replacingOccurrences(of: "\r\n", with: "\n")
        var out: [String] = []
        var chunk: [String] = []
        var fence: String?
        func flush() {
            guard !chunk.isEmpty else { return }
            var s = chunk.joined(separator: "\n")
            s = s.replacing(/<!--[\s\S]*?-->/, with: "")
            s = s.replacing(/(?i)<details[^>]*>/, with: "\n<details>\n")
            s = s.replacing(/(?i)<\/details\s*>/, with: "\n</details>\n")
            s = s.replacing(/(?is)<summary[^>]*>(.*?)<\/summary\s*>/) { m in
                "\n<summary>" + m.output.1.replacingOccurrences(of: "\n", with: " ") + "</summary>\n"
            }
            out.append(contentsOf: s.components(separatedBy: "\n"))
            chunk = []
        }
        for line in text.components(separatedBy: "\n") {
            let t = line.trimmingCharacters(in: .whitespaces)
            if let f = fence {
                out.append(line)
                if t.hasPrefix(f) { fence = nil }
            } else if t.hasPrefix("```") || t.hasPrefix("~~~") {
                flush()
                fence = String(t.prefix(3))
                out.append(line)
            } else {
                chunk.append(line)
            }
        }
        flush()
        return out
    }

    private static func parse(_ lines: inout [String], _ i: inout Int, inDetails: Bool) -> [Block] {
        var blocks: [Block] = []
        var paragraph: [String] = []
        func endParagraph() {
            let text = paragraph.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !text.isEmpty { blocks.append(.paragraph(text)) }
            paragraph = []
        }

        while i < lines.count {
            let line = lines[i]
            let t = line.trimmingCharacters(in: .whitespaces)
            let lower = t.lowercased()

            if t.isEmpty || lower == "<br>" || lower == "<br/>" || lower == "<br />" || lower == "<p>" || lower == "</p>" {
                endParagraph(); i += 1; continue
            }
            if lower == "</details>" {
                endParagraph()
                if inDetails { i += 1; return blocks }
                i += 1; continue
            }
            if lower == "<details>" {
                endParagraph(); i += 1
                var summary = "Details"
                while i < lines.count, lines[i].trimmingCharacters(in: .whitespaces).isEmpty { i += 1 }
                if i < lines.count, let s = summaryText(lines[i]) { summary = s; i += 1 }
                let body = parse(&lines, &i, inDetails: true)
                blocks.append(.details(summary: summary, body: body))
                continue
            }
            if let s = summaryText(line) {
                endParagraph(); blocks.append(.paragraph(s)); i += 1; continue
            }
            if t.hasPrefix("```") || t.hasPrefix("~~~") {
                endParagraph()
                let f = String(t.prefix(3))
                let info = t.dropFirst(3).trimmingCharacters(in: .whitespaces).lowercased()
                var code: [String] = []
                i += 1
                while i < lines.count, !lines[i].trimmingCharacters(in: .whitespaces).hasPrefix(f) {
                    code.append(lines[i]); i += 1
                }
                i += 1
                let body = code.joined(separator: "\n")
                if info == "chart", let spec = ChartSpec.parse(body) {
                    blocks.append(.chart(spec))
                } else {
                    blocks.append(.code(body))
                }
                continue
            }
            if let m = t.wholeMatch(of: /(#{1,6})\s+(.*?)\s*#*/) {
                endParagraph()
                blocks.append(.heading(m.output.1.count, String(m.output.2)))
                i += 1; continue
            }
            if t.wholeMatch(of: /(\*\s*){3,}|(-\s*){3,}|(_\s*){3,}/) != nil {
                endParagraph(); blocks.append(.rule); i += 1; continue
            }
            if t.hasPrefix(">") {
                endParagraph()
                var quoted: [String] = []
                while i < lines.count {
                    let q = lines[i].trimmingCharacters(in: .whitespaces)
                    guard q.hasPrefix(">") else { break }
                    var rest = q.dropFirst()
                    if rest.hasPrefix(" ") { rest = rest.dropFirst() }
                    quoted.append(String(rest)); i += 1
                }
                var j = 0
                blocks.append(.quote(parse(&quoted, &j, inDetails: false)))
                continue
            }
            if t.contains("|"), i + 1 < lines.count, isTableRule(lines[i + 1]) {
                endParagraph()
                let header = cells(t)
                i += 2
                var rows: [[String]] = []
                while i < lines.count {
                    let r = lines[i].trimmingCharacters(in: .whitespaces)
                    guard !r.isEmpty, r.contains("|") else { break }
                    var row = cells(r)
                    if row.count < header.count { row += Array(repeating: "", count: header.count - row.count) }
                    rows.append(Array(row.prefix(header.count)))
                    i += 1
                }
                blocks.append(.table(header: header, rows: rows))
                continue
            }
            if listItem(line) != nil {
                endParagraph()
                var items: [Item] = []
                while i < lines.count {
                    if let item = listItem(lines[i]) {
                        items.append(item); i += 1
                    } else if !items.isEmpty, lines[i].hasPrefix("  "), !lines[i].trimmingCharacters(in: .whitespaces).isEmpty {
                        items[items.count - 1].text += "\n" + lines[i].trimmingCharacters(in: .whitespaces)
                        i += 1
                    } else { break }
                }
                blocks.append(.list(items))
                continue
            }
            paragraph.append(t)
            i += 1
        }
        endParagraph()
        return blocks
    }

    private static func summaryText(_ line: String) -> String? {
        guard let m = line.trimmingCharacters(in: .whitespaces).wholeMatch(of: /(?i)<summary>(.*)<\/summary>/) else { return nil }
        let s = String(m.output.1).trimmingCharacters(in: .whitespaces)
        return s.isEmpty ? "Details" : s
    }

    private static func isTableRule(_ line: String) -> Bool {
        let t = line.trimmingCharacters(in: .whitespaces)
        guard t.contains("-") else { return false }
        return t.wholeMatch(of: /\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?/) != nil
    }

    private static func cells(_ row: String) -> [String] {
        var r = Substring(row)
        if r.hasPrefix("|") { r = r.dropFirst() }
        if r.hasSuffix("|") && !r.hasSuffix("\\|") { r = r.dropLast() }
        var out: [String] = []
        var cell = ""
        var inCode = false
        var previous: Character = " "
        for c in r {
            if c == "`" { inCode.toggle() }
            if c == "|", !inCode, previous != "\\" {
                out.append(cell.trimmingCharacters(in: .whitespaces)); cell = ""
            } else {
                cell.append(c)
            }
            previous = c
        }
        out.append(cell.trimmingCharacters(in: .whitespaces))
        return out
    }

    private static func listItem(_ line: String) -> Item? {
        guard let m = line.wholeMatch(of: /(\s*)([-*+]|\d{1,9}[.)])\s+(.*)/) else { return nil }
        var marker = String(m.output.2)
        var text = String(m.output.3)
        if marker.count == 1 { marker = "•" }
        if let task = text.prefixMatch(of: /\[([ xX])\]\s+/) {
            marker = task.output.1 == " " ? "☐" : "☑"
            text = String(text[task.range.upperBound...])
        }
        return Item(level: m.output.1.count / 2, marker: marker, text: text)
    }

    // MARK: Inline

    /// A line of inline markdown and HTML as styled text: bold, italic,
    /// code, links (bare URLs too), `<br>` as a line break and a
    /// `<relative-time>` as "3 hr. ago".
    static func inline(_ source: String) -> AttributedString {
        let md = inlineMarkdown(source)
        var out = (try? AttributedString(
            markdown: md,
            options: .init(allowsExtendedAttributes: false,
                           interpretedSyntax: .inlineOnlyPreservingWhitespace,
                           failurePolicy: .returnPartiallyParsedIfPossible)))
            ?? AttributedString(md)
        linkBareURLs(&out)
        return out
    }

    /// Inline HTML turned into the markdown it means, outside code spans;
    /// any other tag is dropped and entities are decoded.
    static func inlineMarkdown(_ source: String) -> String {
        var out = ""
        var rest = Substring(source)
        while let code = rest.firstMatch(of: /(`+)[\s\S]*?\1/) {
            out += convertHTML(String(rest[..<code.range.lowerBound]))
            out += String(rest[code.range])
            rest = rest[code.range.upperBound...]
        }
        out += convertHTML(String(rest))
        return out
    }

    private static func convertHTML(_ s: String) -> String {
        var s = s
        s = s.replacing(/(?is)<relative-time[^>]*datetime="([^"]*)"[^>]*>.*?<\/relative-time>/) { m in
            let date = GitDates.parse(String(m.output.1))
            return date.map { GitDates.ago($0) } ?? String(m.output.1)
        }
        s = s.replacing(/(?i)<br\s*\/?>/, with: "\n")
        s = s.replacing(/(?is)<a\s[^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/) { m in "[\(m.output.2)](\(m.output.1))" }
        s = s.replacing(/(?is)<img\s[^>]*alt="([^"]*)"[^>]*>/) { m in String(m.output.1) }
        s = s.replacing(/(?i)<\/?(strong|b)>/, with: "**")
        s = s.replacing(/(?i)<\/?(em|i)>/, with: "*")
        s = s.replacing(/(?i)<\/?code>/, with: "`")
        s = s.replacing(/(?i)<\/?(del|s|strike)>/, with: "~~")
        s = s.replacing(/!\[([^\]]*)\]\(([^)\s]*)[^)]*\)/) { m in
            m.output.1.isEmpty ? "[image](\(m.output.2))" : "[\(m.output.1)](\(m.output.2))"
        }
        s = s.replacing(/<\/?[a-zA-Z][a-zA-Z0-9-]*(\s[^>]*)?\/?>/, with: "")
        for (entity, char) in [("&lt;", "<"), ("&gt;", ">"), ("&quot;", "\""), ("&#39;", "'"),
                               ("&apos;", "'"), ("&nbsp;", " "), ("&amp;", "&")] {
            s = s.replacingOccurrences(of: entity, with: char)
        }
        return s
    }

    private static func linkBareURLs(_ text: inout AttributedString) {
        let plain = String(text.characters)
        guard plain.contains("http"),
              let detector = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.link.rawValue) else { return }
        let ns = plain as NSString
        for match in detector.matches(in: plain, range: NSRange(location: 0, length: ns.length)) {
            guard let url = match.url, url.scheme?.hasPrefix("http") == true,
                  let r = Range(match.range, in: plain),
                  let lower = AttributedString.Index(r.lowerBound, within: text),
                  let upper = AttributedString.Index(r.upperBound, within: text) else { continue }
            if text[lower..<upper].runs.contains(where: { $0.link != nil }) { continue }
            text[lower..<upper].link = url
        }
    }
}

/// A body drawn from `GitMarkdown.blocks`.
struct MarkdownBody: View {
    let text: String
    var secondary = false

    var body: some View {
        BlockList(blocks: GitMarkdown.blocks(text))
            .foregroundStyle(secondary ? .secondary : .primary)
            .textSelection(.enabled)
    }
}

private struct BlockList: View {
    let blocks: [GitMarkdown.Block]
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                BlockView(block: block)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct BlockView: View {
    let block: GitMarkdown.Block

    var body: some View {
        switch block {
        case .paragraph(let s):
            Text(GitMarkdown.inline(s)).fixedSize(horizontal: false, vertical: true)
        case .heading(let level, let s):
            Text(GitMarkdown.inline(s))
                .font(.system(size: [20, 17, 15, 14, 13, 13][min(level, 6) - 1], weight: .semibold))
                .padding(.top, level <= 2 ? 4 : 0)
        case .list(let items):
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(item.marker).foregroundStyle(.secondary).frame(minWidth: 12, alignment: .trailing)
                        Text(GitMarkdown.inline(item.text)).fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.leading, CGFloat(item.level) * 18)
                }
            }
        case .code(let s):
            CodeBlock(code: s)
        case .chart(let spec):
            ChartBlock(spec: spec)
        case .quote(let inner):
            BlockList(blocks: inner)
                .foregroundStyle(.secondary)
                .padding(.leading, 12)
                .overlay(alignment: .leading) { Rectangle().fill(Ground.line).frame(width: 3) }
        case .table(let header, let rows):
            MarkdownTable(header: header, rows: rows)
        case .details(let summary, let inner):
            Fold(summary: summary, blocks: inner)
        case .rule:
            Rectangle().fill(Ground.line).frame(height: 1)
        }
    }
}

/// A `<details>` fold: closed, as GitHub shows it, until its summary is clicked.
private struct Fold: View {
    let summary: String
    let blocks: [GitMarkdown.Block]
    @Environment(\.foldsStartOpen) private var startOpen
    @State private var open: Bool?

    var body: some View {
        let open = self.open ?? startOpen
        VStack(alignment: .leading, spacing: 10) {
            Button { withAnimation(.easeOut(duration: 0.15)) { self.open = !open } } label: {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.secondary)
                        .rotationEffect(.degrees(open ? 90 : 0))
                    Text(GitMarkdown.inline(summary))
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if open {
                BlockList(blocks: blocks).padding(.leading, 16)
            }
        }
    }
}

private struct MarkdownTable: View {
    let header: [String]
    let rows: [[String]]

    var body: some View {
        Grid(alignment: .leading, horizontalSpacing: 0, verticalSpacing: 0) {
            GridRow {
                ForEach(Array(header.enumerated()), id: \.offset) { _, h in
                    cell(h).font(.system(size: 13, weight: .semibold))
                }
            }
            .background(Ground.raised)
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                Rectangle().fill(Ground.line).frame(height: 1).gridCellUnsizedAxes(.horizontal)
                GridRow {
                    ForEach(Array(row.enumerated()), id: \.offset) { _, c in cell(c) }
                }
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(Ground.line))
        .fixedSize(horizontal: false, vertical: true)
    }

    private func cell(_ s: String) -> some View {
        Text(GitMarkdown.inline(s))
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 10).padding(.vertical, 7)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

extension EnvironmentValues {
    /// Draws every `<details>` fold open (the tests, to see what is inside).
    @Entry var foldsStartOpen = false
}

/// A code block with a Copy button: the code is what the person came for, so
/// one click puts exactly it on the pasteboard.
struct CodeBlock: View {
    let code: String
    @State private var copied = false

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            Text(code)
                .font(.system(size: 12, design: .monospaced))
                .textSelection(.enabled)
                .padding(.leading, 10).padding(.vertical, 10).padding(.trailing, 64)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Ground.raised, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(Ground.line))
        .overlay(alignment: .topTrailing) {
            Button {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(code, forType: .string)
                copied = true
                Task { try? await Task.sleep(for: .seconds(1.5)); copied = false }
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: copied ? "checkmark" : "doc.on.doc")
                    Text(copied ? "Copied" : "Copy")
                }
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(.secondary)
                .padding(.horizontal, 7).padding(.vertical, 3)
                .background(Ground.chat.opacity(0.9), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(Ground.line))
            }
            .buttonStyle(.plain)
            .padding(6)
            .accessibilityLabel(copied ? "Copied" : "Copy code")
        }
    }
}

/// What a ```chart block says: a title, a unit and up to `maxPoints` labelled
/// values, each with an optional target (a measured size against its aim).
/// Anything that does not parse stays an ordinary code block.
struct ChartSpec: Equatable {
    enum Kind: String { case bar, line }
    struct Point: Equatable { var label: String; var value: Double; var target: Double? }

    static let maxPoints = 12

    var kind: Kind
    var title: String?
    var unit: String?
    var points: [Point]

    static func parse(_ json: String) -> ChartSpec? {
        guard let data = json.data(using: .utf8),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let rows = root["data"] as? [[String: Any]] else { return nil }
        var points: [Point] = []
        for row in rows.prefix(maxPoints) {
            guard let label = row["label"].map({ "\($0)" }),
                  let value = (row["value"] as? NSNumber)?.doubleValue, value.isFinite else { return nil }
            let target = (row["target"] as? NSNumber)?.doubleValue
            points.append(Point(label: label, value: value, target: target?.isFinite == true ? target : nil))
        }
        guard !points.isEmpty else { return nil }
        let kind = Kind(rawValue: (root["type"] as? String ?? "bar").lowercased()) ?? .bar
        return ChartSpec(kind: kind, title: root["title"] as? String,
                         unit: root["unit"] as? String, points: points)
    }
}

/// A little chart, in the ink colour like everything else in the app.
struct ChartBlock: View {
    let spec: ChartSpec

    private func number(_ v: Double) -> String {
        let s = v == v.rounded() ? String(Int(v)) : String(format: "%.2f", v)
        return spec.unit.map { "\(s) \($0)" } ?? s
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let title = spec.title, !title.isEmpty {
                Text(title).font(.system(size: 13, weight: .medium)).foregroundStyle(.secondary)
            }
            switch spec.kind {
            case .bar:
                Chart(spec.points, id: \.label) { p in
                    BarMark(x: .value("Value", p.value), y: .value("Item", p.label), height: .fixed(14))
                        .foregroundStyle(Color.primary.opacity(0.75))
                        .cornerRadius(3)
                        .annotation(position: .trailing, spacing: 4) {
                            Text(number(p.value)).font(.system(size: 11)).foregroundStyle(.secondary)
                        }
                    if let t = p.target {
                        PointMark(x: .value("Target", t), y: .value("Item", p.label))
                            .symbol(.diamond).symbolSize(40)
                            .foregroundStyle(Color.secondary)
                    }
                }
                .chartXAxis(.hidden)
                .frame(height: CGFloat(spec.points.count) * 28 + 6)
            case .line:
                Chart(spec.points, id: \.label) { p in
                    LineMark(x: .value("Item", p.label), y: .value("Value", p.value))
                        .foregroundStyle(Color.primary.opacity(0.75))
                        .interpolationMethod(.monotone)
                    PointMark(x: .value("Item", p.label), y: .value("Value", p.value))
                        .foregroundStyle(Color.primary.opacity(0.75)).symbolSize(28)
                }
                .chartYAxis { AxisMarks(position: .leading) }
                .frame(height: 120)
            }
            if spec.points.contains(where: { $0.target != nil }) {
                Text("◆ target").font(.system(size: 11)).foregroundStyle(.tertiary)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Ground.raised, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(Ground.line))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(([spec.title ?? "Chart"] + spec.points.map { "\($0.label) \(number($0.value))" })
            .joined(separator: ", "))
    }
}
