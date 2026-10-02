import AppKit
import SwiftUI

struct SettingsView: View {
    var body: some View {
        TabView {
            Tab("General", systemImage: "gearshape") { GeneralSettings() }
            Tab("Models", systemImage: "cpu") { ModelSettings() }
            Tab("CAD", systemImage: "cube") { FusionSettings() }
        }
        .frame(width: 560, height: 400)
        .scenePadding()
    }
}

private struct GeneralSettings: View {
    @Environment(AppModel.self) private var model
    @AppStorage("projectPath") private var projectPath = ""
    @AppStorage("pythonPath") private var pythonPath = ""

    var body: some View {
        @Bindable var model = model
        Form {
            Section {
                LabeledContent("Project folder") {
                    HStack {
                        Text(model.projectPath).truncationMode(.middle).lineLimit(1)
                            .foregroundStyle(.secondary)
                        Button("Choose…") { choose(directory: true) { projectPath = $0 } }
                    }
                }
                LabeledContent("Python") {
                    HStack {
                        Text(model.pythonPath).truncationMode(.middle).lineLimit(1)
                            .foregroundStyle(.secondary)
                        Button("Choose…") { choose(directory: false) { pythonPath = $0 } }
                    }
                }
                HStack {
                    Spacer()
                    if !projectPath.isEmpty || !pythonPath.isEmpty {
                        Button("Use Defaults") {
                            projectPath = ""
                            pythonPath = ""
                            model.startBridge()
                        }
                    }
                    Button { model.startBridge() } label: { Text("Restart Pipeline").font(baseFont) }
                }
            } footer: {
                Text("The pipeline runs from the project folder. When building in Fusion, its add-in has to watch that same folder.")
                    .foregroundStyle(.secondary)
            }
            Section {
                Toggle("Keep the Mac awake while a design runs", isOn: $model.keepAwake)
            } footer: {
                Text("Runs take a long time. A Mac that sleeps mid-run loses the run.")
                    .foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
    }

    private func choose(directory: Bool, then set: @escaping (String) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = directory
        panel.canChooseFiles = !directory
        panel.allowsMultipleSelection = false
        panel.showsHiddenFiles = !directory
        if panel.runModal() == .OK, let url = panel.url {
            set(url.path)
            model.startBridge()
        }
    }
}

private struct ModelSettings: View {
    @Environment(AppModel.self) private var model
    @State private var apiKey = ""
    @State private var saved: String?

    var body: some View {
        Form {
            Section {
                if !model.providerShort.isEmpty {
                    LabeledContent("Using", value: model.providerShort)
                }
                LabeledContent("Status") {
                    Label(model.keyOK ? "A key is set" : "No key yet",
                          systemImage: model.keyOK ? "checkmark.circle" : "xmark.circle")
                        .foregroundStyle(model.keyOK ? .green : .secondary)
                }
                SecureField("NVIDIA API key", text: $apiKey, prompt: Text("nvapi-…"))
                HStack {
                    if let saved { Text(saved).foregroundStyle(.secondary) }
                    Spacer()
                    Button("Save Key") {
                        saved = model.saveAPIKey(apiKey)
                        apiKey = ""
                    }
                    .disabled(!apiKey.hasPrefix("nvapi-"))
                }
            } footer: {
                Text("Saved to the .env file in the project folder, where the pipeline reads it. Get a free key at build.nvidia.com.")
                    .foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
    }
}

private struct FusionSettings: View {
    @Environment(AppModel.self) private var model
    @State private var confirmInstall = false

    var body: some View {
        Form {
            Section {
                Picker("Build designs in", selection: Binding(
                    get: { model.cad.backend },
                    set: { model.chooseCAD($0) })) {
                    Text("Athena's own CAD").tag("kernel")
                    Text("Autodesk Fusion").tag("fusion")
                }
                if model.cad.isKernel || !model.cad.kernelFound {
                    row("Athena's CAD is on this Mac", model.cad.kernelFound)
                }
                if !model.cad.kernelFound && !model.cad.hint.isEmpty {
                    Text(model.cad.hint)
                        .font(.system(size: 14))
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                }
            } footer: {
                Text(model.cad.isKernel
                     ? "Athena builds the part itself and draws it in the conversation. Nothing else has to be open."
                     : "Athena builds the part in Fusion, through its add-in.")
                    .foregroundStyle(.secondary)
            }
            if !model.cad.isKernel {
                fusionSections
            }
        }
        .formStyle(.grouped)
        .confirmationDialog("Point Fusion's add-in at this folder?", isPresented: $confirmInstall) {
            Button("Install Add-in") { model.installAddin() }
        } message: {
            Text("This replaces the installed Athena Action Runner with the copy in \(model.root).")
        }
    }

    @ViewBuilder private var fusionSections: some View {
            Section {
                row("Add-in installed", model.fusion.installed)
                row("Watching this project folder", model.fusion.matches)
                row("Fusion has answered", model.fusion.responded)
                if !model.fusion.watching.isEmpty && !model.fusion.matches {
                    LabeledContent("Watching", value: model.fusion.watching.joined(separator: ", "))
                }
            }
            Section {
                HStack {
                    Button { model.refreshStatus() } label: { Text("Check Again").font(baseFont) }
                    Spacer()
                    Button { confirmInstall = true } label: { Text("Point the Add-in Here…").font(baseFont) }
                }
                if let output = model.installOutput {
                    Text(output)
                        .font(.system(size: 14))
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                }
            } footer: {
                Text("After installing, open Fusion and choose Utilities > Add-Ins, select Athena Action Runner, then Stop and Run.")
                    .foregroundStyle(.secondary)
            }
    }

    private func row(_ title: String, _ ok: Bool) -> some View {
        LabeledContent(title) {
            Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle")
                .foregroundStyle(ok ? .green : .secondary)
        }
    }
}

extension AppModel {
    /// Write the key into the project's `.env`, replacing any earlier one,
    /// then restart the pipeline so it reads it. Returns what to tell the user.
    func saveAPIKey(_ key: String) -> String {
        let trimmed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "Nothing to save." }
        let url = URL(fileURLWithPath: projectPath).appendingPathComponent(".env")
        var lines = (try? String(contentsOf: url, encoding: .utf8))?
            .components(separatedBy: "\n") ?? []
        let entry = "NVIDIA_API_KEY=\(trimmed)"
        if let i = lines.firstIndex(where: { $0.hasPrefix("NVIDIA_API_KEY=") }) {
            lines[i] = entry
        } else {
            lines.insert(entry, at: 0)
        }
        do {
            try lines.joined(separator: "\n").write(to: url, atomically: true, encoding: .utf8)
        } catch {
            return "Couldn't write \(url.path): \(error.localizedDescription)"
        }
        startBridge()
        return "Saved. The pipeline restarted with the new key."
    }
}
