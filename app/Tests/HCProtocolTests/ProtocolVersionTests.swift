import HCProtocol
import Testing

@Test func protocolMajorVersionIsOne() {
    #expect(ProtocolVersion.major == 1)
}

@Test func protocolMinorVersionIsOneInLockstepWithTheBrain() {
    #expect(ProtocolVersion.minor == 3)  // F136: brain PROTOCOL_MINOR (tests/contract/test_directions.py)
}
