// swift-tools-version: 6.2
// The Intuition CAD Mac app. A SwiftPM package so it builds from the terminal;
// `build-app.sh` wraps the executable into a real .app bundle and compiles the
// Icon Composer icon into it.
import PackageDescription

let package = Package(
    name: "Intuition CAD",
    platforms: [.macOS(.v26)],
    dependencies: [
        // Automatic updates (UpdaterModel.swift; gui/RELEASE.md, "Updates").
        // MIT licensed; its LICENSE is copied into the app by build-app.sh.
        .package(url: "https://github.com/sparkle-project/Sparkle", from: "2.6.0"),
    ],
    targets: [
        .executableTarget(
            name: "AthenaApp",
            dependencies: [.product(name: "Sparkle", package: "Sparkle")],
            path: "Sources/AthenaApp",
            // An app is UI code from top to bottom: default everything to the
            // main actor and opt the few background pieces (the pipe reader)
            // out explicitly.
            swiftSettings: [.defaultIsolation(MainActor.self)]
        ),
        // Replays a real bridge session (demo-run.jsonl, recorded from
        // `gui_bridge.py` running the scripted demo) through the app's own
        // event reducer, so the screen's data is tested without a screen.
        .testTarget(
            name: "AthenaAppTests",
            dependencies: ["AthenaApp"],
            path: "Tests/AthenaAppTests",
            // part-mesh.json is a real mesh from the kernel: a mug with a
            // handle standing on a coaster, two bodies. athena-cad-glyph.png
            // is the picture the Intuition CAD mark was drawn from.
            resources: [.copy("demo-run.jsonl"), .copy("part-mesh.json"),
                        .copy("athena-cad-glyph.png")],
            swiftSettings: [.defaultIsolation(MainActor.self)]
        ),
    ]
)
