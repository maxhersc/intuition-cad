import Foundation

// MARK: - The board, in the app
//
// What the model does with the board: which is current, how the sheet is opened
// and closed, and how it travels with a message. The data is `Board.swift`, the
// pixels `BoardRender.swift`, the pointer rules `BoardEditor.swift` and the sheet
// `BoardView.swift`; the picture's place among the other pictures a message can
// carry is `reference(forDesignAt:)` in `CanvasModel.swift`.

/// The sheet's working copy. It reaches the design only through
/// `AppModel.finishBoardEditing`, so closing the sheet any other way changes
/// nothing (CANVAS.md's cancel rule).
struct BoardEditing: Identifiable {
    let id = UUID()
    var board: Board
}

extension Board {
    /// The board as `gui_bridge.py` takes it (`input.board`, the JSON of
    /// CANVAS_BOARD.md section 3): exactly the keys `Board` encodes, with no
    /// photo bytes and no history. Nil for a blank board, which sends nothing.
    var wire: [String: Any]? {
        guard !isBlank, let data = try? JSONEncoder().encode(self),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return nil }
        return object
    }

    /// What the composer's chip says.
    var summary: String {
        let notes = items.filter { $0.kind == .note }.count
        var parts = [notes == 1 ? "1 note" : "\(notes) notes"]
        if !links.isEmpty { parts.append(links.count == 1 ? "1 line" : "\(links.count) lines") }
        return parts.joined(separator: ", ")
    }
}

extension AppModel {
    /// The board of the design on screen, or of the one being drafted.
    var currentBoard: Board? {
        selected?.board ?? (selection == nil ? draftBoard : nil)
    }

    private func store(board: Board?) {
        if let id = selection, let i = index(of: id) {
            designs[i].board = board
            scheduleSave()
        } else if selection == nil {
            draftBoard = board
        }
    }

    /// Open the sheet on this design's board (a blank one if it has none).
    func openBoard() {
        if currentAttachment != nil {
            composerNotice = "Remove the reference photo first — a design takes one reference at a time."
            return
        }
        if !currentCanvases.isEmpty {
            composerNotice = "Remove the sketch first — a sketch can't go with the board yet."
            return
        }
        composerNotice = nil
        boardEditing = BoardEditing(board: currentBoard ?? Board())
    }

    /// Done: keep what was put on the board. A board with nothing on it is not
    /// kept, so opening the sheet and closing it again leaves the design as it was.
    func finishBoardEditing(_ board: Board) {
        store(board: board.isBlank ? nil : board)
        boardEditing = nil
    }

    func removeBoard() {
        store(board: nil)
    }
}
