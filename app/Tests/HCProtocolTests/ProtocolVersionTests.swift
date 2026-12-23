import HCProtocol
import Testing

@Test func protocolMajorVersionIsOne() {
    #expect(ProtocolVersion.major == 1)
}

@Test func protocolMinorVersionIsOneInLockstepWithTheBrain() {
    // return-smart v1.13 (F191 v1.12, F063 v1.11); F136: brain PROTOCOL_MINOR (tests/contract/test_directions.py)
    #expect(ProtocolVersion.minor == 13)
}
