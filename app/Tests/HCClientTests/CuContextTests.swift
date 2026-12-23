import Foundation
import HCCapture
import HCInput
import HCProtocol
import HCStop
import Testing

@testable import HCClient

/// vision-p2 (ADR 0076): the pure parts of the screen context, the private-window heuristic, the screen owner
/// (yield, typing pause, user_activity throttle) and the pasteboard swap.
struct CuContextTests {
    static let shot = ShotFrame(
        displayID: 1, frame: CaptureRect(x: 0, y: 0, w: 1512, h: 982), width: 1024, height: 665)

    @Test func controlsAreMappedLabelledCappedAndDeduplicated() {
        var raw = [
            CuRawControl(role: "AXButton", label: "  Search ", center: InputPoint(x: 756, y: 491)),
            CuRawControl(role: "AXButton", label: "Search", center: InputPoint(x: 756, y: 491)),  // duplicate
            // not a control
            CuRawControl(role: "AXGroup", label: "Layout", center: InputPoint(x: 10, y: 10)),
            CuRawControl(role: "AXLink", label: "", center: InputPoint(x: 10, y: 10)),  // no label
            CuRawControl(role: "AXLink", label: "Off", center: InputPoint(x: 5000, y: 10)),  // off the shot
        ]
        let got = CuContext.controls(raw, shot: Self.shot)
        #expect(got == [ScreenControl(role: "AXButton", label: "Search", x: 512, y: 332)])
        raw = (0..<40).map {
            CuRawControl(role: "AXLink", label: "Link \($0)", center: InputPoint(x: Double($0), y: 1))
        }
        #expect(CuContext.controls(raw, shot: Self.shot).count == CuContext.maxControls)
        let long = CuRawControl(
            role: "AXButton", label: String(repeating: "y", count: 200), center: .init(x: 1, y: 1))
        #expect(CuContext.controls([long], shot: Self.shot).first?.label.count == CuContext.labelMax)
    }

    @Test func urlSummaryIsHostAndPathOnly() {
        #expect(
            CuContext.urlSummary("https://www.YouTube.com/results?search_query=x#t")
                == "www.youtube.com/results")
        #expect(CuContext.urlSummary("youtube.com/watch?v=1") == "youtube.com/watch")
        #expect(CuContext.urlSummary("https://example.com/") == "example.com")
        for bad in [
            nil, "", "lo-fi music", "file:///etc/passwd", "javascript:alert(1)", "https://u:p@x.com/",
            "about:blank",
        ] {
            #expect(CuContext.urlSummary(bad) == nil, "\(bad ?? "nil")")
        }
    }

    @Test func webURLsOnly() {
        #expect(
            CuContext.webURL("https://www.youtube.com/results?search_query=lo-fi")?.host == "www.youtube.com")
        #expect(CuContext.webURL("HTTP://example.com") != nil)
        for bad in [
            "ftp://x.com", "file:///x", "https://a:b@x.com", "javascript:x", "https://", "mailto:a@b.c",
        ] {
            #expect(CuContext.webURL(bad) == nil, "\(bad)")
        }
    }

    @Test func privateWindowsReadFromTitleOrToolbarBadge() {
        #expect(
            CuContext.isPrivate(
                bundleID: "org.mozilla.firefox", title: "News — Private Browsing", toolbarLabels: []))
        #expect(
            CuContext.isPrivate(bundleID: "com.google.Chrome", title: "New Tab", toolbarLabels: ["Incognito"])
        )
        #expect(
            CuContext.isPrivate(
                bundleID: "com.microsoft.edgemac", title: "Bing - InPrivate", toolbarLabels: []))
        #expect(
            !CuContext.isPrivate(
                bundleID: "com.google.Chrome", title: "Private tutoring", toolbarLabels: ["Back"]))
        #expect(
            !CuContext.isPrivate(
                bundleID: "com.apple.Notes", title: "x (Incognito)", toolbarLabels: ["Incognito"]))
    }

    // MARK: ScreenOwner

    @Test func theScreenOwnerYieldsTracksTheTypingPauseAndThrottlesNotices() {
        let clock = Box<Int64>(1_000_000_000)
        let told = Box<[UserInputKind]>([])
        let owner = ScreenOwner(now: { clock.get }, notify: { kind in told.update { $0.append(kind) } })
        #expect(!owner.userActive() && owner.typingPaused())
        owner.note(.mouse)
        #expect(owner.userActive() && owner.typingPaused())  // a move is no keystroke
        clock.update { $0 += 100_000_000 }
        owner.note(.key)  // within 250 ms of the last notice: recorded, not sent again
        #expect(told.get == [.mouse] && !owner.typingPaused())
        clock.update { $0 += 260_000_000 }
        #expect(!owner.userActive() && !owner.typingPaused())
        clock.update { $0 += 250_000_000 }
        #expect(owner.typingPaused())
        owner.note(.key)
        #expect(told.get == [.mouse, .key])
    }

    // MARK: PasteboardSwap (M2)

    @Test func ourTextIsMarkedTransientAndTheUsersItemsComeBack() {
        let board = FakeBoard(items: [[("public.utf8-plain-text", Data("mine".utf8))]])
        let ok = PasteboardSwap.paste("lo-fi", board: board) {
            #expect(board.contents.first?.map(\.0).contains(PasteboardSwap.transient) == true)
            #expect(board.contents.first?.map(\.0).contains(PasteboardSwap.concealed) == true)
            return true
        }
        #expect(ok && board.contents.first?.first?.1 == Data("mine".utf8))
    }

    @Test func aCopyByTheUserMeanwhileIsKeptAndTransientItemsAreNotRestored() {
        let board = FakeBoard(items: [[("public.utf8-plain-text", Data("x".utf8))]])
        _ = PasteboardSwap.paste("ours", board: board) {
            _ = board.write([[("public.utf8-plain-text", Data("theirs".utf8))]])
            return true
        }
        #expect(board.contents.first?.first?.1 == Data("theirs".utf8))
        let transient = FakeBoard(items: [
            [("public.utf8-plain-text", Data("otp".utf8)), (PasteboardSwap.transient, Data())]
        ])
        _ = PasteboardSwap.paste("ours", board: transient) { true }
        #expect(transient.contents.isEmpty)
        let concealed = FakeBoard(items: [
            [("public.utf8-plain-text", Data("pw".utf8)), (PasteboardSwap.concealed, Data())]
        ])
        _ = PasteboardSwap.paste("ours", board: concealed) { true }
        #expect(concealed.contents.first?.map(\.0).contains(PasteboardSwap.concealed) == true)
    }

    @Test func theInputMarkerIsTheStopTapsMarker() {
        #expect(InputMarker.value == EventMarker.value)
    }
}

final class FakeBoard: PasteboardStore, @unchecked Sendable {
    private(set) var contents: [[(String, Data)]]
    private(set) var changeCount = 1

    init(items: [[(String, Data)]]) { contents = items }

    func items() -> [[(String, Data)]] { contents }

    func clear() {
        contents = []
        changeCount += 1
    }

    func write(_ items: [[(String, Data)]]) -> Bool {
        contents = items
        changeCount += 1
        return true
    }
}
