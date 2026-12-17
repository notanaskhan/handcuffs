import HCAudio
import HCAudioTestSupport
import Testing

/// Transcript assembly from Apple's result semantics (contract "Transcript assembly", Rev 2 item 3).
extension HCAudioTests {
    @Test func volatileResultsReplaceEachOther() {
        var assembler = TranscriptAssembler()
        #expect(assembler.apply(.fake("add", startMs: 0, endMs: 400)) == .updated)
        #expect(assembler.apply(.fake("add milk", startMs: 0, endMs: 900)) == .updated)
        #expect(assembler.text == "add milk")
        #expect(assembler.audioEndUs == 900_000)
    }

    @Test func finalSegmentsStayAndVolatileFollows() {
        var assembler = TranscriptAssembler()
        _ = assembler.apply(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900))
        _ = assembler.apply(.fake(" to my", startMs: 900, endMs: 1300, finalizedThroughMs: 900))
        #expect(assembler.text == "add milk to my")
        _ = assembler.apply(.fake(" to my shopping", startMs: 900, endMs: 1600, finalizedThroughMs: 900))
        #expect(assembler.text == "add milk to my shopping")
        assembler.finishAll()
        #expect(assembler.text == "add milk to my shopping")
    }

    @Test func volatileIsPromotedByFinalizationTimeWithoutAReissue() {
        var assembler = TranscriptAssembler()
        _ = assembler.apply(.fake("add milk", startMs: 0, endMs: 900))
        // A later result for later audio says everything before 900 ms is final.
        _ = assembler.apply(.fake(" now", startMs: 900, endMs: 1200, finalizedThroughMs: 900))
        // A volatile result that starts after 900 ms can't replace "add milk" any more.
        _ = assembler.apply(.fake(" please", startMs: 900, endMs: 1400, finalizedThroughMs: 900))
        #expect(assembler.text == "add milk please")
        #expect(assembler.finalizedThroughUs == 900_000)
    }

    @Test func emptyVolatileTextRevokes() {
        var assembler = TranscriptAssembler()
        _ = assembler.apply(.fake("add milk", startMs: 0, endMs: 900))
        _ = assembler.apply(.fake("", startMs: 0, endMs: 900))
        #expect(assembler.text == "")
    }

    @Test func resultsBeforeTheFinalizedPointAreIgnoredAndCounted() {
        var assembler = TranscriptAssembler()
        _ = assembler.apply(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900))
        #expect(assembler.apply(.fake("odd", startMs: 400, endMs: 1000)) == .ignored)
        #expect(assembler.apply(.fake("backwards", startMs: 1200, endMs: 1100)) == .ignored)
        #expect(assembler.ignored == 2)
        #expect(assembler.text == "add milk")
    }

    @Test func nonNumericFinalizationTimeLeavesTheFinalizedPointAlone() {
        var assembler = TranscriptAssembler()
        _ = assembler.apply(.fake("add", startMs: 0, endMs: 400))
        let odd = SpeechResult(
            rangeStart: RawTime(micros: 400_000), rangeEnd: RawTime(micros: 900_000),
            finalizedThrough: RawTime(
                value: 0, timescale: 0, isValid: false, isIndefinite: false, isPositiveInfinity: false,
                isNegativeInfinity: false),
            text: "add milk", confidences: [])
        #expect(assembler.apply(odd) == .updated)
        #expect(assembler.finalizedThroughUs == 0)
        // "add" is still volatile: a revocation from 0 removes everything.
        _ = assembler.apply(.fake("", startMs: 0, endMs: 900))
        #expect(assembler.text == "")
    }

    @Test func nonNumericRangeIsIgnoredAndOverflowFails() {
        var assembler = TranscriptAssembler()
        let indefinite = SpeechResult(
            rangeStart: RawTime(micros: 0),
            rangeEnd: RawTime(
                value: 0, timescale: 1, isValid: true, isIndefinite: true, isPositiveInfinity: false,
                isNegativeInfinity: false),
            finalizedThrough: RawTime(micros: 0), text: "x", confidences: [])
        #expect(assembler.apply(indefinite) == .ignored)
        #expect(assembler.ignored == 1)
        let huge = SpeechResult(
            rangeStart: RawTime(micros: 0),
            rangeEnd: RawTime(
                value: Int64.max, timescale: 1, isValid: true, isIndefinite: false, isPositiveInfinity: false,
                isNegativeInfinity: false),
            finalizedThrough: RawTime(micros: 0), text: "x", confidences: [])
        #expect(assembler.apply(huge) == .overflow)
    }

    @Test func confidenceIsTheMinimumAsAWholePercent() {
        var assembler = TranscriptAssembler()
        #expect(assembler.confidencePct == nil)
        _ = assembler.apply(
            .fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900, confidences: [0.97, 0.919]))
        _ = assembler.apply(.fake(" now", startMs: 900, endMs: 1200, confidences: [0.99, .nan]))
        #expect(assembler.confidencePct == 91)
        #expect(Confidence.pct([]) == nil)
        #expect(Confidence.pct([.nan, .infinity]) == nil)
        #expect(Confidence.pct([1.5]) == 100)
        #expect(Confidence.pct([-0.2]) == 0)
        #expect(Confidence.pct([0.5, 0.25]) == 25)
    }

    @Test func textIsCappedAtWholeGraphemesInCodePoints() {
        #expect(TranscriptText.cap("hello", maxScalars: 10) == "hello")
        #expect(TranscriptText.cap("abcdef", maxScalars: 4) == "abcd")
        // The family emoji is 7 scalars; it doesn't fit after "ab" in 8, so it's dropped whole.
        let family = "👨‍👩‍👧‍👦"
        #expect(family.unicodeScalars.count == 7)
        #expect(TranscriptText.cap("ab" + family + "c", maxScalars: 8) == "ab")
        #expect(TranscriptText.cap("ab" + family + "c", maxScalars: 9) == "ab" + family)
        let long = String(repeating: "é", count: 5000)
        #expect(TranscriptText.cap(long).unicodeScalars.count == TranscriptText.maxScalars)
        #expect(TranscriptText.maxScalars == 4000)
    }
}
