import HCProtocol
import Testing

@Test func protocolMajorVersionIsOne() {
    #expect(ProtocolVersion.major == 1)
}

@Test func protocolMinorVersionIsOneInLockstepWithTheBrain() {
    // pointer-click v1.13; F191 v1.12 (minorIsTwelve; F063 v1.11); F136: brain PROTOCOL_MINOR (tests/contract/test_directions.py)
    #expect(ProtocolVersion.minor == 17)  // sys-controls v1.17 (vision-p2 v1.16)
}
