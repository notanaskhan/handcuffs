import Testing

@testable import HCAppCore

/// ADR 0083: the reply-echo filter (pure).
@Suite struct ReplyEchoTests {
    let reply = ReplyEcho("It's 21 degrees in Dubai, sunny with a light breeze.")

    func judge(_ text: String) -> ReplyEcho.Verdict { reply.judge(ReplyEcho.words(text)) }

    @Test func wordsAreNormalised() {
        #expect(ReplyEcho.words("It's  Café, OK!") == ["its", "cafe", "ok"])
        #expect(ReplyEcho.words("— hi") == ["", "hi"])  // one token per word, so counts line up
    }

    @Test func atlasOwnWordsAreEcho() {
        #expect(judge("sunny with") == .echo)  // a short run, in order
        #expect(judge("its 21 degrees in dubai sunny") == .echo)
        #expect(judge("its 21 degree in dubai sunny with") == .echo)  // the recognizer got one wrong
    }

    @Test func theUsersWordsAreTheUser() {
        #expect(judge("open safari now") == .user)
        #expect(judge("open safari") == .nothing)  // MEDIUM: two words don't cut Housefly off
        #expect(judge("no play some music instead") == .user)
        #expect(judge("dubai with") == .nothing)  // in the reply but out of order, and no new words
    }

    @Test func stopAndCancelAlwaysGoThrough() {
        let says = ReplyEcho("Say stop to cancel the timer.")
        #expect(says.judge(["stop"]) == .user && says.judge(["cancel"]) == .user)
        #expect(judge("wait") == .user)
    }

    @Test func fillerAndAStrayWordAreNothing() {
        #expect(judge("um uh") == .nothing && judge("yeah") == .nothing && judge("") == .nothing)
    }

    @Test func stripCutsTheEchoSpan() {
        #expect(ReplyEcho.strip("sunny with open mail", from: 0, upTo: 2) == "open mail")
        #expect(ReplyEcho.strip("open mail", from: 0, upTo: 0) == "open mail")
    }
}
