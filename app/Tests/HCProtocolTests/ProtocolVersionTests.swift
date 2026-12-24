import HCProtocol
import Testing

@Test func protocolMajorVersionIsOne() {
    #expect(ProtocolVersion.major == 1)
}

@Test func protocolMinorVersionIsOneInLockstepWithTheBrain() {
    // pointer-click v1.13; F191 v1.12 (minorIsTwelve; F063 v1.11); F136: brain PROTOCOL_MINOR (tests/contract/test_directions.py)
    #expect(ProtocolVersion.minor == 22)  // integrations v1.22 (click-identity v1.20, v0.2 v1.19, files v1.18, media v1.17)
}
