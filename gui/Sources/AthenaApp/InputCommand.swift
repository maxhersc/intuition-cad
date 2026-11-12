import Foundation

extension AppModel {
    /// The bridge's `input` command for one message: the text, the picture that
    /// goes with it and what it is, and the board.
    func inputCommand(text: String, history: [[String: String]], demo: Bool, session: UUID,
                      reference: ReferenceImage?, board: Board? = nil) -> [String: Any] {
        var command: [String: Any] = [
            "cmd": "input", "session": session.uuidString, "text": text,
            "history": history, "demo": demo,
        ]
        if let reference {
            command["image"] = reference.path
            command["image_kind"] = reference.kind
        }
        // The board's words travel whichever picture holds the slot: an
        // annotation wins the picture, and the user keeps their notes.
        if let board, let wire = board.wire { command["board"] = wire }
        return command
    }
}
