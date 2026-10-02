import AppKit
import SwiftUI

/// First launch: four short scenes over a drifting sky.
///
///  1. Welcome — the Athena column draws itself in line, then becomes the
///     app icon, and the name types in.
///  2. See it work — a design runs in miniature: the brief types itself, the
///     stages tick through, and a mug draws itself as it is "built".
///  3. Connect — the two things a real run needs (models and Fusion), each
///     with a live status that turns green on its own.
///  4. Start — pick a first design, type one, or watch the demo.
///
/// The scenes are always light: they sit on a daytime sky.
struct OnboardingView: View {
    @Environment(AppModel.self) private var model
    let finish: (Start) -> Void
    @State private var step = 0

    enum Start {
        case brief(String)
        case demo
        case skip
    }

    private let steps = 4

    var body: some View {
        ZStack {
            SkyBackground()
            VStack(spacing: 0) {
                ZStack {
                    scene
                        .id(step)
                        .transition(.asymmetric(
                            insertion: .move(edge: .trailing).combined(with: .opacity),
                            removal: .move(edge: .leading).combined(with: .opacity)))
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                footer
            }
        }
        .environment(\.colorScheme, .light)
        .font(.system(size: 16))
        .foregroundStyle(Color(white: 0.11))
        .tint(Color(white: 0.11))
    }

    @ViewBuilder private var scene: some View {
        switch step {
        case 0: WelcomeScene(next: advance)
        case 1: PreviewScene()
        case 2: ConnectScene()
        default: StartScene(finish: finish)
        }
    }

    private var footer: some View {
        HStack {
            Button { go(step - 1) } label: { Text("Back").font(baseFont) }
                .opacity(step > 0 ? 1 : 0)
                .disabled(step == 0)
            Spacer()
            HStack(spacing: 8) {
                ForEach(0..<steps, id: \.self) { i in
                    Capsule()
                        .fill(Color(white: 0.11).opacity(i == step ? 0.85 : 0.2))
                        .frame(width: i == step ? 22 : 7, height: 7)
                }
            }
            .animation(.smooth, value: step)
            Spacer()
            if step == 0 {
                Button { finish(.skip) } label: { Text("Skip").font(baseFont) }
            } else if step < steps - 1 {
                Button { advance() } label: { Text("Continue").font(baseFont) }
                    .keyboardShortcut(.defaultAction)
            } else {
                Button { finish(.skip) } label: { Text("Skip").font(baseFont) }
            }
        }
        .buttonStyle(.plain)
        .font(.system(size: 15, weight: .medium))
        .foregroundStyle(Color(white: 0.2))
        .padding(.horizontal, 32)
        .padding(.bottom, 26)
        .padding(.top, 10)
    }

    private func advance() { go(step + 1) }

    private func go(_ target: Int) {
        withAnimation(.smooth(duration: 0.55)) { step = min(max(target, 0), steps - 1) }
    }
}

// MARK: - Sky

/// The clouds, drifting slowly — a Ken Burns pan that never quite repeats.
struct SkyBackground: View {
    static let image: NSImage? = {
        guard let url = Bundle.main.url(forResource: "Clouds", withExtension: "jpg") else { return nil }
        return NSImage(contentsOf: url)
    }()

    var body: some View {
        TimelineView(.animation) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            GeometryReader { geo in
                ZStack {
                    if let image = Self.image {
                        Image(nsImage: image)
                            .resizable()
                            .scaledToFill()
                            .frame(width: geo.size.width, height: geo.size.height)
                            .scaleEffect(1.12 + 0.04 * sin(t / 23))
                            .offset(x: 26 * sin(t / 31), y: 14 * cos(t / 37))
                    } else {
                        LinearGradient(colors: [Color(red: 0.96, green: 0.95, blue: 0.93),
                                                Color(red: 0.62, green: 0.82, blue: 0.92)],
                                       startPoint: .topLeading, endPoint: .bottomTrailing)
                    }
                    // A wash of white so ink reads on any part of the sky.
                    LinearGradient(colors: [.white.opacity(0.55), .white.opacity(0.15), .white.opacity(0.35)],
                                   startPoint: .top, endPoint: .bottom)
                }
                .clipped()
            }
        }
        .ignoresSafeArea()
    }
}

// MARK: - 1. Welcome

struct WelcomeScene: View {
    let next: () -> Void
    @State private var drawn: CGFloat = 0
    @State private var showIcon = false
    @State private var letters = 0
    @State private var showTagline = false
    @State private var showButton = false
    private let name = Array("Athena")

    var body: some View {
        VStack(spacing: 26) {
            ZStack {
                Circle()
                    .fill(RadialGradient(colors: [.white.opacity(0.9), .white.opacity(0)],
                                         center: .center, startRadius: 10, endRadius: 150))
                    .frame(width: 300, height: 300)
                    .phaseAnimator([0.92, 1.06]) { glow, scale in
                        glow.scaleEffect(scale).opacity(showIcon ? 1 : 0.5)
                    } animation: { _ in .easeInOut(duration: 2.4) }
                ColumnOutline()
                    .trim(from: 0, to: drawn)
                    .stroke(Athena.inkGradient, style: StrokeStyle(lineWidth: 2.4, lineCap: .round, lineJoin: .round))
                    .frame(width: 150, height: 150)
                    .opacity(showIcon ? 0 : 1)
                    .scaleEffect(showIcon ? 1.1 : 1)
                Image(nsImage: NSApplication.shared.applicationIconImage)
                    .resizable()
                    .frame(width: 168, height: 168)
                    .shadow(color: .black.opacity(0.18), radius: 24, y: 14)
                    .scaleEffect(showIcon ? 1 : 0.55)
                    .opacity(showIcon ? 1 : 0)
                    .rotation3DEffect(.degrees(showIcon ? 0 : -25), axis: (x: 1, y: 0, z: 0))
            }
            .frame(height: 240)

            HStack(spacing: 0) {
                ForEach(name.indices, id: \.self) { i in
                    Text(String(name[i]))
                        .opacity(i < letters ? 1 : 0)
                        .offset(y: i < letters ? 0 : 14)
                        .blur(radius: i < letters ? 0 : 6)
                }
            }
            .font(.system(size: 58, weight: .bold))
            .tracking(-1)

            VStack(spacing: 6) {
                Text("Describe a part in plain English.")
                Text("Watch it get designed, built and checked in Fusion.")
            }
            .font(.system(size: 19))
            .foregroundStyle(Color(white: 0.28))
            .opacity(showTagline ? 1 : 0)
            .offset(y: showTagline ? 0 : 10)

            Button(action: next) {
                HStack(spacing: 8) {
                    Text("Get started")
                    Image(systemName: "arrow.right")
                }
                .font(.system(size: 17, weight: .semibold))
                .foregroundStyle(.white)
                .padding(.horizontal, 26)
                .padding(.vertical, 12)
                .background(Color(white: 0.11), in: .capsule)
                .shadow(color: .black.opacity(0.2), radius: 12, y: 6)
            }
            .buttonStyle(.plain)
            .keyboardShortcut(.defaultAction)
            .opacity(showButton ? 1 : 0)
            .scaleEffect(showButton ? 1 : 0.9)
            .padding(.top, 8)
        }
        .task { await play() }
    }

    private func play() async {
        try? await Task.sleep(for: .seconds(0.3))
        withAnimation(.easeInOut(duration: 1.7)) { drawn = 1 }
        try? await Task.sleep(for: .seconds(1.75))
        withAnimation(.spring(duration: 0.9, bounce: 0.35)) { showIcon = true }
        try? await Task.sleep(for: .seconds(0.45))
        for i in 1...name.count {
            withAnimation(.easeOut(duration: 0.4)) { letters = i }
            try? await Task.sleep(for: .milliseconds(85))
        }
        try? await Task.sleep(for: .seconds(0.25))
        withAnimation(.easeOut(duration: 0.6)) { showTagline = true }
        try? await Task.sleep(for: .seconds(0.55))
        withAnimation(.spring(duration: 0.6, bounce: 0.4)) { showButton = true }
    }
}

enum Athena {
    static let ink = Color(white: 0.11)
    static let blue = Color(red: 0.05, green: 0.25, blue: 1.0)
    static let inkGradient = LinearGradient(colors: [blue, Color(red: 0.45, green: 0.55, blue: 0.95)],
                                            startPoint: .top, endPoint: .bottom)
}

/// The Ionic column from the icon, as one continuous line to draw.
nonisolated struct ColumnOutline: Shape {
    func path(in rect: CGRect) -> Path {
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: rect.minX + x * rect.width, y: rect.minY + y * rect.height)
        }
        var path = Path()
        // Abacus.
        path.addRoundedRect(in: CGRect(origin: p(0.16, 0.12), size: CGSize(width: rect.width * 0.68, height: rect.height * 0.07)),
                            cornerSize: CGSize(width: 4, height: 4))
        // Volutes: two spirals curling inward under the abacus.
        for (cx, direction) in [(0.23, 1.0), (0.77, -1.0)] {
            let center = p(cx, 0.27)
            var angle = -Double.pi / 2
            var radius = rect.width * 0.075
            path.move(to: CGPoint(x: center.x + radius * cos(angle), y: center.y + radius * sin(angle)))
            for _ in 0..<60 {
                angle += direction * 0.2
                radius *= 0.975
                path.addLine(to: CGPoint(x: center.x + radius * cos(angle), y: center.y + radius * sin(angle)))
            }
        }
        // Echinus: the band joining the volutes.
        path.move(to: p(0.23, 0.195))
        path.addQuadCurve(to: p(0.77, 0.195), control: p(0.5, 0.235))
        path.move(to: p(0.3, 0.3))
        path.addLine(to: p(0.7, 0.3))
        // Shaft and its flutes.
        path.addRect(CGRect(origin: p(0.3, 0.33), size: CGSize(width: rect.width * 0.4, height: rect.height * 0.5)))
        for x in [0.4, 0.5, 0.6] {
            path.move(to: p(x, 0.36))
            path.addLine(to: p(x, 0.8))
        }
        // Base.
        path.addRect(CGRect(origin: p(0.25, 0.83), size: CGSize(width: rect.width * 0.5, height: rect.height * 0.045)))
        path.addRect(CGRect(origin: p(0.2, 0.875), size: CGSize(width: rect.width * 0.6, height: rect.height * 0.05)))
        return path
    }
}

// MARK: - 2. See it work

struct PreviewScene: View {
    private let brief = "A coffee mug my father can hold — he has arthritis"
    private let stages: [(String, String, Int)] = [
        ("Requirements", "Ø85 × 95 mm, wide handle", 0),
        ("Design", "9 steps", 0),
        ("Design check", "Passed", 0),
        ("Build", "Mug, handle, fillets", 9),
        ("Inspect", "Passed", 0),
    ]
    @State private var typed = 0
    @State private var shown = 0
    @State private var done = 0
    @State private var built: CGFloat = 0
    @State private var solid = false
    @State private var run = 0

    var body: some View {
        VStack(spacing: 22) {
            VStack(spacing: 6) {
                Text("You describe it. Athena builds it.")
                    .font(.system(size: 32, weight: .regular))
                Text("It plans the part, checks the design, writes it into Fusion, and looks at the result.")
                    .font(.system(size: 17))
                    .foregroundStyle(Color(white: 0.3))
            }
            HStack(alignment: .top, spacing: 18) {
                conversation
                render
            }
            Button {
                run += 1
            } label: {
                Label("Play again", systemImage: "arrow.counterclockwise")
                    .font(.system(size: 14.5, weight: .medium))
            }
            .buttonStyle(.plain)
            .foregroundStyle(Color(white: 0.35))
            .opacity(done == stages.count ? 1 : 0)
        }
        .padding(.horizontal, 40)
        .task(id: run) { await play() }
    }

    private var conversation: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Spacer(minLength: 40)
                Text(String(brief.prefix(typed)) + (typed < brief.count ? "▍" : ""))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
                    .background(Color(white: 0.93), in: .rect(cornerRadius: 18))
            }
            VStack(spacing: 0) {
                ForEach(Array(stages.prefix(shown).enumerated()), id: \.offset) { i, stage in
                    HStack(spacing: 10) {
                        ZStack {
                            if i < done {
                                Image(systemName: "checkmark")
                                    .font(.system(size: 12, weight: .semibold))
                                    .foregroundStyle(Color(white: 0.4))
                                    .transition(.scale.combined(with: .opacity))
                            } else {
                                ProgressView().controlSize(.mini)
                            }
                        }
                        .frame(width: 16)
                        Text(stage.0)
                            .fontWeight(i < done ? .regular : .medium)
                            .frame(width: 100, alignment: .leading)
                        Text(i < done ? stage.1 : "Working…")
                            .foregroundStyle(Color(white: 0.45))
                            .lineLimit(1)
                        Spacer()
                        if stage.2 > 0 && i < done {
                            Text("+\(stage.2)").foregroundStyle(.green).monospacedDigit()
                                .transition(.scale.combined(with: .opacity))
                        }
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
                }
            }
            .padding(.vertical, shown > 0 ? 4 : 0)
            .background(Color(white: 0.965), in: .rect(cornerRadius: 12))
        }
        .padding(18)
        .frame(width: 440, height: 290, alignment: .top)
        .background(.white, in: .rect(cornerRadius: 18))
        .shadow(color: .black.opacity(0.12), radius: 30, y: 16)
    }

    private var render: some View {
        VStack(spacing: 10) {
            ZStack {
                MugShape()
                    .fill(LinearGradient(colors: [Color(white: 0.92), Color(white: 0.72)],
                                         startPoint: .topLeading, endPoint: .bottomTrailing))
                    .opacity(solid ? 1 : 0)
                MugShape()
                    .trim(from: 0, to: built)
                    .stroke(Athena.blue, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                    .opacity(solid ? 0.35 : 1)
            }
            .frame(width: 170, height: 170)
            Text(solid ? "Rendered in Fusion" : built > 0 ? "Building…" : "Waiting for a plan")
                .font(.system(size: 14))
                .foregroundStyle(Color(white: 0.45))
                .contentTransition(.opacity)
        }
        .padding(18)
        .frame(width: 230, height: 290)
        .background(.white, in: .rect(cornerRadius: 18))
        .shadow(color: .black.opacity(0.12), radius: 30, y: 16)
    }

    private func play() async {
        typed = 0; shown = 0; done = 0; built = 0; solid = false
        try? await Task.sleep(for: .seconds(0.5))
        for i in 1...brief.count {
            typed = i
            try? await Task.sleep(for: .milliseconds(28))
        }
        try? await Task.sleep(for: .seconds(0.4))
        for i in stages.indices {
            withAnimation(.spring(duration: 0.45)) { shown = i + 1 }
            if stages[i].0 == "Build" {
                withAnimation(.easeInOut(duration: 2.2)) { built = 1 }
                try? await Task.sleep(for: .seconds(2.3))
                withAnimation(.easeInOut(duration: 0.6)) { solid = true }
            } else {
                try? await Task.sleep(for: .seconds(0.8))
            }
            withAnimation(.spring(duration: 0.4, bounce: 0.4)) { done = i + 1 }
            try? await Task.sleep(for: .seconds(0.25))
        }
    }
}

/// A mug in profile: the body, the rim, and a wide loop of a handle.
nonisolated struct MugShape: Shape {
    func path(in rect: CGRect) -> Path {
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: rect.minX + x * rect.width, y: rect.minY + y * rect.height)
        }
        var path = Path()
        path.move(to: p(0.12, 0.2))
        path.addLine(to: p(0.16, 0.82))
        path.addQuadCurve(to: p(0.24, 0.9), control: p(0.17, 0.9))
        path.addLine(to: p(0.6, 0.9))
        path.addQuadCurve(to: p(0.68, 0.82), control: p(0.67, 0.9))
        path.addLine(to: p(0.72, 0.2))
        path.addEllipse(in: CGRect(origin: p(0.12, 0.15), size: CGSize(width: rect.width * 0.6, height: rect.height * 0.1)))
        path.move(to: p(0.7, 0.34))
        path.addCurve(to: p(0.68, 0.74), control1: p(1.0, 0.3), control2: p(1.0, 0.8))
        path.move(to: p(0.7, 0.44))
        path.addCurve(to: p(0.69, 0.64), control1: p(0.87, 0.42), control2: p(0.87, 0.67))
        return path
    }
}

// MARK: - 3. Connect

struct ConnectScene: View {
    @Environment(AppModel.self) private var model
    @State private var key = ""
    @State private var keyMessage: String?
    @State private var confirmInstall = false

    var body: some View {
        VStack(spacing: 22) {
            VStack(spacing: 6) {
                Text(allSet ? "You're all set." : "Two things, and you're ready.")
                    .font(.system(size: 32, weight: .regular))
                    .contentTransition(.opacity)
                Text(model.cad.isKernel
                     ? "Athena needs models to think with. It builds the part itself."
                     : "Athena needs models to think with, and Fusion to build in.")
                    .font(.system(size: 17))
                    .foregroundStyle(Color(white: 0.3))
            }
            HStack(alignment: .top, spacing: 18) {
                SetupCard(number: 1, title: "Models", symbol: "sparkles", done: modelsReady) {
                    if modelsReady {
                        Text("Your NVIDIA key is set. Models run in the cloud.")
                            .foregroundStyle(Color(white: 0.35))
                    } else {
                        Text("Paste a free NVIDIA API key.")
                            .foregroundStyle(Color(white: 0.35))
                        SecureField("nvapi-…", text: $key)
                            .textFieldStyle(.roundedBorder)
                            .onSubmit(saveKey)
                        HStack {
                            Link("Get a key", destination: URL(string: "https://build.nvidia.com")!)
                            Spacer()
                            Button(action: saveKey) { Text("Save").font(baseFont) }
                                .disabled(!key.hasPrefix("nvapi-"))
                        }
                        if let message = keyMessage {
                            Text(message).font(.system(size: 14)).foregroundStyle(.orange)
                        }
                    }
                }
                SetupCard(number: 2, title: model.cad.isKernel ? "CAD" : "Fusion",
                          symbol: "cube", done: fusionReady) {
                    if model.cad.isKernel {
                        // Athena's own CAD: nothing to open and nothing to
                        // install into. The only thing that can be missing is
                        // the kernel itself.
                        Text(model.cad.kernelFound
                             ? "Athena's own CAD is ready. Nothing else has to be open."
                             : "Athena's own CAD was not found on this Mac.")
                            .foregroundStyle(Color(white: 0.35))
                        if !model.cad.kernelFound {
                            Text(model.cad.hint)
                                .font(.system(size: 14))
                                .foregroundStyle(Color(white: 0.45))
                                .textSelection(.enabled)
                            Button { model.chooseCAD("fusion") } label: {
                                Text("Use Fusion Instead").font(baseFont)
                            }
                        }
                    } else if fusionReady {
                        Text("Fusion is connected and listening.")
                            .foregroundStyle(Color(white: 0.35))
                    } else {
                        Step(n: 1, text: "Open Autodesk Fusion with a design open.",
                             done: model.fusion.responded)
                        Step(n: 2, text: "Point Athena's add-in at this app.", done: model.fusion.matches) {
                            Button { confirmInstall = true } label: { Text("Install").font(baseFont) }
                        }
                        Step(n: 3, text: "In Fusion: Utilities › Add-Ins › Athena Action Runner › Run.",
                             done: model.fusion.responded && model.fusion.matches)
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.mini)
                            Text("Checking every few seconds…")
                                .font(.system(size: 14))
                                .foregroundStyle(Color(white: 0.45))
                        }
                    }
                }
            }
        }
        .padding(.horizontal, 40)
        .animation(.spring(duration: 0.5), value: modelsReady)
        .animation(.spring(duration: 0.5), value: fusionReady)
        .task {
            while !Task.isCancelled {
                model.refreshStatus()
                try? await Task.sleep(for: .seconds(3))
            }
        }
        .confirmationDialog("Point Fusion's add-in at this app?", isPresented: $confirmInstall) {
            Button("Install Add-in") { model.installAddin() }
        } message: {
            Text("This replaces the installed Athena Action Runner with the copy in \(model.root). Then, in Fusion, Stop and Run it from Utilities › Add-Ins.")
        }
    }

    private var modelsReady: Bool { model.keyOK }
    /// The CAD half of being ready: Athena's own kernel found, or Fusion's
    /// add-in watching this folder and answering.
    private var fusionReady: Bool {
        model.cad.isKernel ? model.cad.kernelFound
                           : model.fusion.matches && model.fusion.responded
    }
    private var allSet: Bool { modelsReady && fusionReady }

    private func saveKey() {
        guard key.hasPrefix("nvapi-") else { return }
        keyMessage = model.saveAPIKey(key)
        key = ""
    }
}

struct SetupCard<Content: View>: View {
    let number: Int
    let title: String
    let symbol: String
    let done: Bool
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                ZStack {
                    Circle().fill(done ? Color.green : Color(white: 0.11)).frame(width: 30, height: 30)
                    Image(systemName: done ? "checkmark" : symbol)
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(.white)
                        .contentTransition(.symbolEffect(.replace))
                }
                .symbolEffect(.bounce, value: done)
                Text(title).font(.system(size: 19, weight: .semibold))
                Spacer()
                Text(done ? "Done" : "Step \(number)")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(done ? .green : Color(white: 0.45))
            }
            content
            Spacer(minLength: 0)
        }
        .padding(20)
        .frame(width: 320, height: 250, alignment: .topLeading)
        .background(.white.opacity(0.92), in: .rect(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).strokeBorder(done ? Color.green.opacity(0.5) : .clear, lineWidth: 1.5))
        .shadow(color: .black.opacity(0.1), radius: 26, y: 14)
    }
}

private struct Step<Trailing: View>: View {
    let n: Int
    let text: String
    let done: Bool
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: done ? "checkmark.circle.fill" : "\(n).circle")
                .foregroundStyle(done ? .green : Color(white: 0.4))
            Text(text).foregroundStyle(Color(white: done ? 0.5 : 0.2))
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 4)
            if !done { trailing }
        }
        .font(.system(size: 15))
    }
}

extension Step where Trailing == EmptyView {
    init(n: Int, text: String, done: Bool) {
        self.init(n: n, text: text, done: done) { EmptyView() }
    }
}

// MARK: - 4. Start

struct StartScene: View {
    let finish: (OnboardingView.Start) -> Void
    @State private var brief = ""
    @State private var appeared = false
    @FocusState private var focused: Bool
    private let ideas: [(String, String)] = [
        ("cup.and.saucer", "A coffee mug my father can hold — he has arthritis"),
        ("shippingbox", "A hinged box for earrings, 3D printed"),
        ("gearshape.2", "Three meshing spur gears on a base plate"),
        ("iphone", "A phone stand for my desk, 70° viewing angle"),
    ]

    var body: some View {
        VStack(spacing: 22) {
            Text("What will you design first?")
                .font(.system(size: 36, weight: .regular))
            HStack(spacing: 10) {
                TextField("Describe a part…", text: $brief)
                    .textFieldStyle(.plain)
                    .font(.system(size: 18))
                    .focused($focused)
                    .onSubmit { if !brief.isEmpty { finish(.brief(brief)) } }
                Button {
                    finish(.brief(brief))
                } label: {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(.white)
                        .frame(width: 32, height: 32)
                        .background(Color(white: brief.isEmpty ? 0.75 : 0.11), in: .circle)
                }
                .buttonStyle(.plain)
                .disabled(brief.isEmpty)
            }
            .padding(.leading, 20)
            .padding(.trailing, 8)
            .padding(.vertical, 8)
            .frame(width: 560)
            .background(.white, in: .capsule)
            .shadow(color: .black.opacity(0.12), radius: 24, y: 12)

            LazyVGrid(columns: [GridItem(.fixed(275)), GridItem(.fixed(275))], spacing: 10) {
                ForEach(Array(ideas.enumerated()), id: \.offset) { i, idea in
                    Button {
                        finish(.brief(idea.1))
                    } label: {
                        HStack(alignment: .top, spacing: 10) {
                            Image(systemName: idea.0)
                                .font(.system(size: 15))
                                .frame(width: 20)
                            Text(idea.1)
                                .multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 0)
                        }
                        .font(.system(size: 15))
                        .padding(14)
                        .frame(maxWidth: .infinity, minHeight: 64, alignment: .topLeading)
                        .background(.white.opacity(0.8), in: .rect(cornerRadius: 14))
                        .contentShape(.rect)
                    }
                    .buttonStyle(.plain)
                    .opacity(appeared ? 1 : 0)
                    .offset(y: appeared ? 0 : 16)
                    .animation(.spring(duration: 0.5).delay(0.08 * Double(i)), value: appeared)
                }
            }
            .frame(width: 560)

            Button {
                finish(.demo)
            } label: {
                Label("Or watch a demo run first — no setup needed", systemImage: "play.circle")
                    .font(.system(size: 15, weight: .medium))
            }
            .buttonStyle(.plain)
            .foregroundStyle(Color(white: 0.3))
        }
        .onAppear {
            appeared = true
            focused = true
        }
    }
}
