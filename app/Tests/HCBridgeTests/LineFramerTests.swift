import Foundation
import Testing

@testable import HCBridge

@Suite struct LineFramerTests {
    @Test func reassemblesAMessageSplitAtEveryByteBoundary() throws {
        let message = Data(Fixture.line("act--press").utf8)
        for split in 1..<message.count {
            var framer = LineFramer()
            #expect(try framer.push(message.prefix(split)).isEmpty)
            let lines = try framer.push(message.dropFirst(split))
            #expect(lines == [message])
            try framer.finish()
        }
    }

    @Test func yieldsSeveralMessagesFromOneRead() throws {
        var framer = LineFramer()
        let a = Fixture.line("stopped")
        let b = Fixture.line("heartbeat--brain")
        let lines = try framer.push(Data((a + b + a + "{\"tail\"").utf8))
        #expect(lines == [Data(a.utf8), Data(b.utf8), Data(a.utf8)])
        #expect(framer.bufferedCount == 7)
        #expect(throws: LineFramer.Failure.partialLineAtEOF) { try framer.finish() }
    }

    @Test func capCountsTheTrailingNewline() throws {
        let max = LineFramer.defaultMaxLine
        var framer = LineFramer()
        let exact = Data(repeating: 0x61, count: max - 1) + Data([0x0A])
        #expect(try framer.push(exact) == [exact])

        var over = LineFramer()
        #expect(throws: LineFramer.Failure.lineTooLong) {
            try over.push(Data(repeating: 0x61, count: max) + Data([0x0A]))
        }
    }

    @Test func rejectsAnOversizeLineBeforeItsNewlineArrives() throws {
        var framer = LineFramer(maxLine: 10)
        #expect(try framer.push(Data(repeating: 0x61, count: 9)).isEmpty)  // 9 + "\n" would fit
        #expect(throws: LineFramer.Failure.lineTooLong) { try framer.push(Data([0x61])) }
    }

    @Test func neverBuffersMoreThanTheCapPlusOneRead() throws {
        var framer = LineFramer(maxLine: 100)
        var buffered = 0
        do {
            for _ in 0..<50 {
                _ = try framer.push(Data(repeating: 0x61, count: 7))
                buffered = max(buffered, framer.bufferedCount)
            }
        } catch {
            #expect(error == .lineTooLong)
        }
        #expect(buffered <= 100 + 7)
    }

    @Test func emptyLineIsALine() throws {
        var framer = LineFramer()
        #expect(try framer.push(Data("\n".utf8)) == [Data("\n".utf8)])
    }

    @Test func partialLineAtEOFIsAnError() throws {
        var framer = LineFramer()
        _ = try framer.push(Data("{\"v\":1".utf8))
        #expect(throws: LineFramer.Failure.partialLineAtEOF) { try framer.finish() }
    }
}
