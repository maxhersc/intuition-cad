import SwiftUI

/// The design's parameters, each value editable: the person's way into the same
/// recipe the agent edits (`hand_edit.py`, FRONTIER.md 6.10). Return sends the
/// number; the part is rebuilt with no model and the change arrives as an edit
/// with Accept and Reject. A parameter nothing in the recipe sets is refused in
/// words, in the conversation.
struct ParameterList: View {
    @Environment(AppModel.self) private var model
    let design: Design
    @State private var expanded = false

    var body: some View {
        if !design.parameters.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Button(expanded ? "Hide parameters" : "Parameters (\(design.parameters.count))") {
                    withAnimation(.snappy) { expanded.toggle() }
                }
                .buttonStyle(.link)
                if expanded {
                    ForEach(design.parameters, id: \.name) { parameter in
                        ParameterRow(design: design, parameter: parameter)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

struct ParameterRow: View {
    @Environment(AppModel.self) private var model
    let design: Design
    let parameter: Parameter
    @State private var text = ""

    var body: some View {
        HStack {
            Text(parameter.name).font(.system(size: 13, design: .monospaced))
            Spacer()
            TextField("mm", text: $text)
                .textFieldStyle(.roundedBorder)
                .multilineTextAlignment(.trailing)
                .frame(width: 80)
                .disabled(model.busySession != nil)
                .onSubmit {
                    if let value = Double(text), text != parameter.value {
                        model.setParameter(in: design, name: parameter.name, value: value)
                    }
                }
            Text("mm").foregroundStyle(.secondary)
        }
        .onAppear { text = parameter.value }
        .onChange(of: parameter.value) { _, new in text = new }
    }
}
