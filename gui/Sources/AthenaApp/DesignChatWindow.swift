import SwiftUI

/// One design's conversation in a window of its own ("Open in New Window" in
/// a sidebar row's "…" menu). It shows the design it was opened for whatever
/// the main window does; while it is in front `AppModel.selection` is that
/// design, so the message box, drawing and the rest act on it.
struct DesignChatWindow: View {
    @Environment(AppModel.self) private var model
    @Environment(\.controlActiveState) private var active
    @Environment(\.dismiss) private var dismiss
    let id: Design.ID

    var body: some View {
        Group {
            if let design = model.design(id) {
                ConversationView(design: design)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Ground.chat)
                    .navigationTitle(design.name)
            } else {
                Text("This design is no longer here.")
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .modifier(InsetPanel())
        .containerBackground(Ground.window, for: .window)
        .toolbar { KeepTitleBarHeight() }
        .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
        .onAppear {
            model.detached.insert(id)
            sync()
        }
        .onDisappear {
            model.detached.remove(id)
            if model.keyPopOut == id { model.keyPopOut = nil }
        }
        .onChange(of: active) { sync() }
        // Deleting the design closes its window.
        .onChange(of: model.design(id) == nil) { _, gone in
            if gone { dismiss() }
        }
    }

    private func sync() {
        if active == .key {
            model.keyPopOut = id
            if model.selection != id { model.selection = id }
        } else if model.keyPopOut == id {
            model.keyPopOut = nil
        }
    }
}
