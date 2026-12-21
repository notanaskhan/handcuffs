import FixtureKit
import SwiftUI

/// The fixture window's content: fixed 900x700 layout (ELEMENTS.md, "Layout").
struct FixtureView: View {
    @Bindable var model: FixtureModel

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            actionRow
            fieldRow
            HStack(spacing: 20) {
                NotesView(model: model).frame(width: 420, height: 200)
                webArea.frame(width: 420, height: 200)
            }
            rowsList
        }
        .padding(20)
        .frame(width: 900, height: 700, alignment: .topLeading)
        .accessibilityHidden(model.isOpaque)
    }

    private var actionRow: some View {
        HStack(spacing: 12) {
            IncrementButtonView(model: model).frame(width: 120, height: 32)
            CounterView(
                value: model.counter, slowAXMilliseconds: model.slowAXMilliseconds, isOpaque: model.isOpaque
            )
            .frame(width: 140, height: 60)
            Button(FixtureCatalog.send.label) { model.send() }
                .accessibilityIdentifier(FixtureCatalog.send.id)
                .accessibilityLabel(FixtureCatalog.send.label)
            Button(FixtureCatalog.delete.label) { model.delete() }
                .accessibilityIdentifier(FixtureCatalog.delete.id)
                .accessibilityLabel(FixtureCatalog.delete.label)
            Button(model.isRenamed ? FixtureCatalog.renamed.label : FixtureCatalog.rename.label) {
                model.toggleRename()
            }
            .accessibilityIdentifier(model.isRenamed ? FixtureCatalog.renamed.id : FixtureCatalog.rename.id)
            .accessibilityLabel(model.isRenamed ? FixtureCatalog.renamed.label : FixtureCatalog.rename.label)
            Text(model.status)
                .frame(minWidth: 120, alignment: .leading)
                .accessibilityIdentifier(FixtureCatalog.status.id)
                .accessibilityLabel(FixtureCatalog.status.label)
        }
        .frame(height: 60)
    }

    private var fieldRow: some View {
        HStack(spacing: 20) {
            TitleFieldView(model: model, text: model.field).frame(width: 220, height: 24)
            SecureField(FixtureCatalog.password.label, text: $model.secret)
                .frame(width: 200)
                .accessibilityIdentifier(FixtureCatalog.password.id)
                .accessibilityLabel(FixtureCatalog.password.label)
            sizePicker
            SearchFieldView(model: model).frame(width: 160, height: 24)
        }
    }

    /// The menu's built-in label escaped the container's `.accessibilityHidden` under `--opaque`, so the Picker
    /// has an empty, hidden label and a plain SwiftUI `Text` (which the container does hide) draws "Size".
    /// An empty label keeps the popup's AX description "Size", not "Size, Size".
    private var sizePicker: some View {
        HStack(spacing: 6) {
            Text(FixtureCatalog.size.label)
            Picker(selection: $model.selection) {
                ForEach(FixtureSize.allCases) { size in Text(size.label).tag(size) }
            } label: {
                EmptyView()
            }
            .pickerStyle(.menu)
            .labelsHidden()
            .accessibilityIdentifier(FixtureCatalog.size.id)
            .accessibilityLabel(FixtureCatalog.size.label)
        }
        .frame(width: 180)
    }

    /// No web view at all in opaque mode; a plain placeholder keeps the layout fixed.
    @ViewBuilder private var webArea: some View {
        if model.isOpaque {
            Rectangle().fill(.quaternary)
        } else {
            WebFormView()
        }
    }

    private var rowsList: some View {
        List(model.rows, selection: $model.selectedRow) { row in
            Text(row.label)
                .accessibilityIdentifier(FixtureCatalog.row(row.number).id)
                .accessibilityLabel(FixtureCatalog.row(row.number).label)
        }
        .frame(width: 860)
        .accessibilityIdentifier(FixtureCatalog.rows.id)
        .accessibilityLabel(FixtureCatalog.rows.label)
    }
}
