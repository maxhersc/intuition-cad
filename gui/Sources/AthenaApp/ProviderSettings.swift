import SwiftUI

// MARK: - Settings > Models: the providers, their keys, and a way to add one
//
// PROVIDERS.md, stage 3. The list is the pipeline's (`provider_store.py`): this
// file draws it and sends changes back as commands, and never holds a key. A
// key typed here is sent once and the field is cleared; the pipeline says only
// whether one is `set`, comes from the environment (`env`), is `none`, or is
// `not_needed`. The message box's picker (`ComposerControls.swift`) offers the
// models of every provider that is ready.

/// One model a provider offers. `effort` is set for Claude's three levels.
struct ProviderModel: Equatable, Identifiable {
    var id: String
    var effort: String?
}

/// One provider in the list, as the pipeline describes it.
struct ProviderEntry: Equatable, Identifiable {
    var id: String
    var name: String
    var kind: String
    var baseURL: String
    var builtin: Bool
    var needsKey: Bool
    /// "set" (saved here), "env" (in the environment or `.env`), "none" (needed
    /// and missing) or "not_needed".
    var key: String
    var ready: Bool
    /// The models the person ticked: what the message box's menu offers.
    var models: [ProviderModel]
    /// What the host offers that can chat (`provider_store.compatible`), to tick from.
    var available: [String]

    init?(json: [String: Any]) {
        guard let id = json["id"] as? String, let name = json["name"] as? String else { return nil }
        self.id = id
        self.name = name
        kind = json["kind"] as? String ?? "openai"
        baseURL = json["base_url"] as? String ?? ""
        builtin = json["builtin"] as? Bool ?? false
        needsKey = json["needs_key"] as? Bool ?? true
        key = json["key"] as? String ?? "none"
        ready = json["ready"] as? Bool ?? false
        models = (json["models"] as? [[String: Any]] ?? []).compactMap { raw in
            guard let mid = raw["id"] as? String else { return nil }
            return ProviderModel(id: mid, effort: raw["effort"] as? String)
        }
        available = json["available"] as? [String] ?? []
    }

    /// The checklist: what the host offers, then any ticked model it does not
    /// list (one typed by hand), so every ticked model can be unticked.
    var choices: [String] {
        let offered = Set(available)
        return available + models.map(\.id).filter { !offered.contains($0) }
    }

    func isChosen(_ name: String) -> Bool { models.contains { $0.id == name } }

    /// The whole choice after one box is ticked or unticked: what is sent.
    func choice(toggling name: String, on: Bool) -> [String] {
        models.map(\.id).filter { $0 != name } + (on ? [name] : [])
    }

    /// What the key row says, in words.
    var keyDetail: String {
        switch key {
        case "set": "A key is saved."
        case "env": "A key is set in the environment or the .env file."
        case "not_needed": needsKey ? "" : "No key needed. Add one only if the server asks for it."
        default: "No key yet. Paste one below."
        }
    }

    /// Whether a run could use it: there is a key where one is needed.
    var hasKey: Bool { key != "none" }
}

/// The pipeline's answer to the last change, shown under the provider it is about.
struct ProviderResult: Equatable {
    var ok: Bool
    var message: String
    var id: String?
}

extension AppModel {
    func saveProviderKey(_ id: String, _ key: String) {
        let trimmed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        bridge.send(["cmd": "provider_edit", "id": id, "key": trimmed])
    }

    func removeProviderKey(_ id: String) {
        bridge.send(["cmd": "provider_edit", "id": id, "clear_key": true])
    }

    func removeProvider(_ id: String) {
        bridge.send(["cmd": "provider_remove", "id": id])
    }

    func refreshProviderModels(_ id: String) {
        bridge.send(["cmd": "provider_refresh", "id": id])
    }

    /// Add a model by name to a provider whose host did not list it: it is ticked.
    func addProviderModel(_ provider: ProviderEntry, _ name: String) {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        setProviderModels(provider, provider.models.map(\.id) + [trimmed])
    }

    /// Say which of a provider's models are in the model menu.
    func setProviderModels(_ provider: ProviderEntry, _ ids: [String]) {
        bridge.send(["cmd": "provider_edit", "id": provider.id, "models": ids])
    }

    func toggleProviderModel(_ provider: ProviderEntry, _ name: String, on: Bool) {
        setProviderModels(provider, provider.choice(toggling: name, on: on))
    }

    func addProvider(name: String, baseURL: String, key: String) {
        var command: [String: Any] = ["cmd": "provider_add", "name": name.trimmingCharacters(in: .whitespacesAndNewlines),
                                      "base_url": baseURL.trimmingCharacters(in: .whitespacesAndNewlines)]
        let trimmed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty { command["key"] = trimmed }
        bridge.send(command)
    }

    /// The Anthropic key from the first-launch screen: the same command as the
    /// provider's own row in Settings. Returns what to tell the person; the
    /// pipeline answers with `provider`, which carries whether a key is there.
    func saveAPIKey(_ key: String) -> String {
        let trimmed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "Nothing to save." }
        saveProviderKey("anthropic", trimmed)
        return "Saved."
    }
}

// MARK: Drawing

/// A text field in Settings' own look: a tinted rounded box with a hairline.
private struct SettingsField: ViewModifier {
    func body(content: Content) -> some View {
        content
            .textFieldStyle(.plain)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(Color.primary.opacity(0.05), in: .rect(cornerRadius: 6, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(Ground.line, lineWidth: 1))
    }
}

extension View {
    fileprivate func settingsField() -> some View { modifier(SettingsField()) }
}

/// One provider: its name and mark, a place for its key and, for a provider
/// that serves its models by address, the list and a way to refresh it.
struct ProviderCard: View {
    @Environment(AppModel.self) private var model
    let provider: ProviderEntry
    @State private var key = ""
    @State private var modelName = ""
    @State private var filter = ""

    private var result: ProviderResult? {
        model.providerResult.flatMap { $0.id == provider.id ? $0 : nil }
    }

    var body: some View {
        SettingsCard(footer: provider.kind == "anthropic" ? "Get a key at console.anthropic.com."
                                                         : provider.baseURL) {
            SettingLine(title: provider.name, detail: summary) {
                HStack(spacing: 10) {
                    StatusMark(ok: provider.ready)
                    if !provider.builtin {
                        Button("Remove", role: .destructive) { model.removeProvider(provider.id) }
                    }
                }
            }
            VStack(alignment: .leading, spacing: 8) {
                if !provider.keyDetail.isEmpty {
                    Text(provider.keyDetail).font(.system(size: 13)).foregroundStyle(.secondary)
                }
                HStack(spacing: 10) {
                    SecureField("Key", text: $key, prompt: Text(provider.key == "set" ? "Replace the key" : "Paste a key"))
                        .settingsField()
                        .onSubmit(save)
                    Button("Save Key", action: save)
                        .disabled(key.trimmingCharacters(in: .whitespaces).isEmpty)
                    if provider.key == "set" {
                        Button("Remove Key") { model.removeProviderKey(provider.id) }
                    }
                }
            }
            if provider.kind != "anthropic" {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 10) {
                        Text(modelsLine).font(.system(size: 13)).foregroundStyle(.secondary)
                        Spacer(minLength: 8)
                        Button("Refresh Models") { model.refreshProviderModels(provider.id) }
                            .disabled(!provider.hasKey)
                    }
                    if !provider.choices.isEmpty { checklist }
                    HStack(spacing: 10) {
                        TextField("Model name", text: $modelName, prompt: Text("Add a model by name"))
                            .settingsField()
                            .onSubmit(addModel)
                        Button("Add Model", action: addModel)
                            .disabled(modelName.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
            if let result, !result.message.isEmpty {
                Text(result.message).font(.system(size: 13)).foregroundStyle(.secondary)
            }
        }
    }

    private var summary: String {
        if provider.ready { return "Ready: the models you ticked are in the model menu." }
        if !provider.hasKey { return "Add a key to use it." }
        if !provider.available.isEmpty { return "Tick the models you want in the model menu." }
        return "Refresh to list its models, or add one by name."
    }

    private var modelsLine: String {
        let chosen = provider.models.count
        if provider.available.isEmpty && chosen == 0 { return "No models yet." }
        let offered = provider.available.count
        return "\(chosen) of \(offered) chat model\(offered == 1 ? "" : "s") in the model menu. "
            + "Embedding, image and speech models are left out."
    }

    private var shown: [String] {
        let words = filter.lowercased().split(separator: " ")
        return provider.choices.filter { name in words.allSatisfy { name.lowercased().contains($0) } }
    }

    /// The host's chat models, each a check box: ticked ones are in the menu.
    private var checklist: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                if provider.choices.count > 8 {
                    TextField("Filter", text: $filter, prompt: Text("Filter the list")).settingsField()
                }
                Button("Select All") {
                    model.setProviderModels(provider, provider.models.map(\.id) + shown.filter { !provider.isChosen($0) })
                }
                .disabled(shown.allSatisfy(provider.isChosen))
                Button("Select None") {
                    model.setProviderModels(provider, provider.models.map(\.id).filter { !shown.contains($0) })
                }
                .disabled(!shown.contains(where: provider.isChosen))
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    ForEach(shown, id: \.self) { name in
                        Toggle(isOn: Binding(get: { provider.isChosen(name) },
                                             set: { model.toggleProviderModel(provider, name, on: $0) })) {
                            Text(name).font(.system(size: 13)).lineLimit(1).truncationMode(.middle)
                        }
                        .toggleStyle(.checkbox)
                        .tint(.primary)
                        .accessibilityLabel("Show \(name) in the model menu")
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 220)
        }
    }

    private func save() {
        model.saveProviderKey(provider.id, key)
        key = ""
    }

    private func addModel() {
        model.addProviderModel(provider, modelName)
        modelName = ""
    }
}

/// A new provider: any server that speaks the OpenAI chat API.
struct AddProviderCard: View {
    @Environment(AppModel.self) private var model
    let title: String
    @State private var name = ""
    @State private var address = ""
    @State private var key = ""

    var body: some View {
        SettingsCard(header: title,
                     footer: "Any server that speaks the OpenAI API: a hosted service, LM Studio, vLLM, a company gateway. The address is its base URL, up to /v1. Leave the key empty for a server that needs none.") {
            VStack(alignment: .leading, spacing: 8) {
                TextField("Name", text: $name, prompt: Text("Name, like My Gateway")).settingsField()
                TextField("Address", text: $address, prompt: Text("https://api.example.com/v1")).settingsField()
                HStack(spacing: 10) {
                    SecureField("Key", text: $key, prompt: Text("Key (optional)")).settingsField()
                    Button("Add Provider") {
                        model.addProvider(name: name, baseURL: address, key: key)
                    }
                    .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty || !address.hasPrefix("http"))
                }
            }
            if let result = model.providerResult, result.id == nil, !result.message.isEmpty {
                Text(result.message).font(.system(size: 13)).foregroundStyle(.secondary)
            }
        }
        // The fields are cleared only once the pipeline says the provider was
        // added: a refused one keeps what was typed so it can be corrected.
        .onChange(of: model.providerResult) { _, result in
            if let result, result.ok, result.message.hasPrefix("Added ") { name = ""; address = ""; key = "" }
        }
    }
}
