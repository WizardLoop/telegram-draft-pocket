#if canImport(UIKit)
import XCTest
import UIKit
import RichTextEditorCore
@testable import RichTextEditorUIKit
@testable import RichTextEngineEditor
import RichTextInputDecUpstream

final class DocumentTextSelectionTests: XCTestCase {
    private func tableDocument() -> Document {
        let first = Cell(id: BlockID("cell-left"), blocks: [.paragraph(ParagraphBlock(id: BlockID("left"), runs: [TextRun(text: "left")]))])
        let second = Cell(id: BlockID("cell-right"), blocks: [.paragraph(ParagraphBlock(id: BlockID("right"), runs: [TextRun(text: "abcde")]))])
        let table = TableBlock(id: BlockID("table"), columns: [ColumnSpec(width: 100), ColumnSpec(width: 100)],
                               rows: [Row(id: BlockID("row"), cells: [first, second])])
        return Document(blocks: [.details(DetailsBlock(id: BlockID("details"), title: [TextRun(text: "summary")],
                                                       children: [.table(table)], expanded: true))])
    }

    func testNativeLegacyCellCaretRestoresAndTypesInTheSameCell() throws {
        let editor = RichTextEditorView(frame: CGRect(x: 0, y: 0, width: 320, height: 400))
        let document = tableDocument()
        editor.document = document
        let global = try XCTUnwrap(PositionResolver.globalPosition(of: .paragraph(BlockID("right")), offset: 2,
                                                                  in: DocumentTree.build(from: document)))
        editor.canvas.setSelectionForTesting(anchor: global, head: global)
        let captured = try XCTUnwrap(editor.documentTextSelection)
        XCTAssertEqual(captured.start, .init(ref: .paragraph(BlockID("right")), offset: 2, affinity: .downstream))
        editor.document = Document(blocks: [.paragraph(ParagraphBlock(id: BlockID("other"), runs: [TextRun(text: "other")]))])
        editor.document = document
        XCTAssertTrue(editor.setDocumentTextSelection(captured))
        XCTAssertEqual(editor.canvas.canonicalSelection.head.utf16Offset, global)
        editor.canvas.insertText("X")
        XCTAssertEqual(editor.document.runs(for: .paragraph(BlockID("right")))?.map(\.text).joined(), "abXcde")
        XCTAssertEqual(editor.document.runs(for: .paragraph(BlockID("left")))?.map(\.text).joined(), "left")
    }

    func testReversedNativeLegacyRangeKeepsBothEndpoints() throws {
        let editor = RichTextEditorView(frame: CGRect(x: 0, y: 0, width: 320, height: 400))
        let document = tableDocument()
        editor.document = document
        let base = try XCTUnwrap(PositionResolver.globalPosition(of: .paragraph(BlockID("right")), offset: 0,
                                                                in: DocumentTree.build(from: document)))
        editor.canvas.setSelectionForTesting(anchor: base + 4, head: base + 1)
        let captured = try XCTUnwrap(editor.documentTextSelection)
        editor.document = document
        XCTAssertTrue(editor.setDocumentTextSelection(captured))
        XCTAssertEqual(editor.canvas.canonicalSelection.anchor.utf16Offset, base + 4)
        XCTAssertEqual(editor.canvas.canonicalSelection.head.utf16Offset, base + 1)
        editor.canvas.insertText("X")
        XCTAssertEqual(editor.document.runs(for: .paragraph(BlockID("right")))?.map(\.text).joined(), "aXe")
    }

    func testInvalidOffsetDoesNotMoveNativeSelection() throws {
        let editor = RichTextEditorView(frame: CGRect(x: 0, y: 0, width: 320, height: 400))
        editor.document = tableDocument()
        let before = editor.canvas.canonicalSelection
        XCTAssertFalse(editor.setDocumentTextSelection(.init(
            start: .init(ref: .paragraph(BlockID("right")), offset: 100),
            end: .init(ref: .paragraph(BlockID("right")), offset: 100)
        )))
        XCTAssertEqual(editor.canvas.canonicalSelection, before)
        editor.canvas.tableSelection = (BlockID("table"), .rows(0 ... 0))
        XCTAssertNil(editor.documentTextSelection)
    }

    @available(iOS 18.4, *)
    func testNativeEngineCaretAffinityAtUnchangedOffset() throws {
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 320, height: 600))
        let controller = UIViewController()
        window.rootViewController = controller
        let editor = RichTextEngineEditorView(frame: CGRect(x: 0, y: 0, width: 320, height: 400))
        controller.view.addSubview(editor)
        window.makeKeyAndVisible()
        defer {
            _ = editor.resignFirstResponder()
            window.isHidden = true
            editor.removeFromSuperview()
        }
        let paragraph = BlockID("affinity-paragraph")
        let document = Document(blocks: [.paragraph(ParagraphBlock(id: paragraph, runs: [TextRun(text: "abcdef")]))])
        editor.document = document
        _ = editor.update(size: editor.bounds.size, insets: .zero, contentMargins: .zero, scrollIndicatorInsets: .zero)
        controller.view.layoutIfNeeded()
        XCTAssertTrue(editor.becomeFirstResponder())
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))

        let position = try XCTUnwrap(editor.engine.position(from: editor.engine.beginningOfDocument, offset: 2))
        editor.engine.selectedTextRange = try XCTUnwrap(editor.engine.textRange(from: position, to: position))
        var selection = try XCTUnwrap(editor.documentTextSelection)
        var observedMissingNativeSelection = false
        editor.onSelectionChange = { [weak editor] in
            if editor?.engine.selectedTextRange == nil { observedMissingNativeSelection = true }
        }
        // The offsets stay fixed. This detects a native controller ignoring an equal range whose
        // endpoints carry a different affinity, and the unsupported optional UIKit setter crash.
        for affinity in [DocumentTextAffinity.upstream, .downstream, .upstream] {
            selection.start.affinity = affinity
            selection.end.affinity = affinity
            XCTAssertTrue(editor.setDocumentTextSelection(selection))
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
            let expected: UITextStorageDirection = affinity == .upstream ? .backward : .forward
            let actualRange = try XCTUnwrap(editor.engine.selectedTextRange)
            XCTAssertEqual(editor.engine.nativeSelectionAffinity, expected)
            XCTAssertEqual(try XCTUnwrap(actualRange.start as? IDRichTextPosition).affinity, expected)
            XCTAssertEqual(try XCTUnwrap(actualRange.end as? IDRichTextPosition).affinity, expected)
            XCTAssertEqual(editor.engine.offset(from: editor.engine.beginningOfDocument, to: actualRange.start), 2)
            XCTAssertEqual(editor.engine.offset(from: editor.engine.beginningOfDocument, to: actualRange.end), 2)
            XCTAssertEqual(editor.documentTextSelection, selection)
            XCTAssertFalse(observedMissingNativeSelection)
            XCTAssertEqual(editor.document.runs(for: .paragraph(paragraph))?.map(\.text).joined(), "abcdef")
        }

        // A contradictory caret is refused before mutation, retaining the actual upstream endpoint.
        var invalid = selection
        invalid.end.affinity = .downstream
        XCTAssertFalse(editor.setDocumentTextSelection(invalid))
        XCTAssertEqual(editor.documentTextSelection, selection)
        XCTAssertEqual(editor.engine.nativeSelectionAffinity, .backward)

        _ = editor.resignFirstResponder()
        editor.document = Document(blocks: [.paragraph(ParagraphBlock(id: BlockID("other"), runs: [TextRun(text: "other")]))])
        editor.document = document
        XCTAssertTrue(editor.setDocumentTextSelection(selection))
        XCTAssertTrue(editor.becomeFirstResponder())
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        XCTAssertEqual(editor.documentTextSelection, selection)
        XCTAssertEqual(editor.engine.nativeSelectionAffinity, .backward)
        editor.engine.insertText("X")
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        XCTAssertEqual(editor.document.runs(for: .paragraph(paragraph))?.map(\.text).joined(), "abXcdef")
    }

}
#endif
