import FixtureKit
import Testing

private func parse(_ args: String...) throws -> FixtureOptions {
    try FixtureOptions.parse(["/path/FixtureApp"] + args)
}

@Test func noFlagsGivesDefaults() throws {
    let options = try parse()
    #expect(options == FixtureOptions())
    #expect(!options.lyingSet && !options.opaque && options.slowAXMilliseconds == nil)
    #expect(!options.printElements && !options.payWindow)
}

@Test func argvZeroIsSkipped() throws {
    #expect(try FixtureOptions.parse(["--opaque"]) == FixtureOptions())
    #expect(try FixtureOptions.parse([]) == FixtureOptions())
}

@Test func eachFlag() throws {
    #expect(try parse("--lying-set").lyingSet)
    #expect(try parse("--opaque").opaque)
    #expect(try parse("--print-elements").printElements)
    #expect(try parse("--pay-window").payWindow)  // F186 Rev 3
    #expect(try parse("--slow-ax").slowAXMilliseconds == 300)
    #expect(try parse("--slow-ax=50").slowAXMilliseconds == 50)
}

@Test func combinations() throws {
    let options = try parse("--opaque", "--lying-set", "--slow-ax=75")
    #expect(options == FixtureOptions(lyingSet: true, opaque: true, slowAXMilliseconds: 75))
}

@Test func slowAXIsClamped() throws {
    #expect(try parse("--slow-ax=0").slowAXMilliseconds == 1)
    #expect(try parse("--slow-ax=-7").slowAXMilliseconds == 1)
    #expect(try parse("--slow-ax=99999").slowAXMilliseconds == 5000)
    #expect(try parse("--slow-ax=5000").slowAXMilliseconds == 5000)
    #expect(try parse("--slow-ax=99999999999999999999999").slowAXMilliseconds == 5000)
}

@Test func repeatedFlagsLastWins() throws {
    #expect(try parse("--slow-ax=20", "--slow-ax=40").slowAXMilliseconds == 40)
    #expect(try parse("--slow-ax=20", "--slow-ax").slowAXMilliseconds == 300)
    #expect(try parse("--opaque", "--opaque").opaque)
}

@Test func badValuesAreErrors() {
    #expect(throws: FixtureOptionsError.badValue("--slow-ax=")) { try parse("--slow-ax=") }
    #expect(throws: FixtureOptionsError.badValue("--slow-ax=abc")) { try parse("--slow-ax=abc") }
    #expect(throws: FixtureOptionsError.badValue("--slow-ax=1.5")) { try parse("--slow-ax=1.5") }
}

@Test func spaceSeparatedValueIsAnError() {
    #expect(throws: FixtureOptionsError.unknownArgument("50")) { try parse("--slow-ax", "50") }
}

@Test func unknownFlagsAreErrors() {
    #expect(throws: FixtureOptionsError.unknownArgument("--fast")) { try parse("--fast") }
    #expect(throws: FixtureOptionsError.unknownArgument("--opaque=1")) { try parse("--opaque=1") }
    #expect(throws: FixtureOptionsError.unknownArgument("--")) { try parse("--") }
    #expect(throws: FixtureOptionsError.unknownArgument("-x")) { try parse("-x") }
}

@Test func errorsDescribeThemselves() {
    #expect(FixtureOptionsError.unknownArgument("--fast").description.contains("--fast"))
    #expect(FixtureOptionsError.badValue("--slow-ax=").description.contains("--slow-ax"))
    #expect(FixtureOptions.usage.contains("--lying-set"))
}

@Test func appKitArgumentsAreIgnored() throws {
    #expect(try parse("-psn_0_12345", "--opaque").opaque)
    let options = try parse("-NSDocumentRevisionsDebugMode", "YES", "-AppleLanguages", "(en)", "--lying-set")
    #expect(options == FixtureOptions(lyingSet: true))
}

@Test func appKitSkipNeverSwallowsAFlag() throws {
    #expect(try parse("-NSFoo", "--opaque").opaque)
    #expect(try parse("-AppleBar", "--slow-ax=9").slowAXMilliseconds == 9)
    #expect(try parse("--lying-set", "-NSFoo").lyingSet)
}
