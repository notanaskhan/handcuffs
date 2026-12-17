import Darwin
import Foundation
import HCProtocol
import Testing

@testable import HCBridge

@Suite struct WriteTests {
    /// A ~4 KB client → brain message, built by decoding so the test needs no internal initialisers.
    static func bigTranscript() throws -> HCMessage {
        let text = String(repeating: "w", count: 4000)
        let line = Fixture.line("transcript").replacingOccurrences(
            of: "add milk to my shopping note", with: text)
        return try HCMessage.decode(line: Data(line.utf8))
    }

    @Test func blockedWritesBufferThenOverflowClosesWhileReadsKeepFlowing() async throws {
        let session = try await Session.connected()
        var small: Int32 = 2048
        setsockopt(session.peer.fd, SOL_SOCKET, SO_RCVBUF, &small, socklen_t(MemoryLayout<Int32>.size))
        let message = try Self.bigTranscript()
        // Nobody reads the peer end: the kernel buffer fills, then ours.
        while session.bridge.pendingOutputBytes < 64 * 1024 {
            try session.bridge.send(message)
        }
        session.peer.write(Fixture.line("act--press"))  // reads still flow while writes are blocked
        try await eventually { session.recorder.received.count == 1 }

        var failure: BridgeError?
        var sent = 0
        while failure == nil, sent < 10_000 {
            do throws(BridgeError) {
                try session.bridge.send(message)
                sent += 1
                #expect(session.bridge.pendingOutputBytes <= Bridge.maxOutputBytes)
            } catch {
                failure = error
            }
        }
        #expect(failure == .writeOverflow)
        try await session.recorder.expectLostOnce(.writeOverflow)
        #expect(session.bridge.pendingOutputBytes == 0)
        #expect(throws: BridgeError.closed) { try session.bridge.send(message) }
    }

    @Test func pendingWritesDrainWhenThePeerReads() async throws {
        let session = try await Session.connected()
        let message = try Self.bigTranscript()
        while session.bridge.pendingOutputBytes < 256 * 1024 {
            try session.bridge.send(message)
        }
        var count = 0
        while count < 200, case .line = await session.peer.readLine(timeout: 2) {
            count += 1
            if session.bridge.pendingOutputBytes == 0 { break }
        }
        try await eventually { session.bridge.pendingOutputBytes == 0 }
        session.bridge.close()
    }

    @Test func sendIsSafeFromManyThreads() async throws {
        let session = try await Session.connected()
        let reader = session.peer
        let counter = ReceivedLines()
        Thread.detachNewThread {
            while case .line = reader.readLineSync(timeout: 3) { counter.add() }
        }
        let bridge = session.bridge
        await withTaskGroup(of: Void.self) { group in
            for worker in 0..<8 {
                group.addTask {
                    for seq in 0..<50 {
                        try? bridge.send(.heartbeat(tsNs: 1, seq: Int64(worker * 100 + seq), tap: .absent))
                    }
                }
            }
        }
        try await eventually { counter.count == 400 }
        bridge.close()
    }
}

final class ReceivedLines: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0

    var count: Int { lock.withLock { value } }

    func add() {
        lock.withLock { value += 1 }
    }
}
