import FixtureKit
import Testing

@MainActor @Test func incrementBumpsTheCounter() {
    let model = FixtureModel(options: FixtureOptions())
    #expect(model.counter == 0)
    model.increment()
    model.increment()
    #expect(model.counter == 2)
}

@MainActor @Test func opaqueFlagReachesTheModel() {
    #expect(FixtureModel(options: FixtureOptions(opaque: true)).isOpaque)
    #expect(!FixtureModel(options: FixtureOptions()).isOpaque)
}

@MainActor @Test func acceptAppliesNormally() {
    let model = FixtureModel(options: FixtureOptions())
    #expect(model.accept("hello"))
    #expect(model.field == "hello")
    #expect(model.allowsAXWrites)
}

@MainActor @Test func lyingSetReportsSuccessButKeepsTheValue() {
    let model = FixtureModel(options: FixtureOptions(lyingSet: true))
    model.field = "typed"
    #expect(model.accept("from AX"))
    #expect(model.field == "typed")
    #expect(!model.allowsAXWrites)
}

@MainActor @Test func slowAXReachesTheModel() {
    #expect(FixtureModel(options: FixtureOptions(slowAXMilliseconds: 42)).slowAXMilliseconds == 42)
    #expect(FixtureModel(options: FixtureOptions()).slowAXMilliseconds == nil)
}

@MainActor @Test func thousandRowsWithStableIds() {
    let first = FixtureModel(options: FixtureOptions())
    let second = FixtureModel(options: FixtureOptions())
    #expect(first.rows.count == 1000)
    #expect(first.rows.map(\.id) == second.rows.map(\.id))
    #expect(first.rows.first?.id == "fx.row.0001")
    #expect(first.rows.first?.number == 1)
    #expect(first.rows.last?.label == "Row 1000")
    #expect(Set(first.rows.map(\.id)).count == 1000)
}

@MainActor @Test func addRowAppendsTheNextRow() {
    let model = FixtureModel(options: FixtureOptions())
    model.addRow()
    #expect(model.rows.count == 1001)
    #expect(model.rows.last?.id == "fx.row.1001")
}

@MainActor @Test func stubsAndRenameChangeOnlyLocalState() {
    let model = FixtureModel(options: FixtureOptions())
    #expect(model.status.isEmpty)
    model.send()
    #expect(model.status == "Sent (stub)")
    model.delete()
    #expect(model.status == "Deleted (stub)")
    model.search()  // F186: Return in fx.search
    #expect(model.status == "Searched (stub)")
    #expect(!model.isRenamed)
    model.toggleRename()
    #expect(model.isRenamed)
    model.toggleRename()
    #expect(!model.isRenamed)
}

@MainActor @Test func launchStateIsMadeUpAndSecretIsEmpty() {
    let model = FixtureModel(options: FixtureOptions())
    #expect(model.secret.isEmpty)
    #expect(model.field.isEmpty)
    #expect(model.selection == .medium)
    #expect(model.notes == FixtureContent.notes)
    #expect(FixtureSize.allCases.map(\.label) == ["Small", "Medium", "Large"])
    #expect(FixtureContent.notes.contains("milk and eggs"))
    #expect(FixtureContent.notesBoldRun == "milk")
}
