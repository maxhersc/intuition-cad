import SwiftUI

// MARK: - Skeleton loaders

/// What stands in for something that is still arriving, in place of a
/// spinner: a quiet shape the size of what will come, with a soft highlight
/// sweeping across it. It is made of the ink colour at low opacity, so it reads
/// in the light and in the dark with no colours of its own, and with Reduce
/// Motion it holds still.
struct Skeleton: View {
    var radius: CGFloat = 5
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var phase: CGFloat = -0.6

    var body: some View {
        RoundedRectangle(cornerRadius: radius, style: .continuous)
            .fill(Color.primary.opacity(0.07))
            .overlay {
                if !reduceMotion {
                    LinearGradient(
                        stops: [.init(color: .clear, location: 0),
                                .init(color: Color.primary.opacity(0.07), location: 0.5),
                                .init(color: .clear, location: 1)],
                        startPoint: UnitPoint(x: phase - 0.3, y: 0.5),
                        endPoint: UnitPoint(x: phase + 0.3, y: 0.5))
                    .clipShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
                }
            }
            .onAppear {
                guard !reduceMotion else { return }
                withAnimation(.linear(duration: 1.4).repeatForever(autoreverses: false)) { phase = 1.6 }
            }
            .accessibilityHidden(true)
    }
}

/// A few lines of text-to-come, each a little shorter than the last: for a
/// list or a paragraph still loading.
struct SkeletonLines: View {
    var count = 3
    var height: CGFloat = 10
    var spacing: CGFloat = 9

    var body: some View {
        VStack(alignment: .leading, spacing: spacing) {
            ForEach(0..<count, id: \.self) { row in
                Skeleton(radius: height / 2)
                    .frame(height: height)
                    .padding(.trailing, row == count - 1 ? 90 : CGFloat((row * 37) % 50))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Loading")
    }
}

/// A list of rows still loading: a small square and two lines each, as the
/// Git page's lists are laid out.
struct SkeletonRows: View {
    var count = 4

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            ForEach(0..<count, id: \.self) { _ in
                HStack(spacing: 12) {
                    Skeleton(radius: 7).frame(width: 30, height: 30)
                    VStack(alignment: .leading, spacing: 7) {
                        Skeleton(radius: 4).frame(height: 10).padding(.trailing, 60)
                        Skeleton(radius: 4).frame(height: 8).padding(.trailing, 150)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Loading")
    }
}

/// A short bar beside a button that is working: where a small spinner went.
struct SkeletonPill: View {
    var width: CGFloat = 34
    var height: CGFloat = 8

    var body: some View {
        Skeleton(radius: height / 2)
            .frame(width: width, height: height)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Working")
    }
}

/// A disc, for a mark that is still to come (the stage in progress).
struct SkeletonDisc: View {
    var size: CGFloat = 11

    var body: some View {
        Skeleton(radius: size / 2)
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}
