import HCProtocol
import Testing

@Test func protocolMajorVersionIsOne() {
    #expect(ProtocolVersion.major == 1)
}

@Test func protocolMinorVersionIsOneInLockstepWithTheBrain() {
    // F102 v1.7 (F053 v1.5, F058 v1.6); F136: brain PROTOCOL_MINOR (tests/contract/test_directions.py)
    #expect(ProtocolVersion.minor == 11)
}
