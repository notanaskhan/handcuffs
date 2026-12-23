import Foundation
import HCCapture
import Testing

/// vision-core (design note § 7): shot pixels ↔ global screen points on every display shape; refuse, never clamp.
struct ScreenMapTests {
    static let displays: [CaptureRect] = [
        CaptureRect(x: 0, y: 0, w: 1512, h: 982),  // MacBook Pro 14" at 2x (points)
        CaptureRect(x: 0, y: 0, w: 1440, h: 900),  // 1x
        CaptureRect(x: -1920, y: 0, w: 1920, h: 1080),  // secondary to the left
        CaptureRect(x: 0, y: -1080, w: 1920, h: 1080),  // secondary above
        CaptureRect(x: 1512, y: 0, w: 1080, h: 1920),  // portrait
        CaptureRect(x: 0, y: 0, w: 2560, h: 1440),  // 5K at 2x
        CaptureRect(x: 0, y: 0, w: 1366, h: 767),  // odd after fitting
    ]

    @Test func fitKeepsAspectAndLongEdge() throws {
        let shot = try #require(ScreenMap.shot(displayID: 1, frame: Self.displays[0], longEdge: 1280))
        #expect((shot.width, shot.height) == (1280, 831))
        let small = try #require(ScreenMap.shot(displayID: 1, frame: Self.displays[0]))
        #expect(small.width == 1024 && max(small.width, small.height) == ScreenMap.defaultLongEdge)
        #expect(ScreenMap.fit(pointWidth: 100, pointHeight: 50, longEdge: 0) == nil)
        #expect(ScreenMap.fit(pointWidth: 100, pointHeight: 50, longEdge: 3000) == nil)
    }

    @Test(arguments: displays)
    func cornersCentreAndLastPixelRoundTrip(_ frame: CaptureRect) throws {
        let shot = try #require(ScreenMap.shot(displayID: 7, frame: frame))
        let points = [
            (0, 0), (shot.width - 1, 0), (0, shot.height - 1), (shot.width - 1, shot.height - 1),
            (shot.width / 2, shot.height / 2),
        ]
        for (x, y) in points {
            let screen = try #require(ScreenMap.toScreen(x: x, y: y, in: shot))
            #expect(screen.x > frame.x && screen.x < frame.x + frame.w)
            #expect(screen.y > frame.y && screen.y < frame.y + frame.h)
            let back = try #require(ScreenMap.toShot(x: screen.x, y: screen.y, in: shot))
            #expect(back.x == x && back.y == y)
        }
    }

    @Test(arguments: displays)
    func outsideIsRefusedNotClamped(_ frame: CaptureRect) throws {
        let shot = try #require(ScreenMap.shot(displayID: 7, frame: frame))
        #expect(ScreenMap.toScreen(x: shot.width, y: 0, in: shot) == nil)
        #expect(ScreenMap.toScreen(x: 0, y: shot.height, in: shot) == nil)
        #expect(ScreenMap.toScreen(x: -1, y: 0, in: shot) == nil)
        #expect(ScreenMap.toShot(x: frame.x - 0.5, y: frame.y, in: shot) == nil)
        #expect(ScreenMap.toShot(x: frame.x + frame.w, y: frame.y, in: shot) == nil)
    }

    @Test func aPixelLandsInsideASmallTarget() throws {
        // A 4 pt button at (100, 200) on a 2x 1512 x 982 display, shot at 1280 px wide.
        let shot = try #require(ScreenMap.shot(displayID: 1, frame: Self.displays[0], longEdge: 1280))
        let target = CaptureRect(x: 100, y: 200, w: 4, h: 4)
        let pixel = try #require(ScreenMap.toShot(x: target.x + 2, y: target.y + 2, in: shot))
        let screen = try #require(ScreenMap.toScreen(x: pixel.x, y: pixel.y, in: shot))
        #expect(screen.x >= target.x && screen.x < target.x + target.w)
        #expect(screen.y >= target.y && screen.y < target.y + target.h)
    }

    @Test func zoomSourceRectIsDisplayLocal() throws {
        let shot = try #require(ScreenMap.shot(displayID: 1, frame: Self.displays[2], longEdge: 960))
        let rect = try #require(ScreenMap.sourceRect(x0: 0, y0: 0, x1: 480, y1: 270, in: shot))
        #expect(rect == CaptureRect(x: 0, y: 0, w: 960, h: 540))
        #expect(ScreenMap.sourceRect(x0: 10, y0: 10, x1: 10, y1: 20, in: shot) == nil)
        #expect(ScreenMap.sourceRect(x0: 0, y0: 0, x1: shot.width + 1, y1: 20, in: shot) == nil)
    }

    @Test func exclusionsCoverSelfPasswordManagersAndSystemApps() {
        for id in [
            "dev.handcuffs.client", "dev.handcuffs", "com.1password.1password", "com.apple.Passwords",
            "com.apple.systempreferences.SecurityExtension", "COM.APPLE.KEYCHAINACCESS",
        ] {
            #expect(CaptureExclusions.excluded(id), "\(id)")
        }
        for id in ["com.apple.Safari", "com.google.Chrome", "dev.handcuffsx", "com.apple.systempreferencesx"]
        {
            #expect(!CaptureExclusions.excluded(id), "\(id)")
        }
    }
}
