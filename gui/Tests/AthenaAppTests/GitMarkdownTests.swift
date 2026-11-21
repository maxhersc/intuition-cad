import AppKit
import SwiftUI
import Testing
@testable import AthenaApp

/// GitHub bodies are drawn as GitHub draws them, not as their source. The
/// Codex review summary below is the comment that showed its `<!-- -->`
/// state, `<details>` tags and pipe table as raw text on the Git page
/// (2026-11-11), copied from a real pull request.
struct GitMarkdownTests {
    static let codex = """
    <!-- codex-pull-request-review-summary -->
    <!-- codex-review-state:v1 {"code_review":{"commit_sha":"42596877350be0e5f1653570065229c3ec1794fb","has_any_findings":true,"status":"failed"}} -->

    <details>
    <summary><strong>Codex Review Summary</strong>: ❌ Failed</summary>

    This comment shows the latest Codex review activity on this pull request.

    | Review | Status | Commit | Review trigger |
    | --- | --- | --- | --- |
    | 📝 **Code Review** | ❌ **Failed** <relative-time datetime="2026-11-11T04:16:51.724890Z">2026-11-11T04:16:51.724890Z</relative-time><br/>We couldn’t complete this review. Comment `@codex review` to try again. | `4259687` | PR opened |



    <details> <summary>ℹ️ About Codex in GitHub</summary>
    <br/>

    [Your team has set up Codex to review pull requests in this repo](https://chatgpt.com/codex/cloud/settings/general). Reviews are triggered when you
    - Open a pull request for review
    - Mark a draft as ready
    - Comment "@codex review" or "@codex security review".

    Codex reacts with 👀 while any review is running, comments if it has suggestions, and reacts with 👍 once all reviews finish with no findings.

    </details>

    </details>
    """

    @Test func hiddenStateIsNotShown() {
        let blocks = GitMarkdown.blocks(Self.codex)
        #expect(blocks.count == 1)
        guard case .details(let summary, let body) = blocks.first else { Issue.record("no fold"); return }
        #expect(summary == "<strong>Codex Review Summary</strong>: ❌ Failed")
        #expect(String(GitMarkdown.inline(summary).characters) == "Codex Review Summary: ❌ Failed")
        #expect(!"\(blocks)".contains("codex-review-state"))
        #expect(!"\(blocks)".contains("<details>"))
        // A paragraph, the table, then the nested fold with its list.
        #expect(body.count == 3)
        guard case .table(let header, let rows) = body[1] else { Issue.record("no table"); return }
        #expect(header == ["Review", "Status", "Commit", "Review trigger"])
        #expect(rows.count == 1 && rows[0].count == 4)
        let status = String(GitMarkdown.inline(rows[0][1]).characters)
        #expect(status.hasPrefix("❌ Failed "))
        #expect(!status.contains("relative-time") && !status.contains("2026-11-11T"))
        #expect(status.contains("\nWe couldn’t complete"))
        guard case .details(let inner, let innerBody) = body[2] else { Issue.record("no inner fold"); return }
        #expect(inner == "ℹ️ About Codex in GitHub")
        #expect(innerBody.contains { if case .list(let items) = $0 { items.count == 3 } else { false } })
    }

    @Test func inlineStyles() {
        let text = GitMarkdown.inline("**bold** `<code>` [link](https://example.com) and https://github.com/x &amp; <b>b</b>")
        #expect(String(text.characters) == "bold <code> link and https://github.com/x & b")
        #expect(text.runs.filter { $0.link != nil }.count == 2)
        #expect(text.runs.contains { $0.inlinePresentationIntent?.contains(.code) == true })
    }

    /// The agent's closing message (2026-11-21): dashes and the acceptance
    /// lines were drawn as raw text in the chat.
    @Test func agentSummaryIsParagraphsAndLists() {
        let blocks = GitMarkdown.blocks("""
        Built a stand.

        Key dimensions:
        - Overall size: 150 mm
        - Slot: 12.2 mm wide

        **ACCEPTANCE** (2 items): 1 passed, 1 not measured

        - PASS single_body: one solid - 1 body
        - NOT MEASURED slot: a judgement
        """)
        #expect(blocks.count == 5)
        guard case .list(let dims) = blocks[2], case .list(let acc) = blocks[4] else {
            Issue.record("bullets are not lists"); return
        }
        #expect(dims.count == 2 && acc.count == 2)
        #expect(dims[0].marker == "•")
    }

    @Test func chartBlockBecomesAChartAndBadOnesStayCode() {
        let good = GitMarkdown.blocks("""
        ```chart
        {"type": "bar", "title": "Walls", "unit": "mm", "data": [{"label": "a", "value": 3.2, "target": 3}, {"label": "b", "value": 4}]}
        ```
        """)
        guard case .chart(let spec) = good[0] else { Issue.record("not a chart"); return }
        #expect(spec.kind == .bar && spec.unit == "mm" && spec.points.count == 2)
        #expect(spec.points[0].target == 3 && spec.points[1].target == nil)
        let bad = GitMarkdown.blocks("```chart\nnot json\n```\n\n```chart\n{\"data\": []}\n```")
        #expect(bad == [.code("not json"), .code("{\"data\": []}")])
        let many = (0..<20).map { "{\"label\": \"p\($0)\", \"value\": \($0)}" }.joined(separator: ",")
        #expect(ChartSpec.parse("{\"type\": \"line\", \"data\": [\(many)]}")?.points.count == ChartSpec.maxPoints)
    }

    @Test func blocksOfAnOrdinaryBody() {
        let blocks = GitMarkdown.blocks("""
        ## Summary
        - [x] done
        - [ ] not yet
          more of it
        1. first

        > quoted

        ```
        <details> stays as code
        ```
        ---
        """)
        #expect(blocks == [
            .heading(2, "Summary"),
            .list([.init(level: 0, marker: "☑", text: "done"),
                   .init(level: 0, marker: "☐", text: "not yet\nmore of it"),
                   .init(level: 0, marker: "1.", text: "first")]),
            .quote([.paragraph("quoted")]),
            .code("<details> stays as code"),
            .rule,
        ])
        // A plain body is one paragraph, its line breaks kept as GitHub keeps them.
        #expect(GitMarkdown.blocks("Making it 8 mm.\nPrinted it.") == [.paragraph("Making it 8 mm.\nPrinted it.")])
    }

    @MainActor @Test func draws() throws {
        for (open, name) in [(false, "closed"), (true, "open")] {
            let view = MarkdownBody(text: Self.codex)
                .environment(\.foldsStartOpen, open)
                .font(.system(size: 13))
                .padding(20)
                .frame(width: 760)
                .background(Ground.chat)
            let host = NSHostingView(rootView: view)
            host.appearance = NSAppearance(named: .darkAqua)
            host.frame.size = host.fittingSize
            host.layoutSubtreeIfNeeded()
            let rep = try #require(host.bitmapImageRepForCachingDisplay(in: host.bounds))
            host.cacheDisplay(in: host.bounds, to: rep)
            #expect(rep.pixelsHigh > (open ? 300 : 30))
            if let dir = ProcessInfo.processInfo.environment["ATHENA_DESIGN_PNG"] {
                try rep.representation(using: .png, properties: [:])?
                    .write(to: URL(fileURLWithPath: dir).appendingPathComponent("markdown-\(name).png"))
            }
        }
    }
}
