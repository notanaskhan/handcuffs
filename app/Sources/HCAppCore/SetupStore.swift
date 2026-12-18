import Foundation

/// F154 (docs/sprints/F154.md § 0.4): the last choice saved in model setup, in the app's settings under one key
/// (`setup.v1`): provider, model and the typed address, separated by `|` (none of the three can hold one). Never
/// a key or a mode. A stored value that no longer validates reads as nothing saved.
public final class SetupStore: @unchecked Sendable {
    public static let key = "setup.v1"
    let settings: SettingsStore
    private let lock = NSLock()

    public init(settings: SettingsStore) { self.settings = settings }

    public func saved() -> ModelChoice? {
        let raw = lock.withLock { settings.string(forKey: Self.key) }
        guard let raw else { return nil }
        let parts = raw.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
        guard parts.count == 3,
            case .success(let choice) = ModelChoice.make(
                provider: parts[0], model: parts[1], address: parts[2])
        else { return nil }
        return choice
    }

    public func save(_ choice: ModelChoice) {
        let value = [choice.provider.id, choice.model, choice.address?.url ?? ""].joined(separator: "|")
        lock.withLock { settings.set(value, forKey: Self.key) }
    }
}
