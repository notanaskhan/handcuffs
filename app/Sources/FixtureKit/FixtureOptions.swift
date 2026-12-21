import Foundation

/// Why the fixture app's arguments were rejected. `@main` prints this and exits 2.
public enum FixtureOptionsError: Error, Equatable, CustomStringConvertible {
    case unknownArgument(String)
    case badValue(String)

    public var description: String {
        switch self {
        case .unknownArgument(let arg): "unknown argument: \(arg)\n\(FixtureOptions.usage)"
        case .badValue(let arg): "bad value: \(arg) (expected --slow-ax=<ms>)\n\(FixtureOptions.usage)"
        }
    }
}

/// Launch flags of the fixture app (ELEMENTS.md, "Launch flags").
public struct FixtureOptions: Equatable, Sendable {
    public static let defaultSlowAXMilliseconds = 300
    public static let slowAXRange = 1...5000
    public static let usage =
        "usage: FixtureApp [--lying-set] [--opaque] [--slow-ax[=<ms>]] [--print-elements] [--pay-window]"
        + " [--buy-window] [--search-window]"

    public var lyingSet: Bool
    public var opaque: Bool
    /// Delay before the counter and Title answer `accessibilityValue`, or nil for no delay.
    public var slowAXMilliseconds: Int?
    public var printElements: Bool
    /// F186 Rev 3: also open the Pay window (a search field and a default "Pay" button).
    public var payWindow: Bool
    /// F186 Rev 4: also open the SwiftUI Buy window (a search field and a `.defaultAction` "Buy" button).
    public var buyWindow: Bool
    /// F186 Rev 4: also open the AppKit Search window (an NSSearchField, nothing that takes Return).
    public var searchWindow: Bool

    public init(
        lyingSet: Bool = false, opaque: Bool = false, slowAXMilliseconds: Int? = nil,
        printElements: Bool = false, payWindow: Bool = false, buyWindow: Bool = false,
        searchWindow: Bool = false
    ) {
        self.searchWindow = searchWindow
        self.payWindow = payWindow
        self.buyWindow = buyWindow
        self.lyingSet = lyingSet
        self.opaque = opaque
        self.slowAXMilliseconds = slowAXMilliseconds
        self.printElements = printElements
    }

    /// Parses `CommandLine.arguments` (argv[0] is skipped). Repeated flags: the last one wins.
    /// AppKit/LaunchServices arguments (`-psn_*`, and `-NS*`/`-Apple*` with their value) are ignored;
    /// a value that starts with `-` is never swallowed as one.
    public static func parse(_ arguments: [String]) throws -> FixtureOptions {
        var options = FixtureOptions()
        var rest = arguments.dropFirst()[...]
        while let arg = rest.popFirst() {
            if arg.hasPrefix("-psn_") { continue }
            if arg.hasPrefix("-NS") || arg.hasPrefix("-Apple") {
                if let next = rest.first, !next.hasPrefix("-") { rest.removeFirst() }
                continue
            }
            switch arg {
            case "--lying-set": options.lyingSet = true
            case "--opaque": options.opaque = true
            case "--print-elements": options.printElements = true
            case "--pay-window": options.payWindow = true
            case "--buy-window": options.buyWindow = true
            case "--search-window": options.searchWindow = true
            case "--slow-ax": options.slowAXMilliseconds = defaultSlowAXMilliseconds
            default:
                guard arg.hasPrefix("--slow-ax=") else { throw FixtureOptionsError.unknownArgument(arg) }
                options.slowAXMilliseconds = try slowAXValue(arg)
            }
        }
        return options
    }

    private static func slowAXValue(_ arg: String) throws -> Int {
        let text = arg.dropFirst("--slow-ax=".count)
        let digits = text.hasPrefix("-") ? text.dropFirst() : text
        guard !digits.isEmpty, digits.allSatisfy({ $0.isASCII && $0.isNumber }) else {
            throw FixtureOptionsError.badValue(arg)
        }
        guard let value = Int(text) else {
            return text.hasPrefix("-") ? slowAXRange.lowerBound : slowAXRange.upperBound
        }
        return min(max(value, slowAXRange.lowerBound), slowAXRange.upperBound)
    }
}
