import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

/// F102 (contract § 1.2, Rev 2 R15): the hello's `permissions.microphone` is the client's real record permission
/// (read once when the hello is built, never a prompt) and `listen_status` is among its types.
@Suite struct HelloMicrophoneTests {
    @Test(arguments: [PermissionState.granted, .denied, .notDetermined])
    func helloCarriesTheMicrophonePermission(_ state: PermissionState) async throws {
        let (fd, peer) = makeSocketPair()
        var options = Recorder().options(clock: FakeClock())
        options.microphone = { state }
        let bridge = Bridge(connectedFD: fd, options: options)
        let task = Task { () -> BridgeError? in
            do throws(BridgeError) {
                try await bridge.start()
                return nil
            } catch {
                return error
            }
        }
        guard case .line(let line) = await peer.readLine() else { throw TestTimeout() }
        guard case .hello(let body) = try HCMessage.decode(line: line).body else { throw TestTimeout() }
        #expect(body.permissions.microphone == state)
        #expect(body.types.contains(.listenStatus) && body.types.contains(.listen))
        peer.write(Fixture.helloOk())
        #expect(await task.value == nil)
        bridge.close()
    }

    @Test func theDefaultIsNotDetermined() {
        let options = Recorder().options(clock: FakeClock())
        #expect(options.microphone() == .notDetermined)
    }
}
