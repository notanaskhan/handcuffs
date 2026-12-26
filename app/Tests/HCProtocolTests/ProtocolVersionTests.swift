import HCProtocol
import Testing

@Test func protocolMajorVersionIsOne() {
    #expect(ProtocolVersion.major == 1)
}

@Test func protocolMinorVersionIsOneInLockstepWithTheBrain() {
    // pointer-click v1.13; F191 v1.12 (minorIsTwelve; F063 v1.11); F136: brain PROTOCOL_MINOR (tests/contract/test_directions.py)
    // native map v1.29, map choose / set v1.28, map beyond / view v1.27, lists v1.26, live map v1.25 (stale_why v1.24)
    #expect(ProtocolVersion.minor == 29)
}
