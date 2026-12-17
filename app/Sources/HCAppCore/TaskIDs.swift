/// F180 (Rev 2 R6): task ids are minted by the app: `tsk_` + 20 ASCII letters or digits from the system's
/// cryptographic generator, so the brain can tell tasks apart (and refuse a duplicate) without trusting order.
/// Tests use a counting fake that lives only in the test target.
public protocol TaskIDSource: AnyObject {
    func next() -> String
}

public final class RandomTaskIDs: TaskIDSource {
    static let alphabet = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
    public static let length = 20

    public init() {}

    public func next() -> String {
        var generator = SystemRandomNumberGenerator()
        var id = "tsk_"
        for _ in 0..<Self.length {
            id.append(Self.alphabet[Int.random(in: 0..<Self.alphabet.count, using: &generator)])
        }
        return id
    }
}
