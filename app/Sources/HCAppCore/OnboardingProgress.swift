/// Onboarding: where the user got to, stored under one settings key so setup resumes after a relaunch (macOS
/// asks to quit and reopen after some grants). Steps, skips, which permissions were asked, and whether setup
/// finished: no secrets, nothing typed or seen. Anything unreadable starts fresh at the welcome step.
public struct OnboardingProgress: Sendable, Equatable {
    public static let defaultsKey = "HCOnboarding"
    static let version = "v1"

    public var step: OnboardingStep = .welcome
    public var skipped: Set<OnboardingStep> = []
    public var asked: Set<Permission> = []
    public var finished = false

    public init() {}

    /// `v1;step=permissions;skipped=speech,model;asked=accessibility;done=0`
    public var encoded: String {
        func list<T: RawRepresentable>(_ items: Set<T>) -> String where T.RawValue == String {
            items.map(\.rawValue).sorted().joined(separator: ",")
        }
        return [
            Self.version, "step=\(step.rawValue)", "skipped=\(list(skipped))", "asked=\(list(asked))",
            "done=\(finished ? 1 : 0)",
        ].joined(separator: ";")
    }

    public init?(decoding text: String?) {
        guard let text, text.utf8.count <= 512 else { return nil }
        let parts = text.split(separator: ";", omittingEmptySubsequences: false).map(String.init)
        guard parts.count == 5, parts[0] == Self.version else { return nil }
        func value(_ index: Int, _ key: String) -> String? {
            let prefix = key + "="
            return parts[index].hasPrefix(prefix) ? String(parts[index].dropFirst(prefix.count)) : nil
        }
        func set<T: RawRepresentable>(_ raw: String) -> Set<T>? where T.RawValue == String {
            guard !raw.isEmpty else { return [] }
            var out: Set<T> = []
            for item in raw.split(separator: ",", omittingEmptySubsequences: false) {
                guard let parsed = T(rawValue: String(item)) else { return nil }
                out.insert(parsed)
            }
            return out
        }
        guard let stepRaw = value(1, "step"), let step = OnboardingStep(rawValue: stepRaw),
            let skippedRaw = value(2, "skipped"), let skipped: Set<OnboardingStep> = set(skippedRaw),
            let askedRaw = value(3, "asked"), let asked: Set<Permission> = set(askedRaw),
            let done = value(4, "done"), done == "0" || done == "1"
        else { return nil }
        self.step = step
        self.skipped = skipped
        self.asked = asked
        finished = done == "1"
    }
}

/// The steps, in order. Each one but the last can be skipped, with its consequence stated.
public enum OnboardingStep: String, CaseIterable, Sendable, Comparable {
    case welcome, intro, permissions, speech, model, practice, done

    public var index: Int { Self.allCases.firstIndex(of: self) ?? 0 }

    public static func < (lhs: Self, rhs: Self) -> Bool { lhs.index < rhs.index }

    var next: OnboardingStep? { index + 1 < Self.allCases.count ? Self.allCases[index + 1] : nil }
    var previous: OnboardingStep? { index > 0 ? Self.allCases[index - 1] : nil }
}
