import HCProtocol
import Testing

@Test func protocolMajorVersionIsOne() {
    #expect(ProtocolVersion.major == 1)
}

@Test func protocolMinorVersionIsOneInLockstepWithTheBrain() {
    #expect(ProtocolVersion.minor == 5)  // F053 v1.5; F136: brain PROTOCOL_MINOR (tests/contract/test_directions.py)
}
