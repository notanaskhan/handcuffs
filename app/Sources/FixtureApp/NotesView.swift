import AppKit
import FixtureKit
import SwiftUI

/// The multi-line rich text area (NSTextView, `isRichText`), seeded with made-up text with one bold run.
struct NotesView: NSViewRepresentable {
    let model: FixtureModel

    func makeCoordinator() -> Coordinator { Coordinator(model: model) }

    func makeNSView(context: Context) -> FixtureScrollView {
        let textView = FixtureTextView(frame: NSRect(x: 0, y: 0, width: 400, height: 200))
        textView.isRichText = true
        textView.isEditable = true
        textView.isVerticallyResizable = true
        textView.autoresizingMask = [.width]
        textView.textContainer?.widthTracksTextView = true
        textView.textStorage?.setAttributedString(Self.seed(model.notes))
        textView.delegate = context.coordinator
        textView.setAccessibilityIdentifier(FixtureCatalog.notes.id)
        textView.setAccessibilityLabel(FixtureCatalog.notes.label)

        let scroll = FixtureScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        scroll.documentView = textView
        textView.axHidden = model.isOpaque
        textView.setAccessibilityElement(!model.isOpaque)
        scroll.axHidden = model.isOpaque
        scroll.setAccessibilityElement(!model.isOpaque)
        return scroll
    }

    func updateNSView(_ scroll: FixtureScrollView, context: Context) {}

    /// The notes with `FixtureContent.notesBoldRun` in bold, for rich-text reads.
    static func seed(_ text: String) -> NSAttributedString {
        let body = NSFont.systemFont(ofSize: 14)
        let attributed = NSMutableAttributedString(
            string: text, attributes: [.font: body, .foregroundColor: NSColor.textColor])
        let bold = (text as NSString).range(of: FixtureContent.notesBoldRun)
        if bold.location != NSNotFound {
            attributed.addAttribute(.font, value: NSFont.boldSystemFont(ofSize: 14), range: bold)
        }
        return attributed
    }

    @MainActor final class Coordinator: NSObject, NSTextViewDelegate {
        let model: FixtureModel
        init(model: FixtureModel) { self.model = model }

        func textDidChange(_ notification: Notification) {
            guard let textView = notification.object as? NSTextView else { return }
            model.notes = textView.string
        }
    }
}
