import CoreGraphics
import Foundation
import HCCapture
import HCProtocol
import Testing

@testable import HCClient

/// file-tools (ADR 0079): the `files` member through `CuService` (CuChecks first: latch, Live, ticket, fence,
/// expiry, replay; Finder with no pid; `files` args only on `files`), on a temp folder and fakes.
struct FilesServiceTests {
    func message(
        _ rig: CuRig, _ files: [String: Any], member: String = "files", bundle: String = "com.apple.finder",
        pid: Any = NSNull()
    ) throws -> HCMessage {
        var full: [String: Any] = [
            "dest": NSNull(), "name": NSNull(), "window": NSNull(), "judged": NSNull(), "purpose": NSNull(),
        ]
        for (k, v) in files { full[k] = v }
        return try rig.message(member, args: ["files": full], appPid: pid, bundle: bundle)
    }

    func answer(
        _ rig: CuRig, _ files: FileRig?, _ message: HCMessage,
        capture: any DisplayCaptureBackend = NoCapture()
    ) async throws -> InputResultBody {
        let got = Box<[HCMessage]>([])
        let service = CuService(
            checks: rig.checks, input: CuInput(checks: rig.checks, ledger: rig.ledger), capture: capture,
            files: files?.tools, send: { m in got.update { $0.append(m) } })
        service.handle(message)
        for _ in 0..<200 where got.get.isEmpty {
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        guard case .inputResult(let body)? = got.get.first?.body else { throw CancellationError() }
        return body
    }

    @Test func aListComesBackWithItsItems() async throws {
        let rig = CuRig()
        let files = try FileRig()
        files.file("Downloads/contract.pdf")
        let one = ["count": 1, "overwrite": false, "runnable": false, "items": []] as [String: Any]
        let body = try await answer(
            rig, files, message(rig, ["op": "list", "paths": ["~/Downloads"], "judged": one]))
        #expect(body.status == .done && body.files?.items?.map(\.name) == ["contract.pdf"])
    }

    @Test func aStoppedLatchRefusesBeforeAnyEffect() async throws {
        let rig = CuRig()
        let files = try FileRig()
        let path = files.file("Downloads/a.zip")
        _ = rig.latch.trigger(reason: .doubleEsc)
        let one = ["count": 1, "overwrite": false, "runnable": false, "items": []] as [String: Any]
        let body = try await answer(
            rig, files, message(rig, ["op": "trash", "paths": ["~/Downloads/a.zip"], "judged": one]))
        #expect(body.status == .refused && body.reason == .stopped && files.exists(path))
    }

    @Test func onlyFinderWithNoPidAndOnlyTheFilesMemberCarryFileArgs() async throws {
        let rig = CuRig()
        let files = try FileRig()
        let stat = ["op": "stat", "paths": ["~/Downloads/x"], "purpose": "trash"] as [String: Any]
        let safari = try await answer(rig, files, message(rig, stat, bundle: "com.apple.Safari"))
        #expect(safari.reason == .wrongApp)
        let pid = try await answer(rig, files, message(rig, stat, pid: Int(CuRig.pid)))
        #expect(pid.reason == .wrongApp)
        let click = try await answer(
            rig, files,
            message(rig, stat, member: "left_click", bundle: "com.apple.Safari", pid: Int(CuRig.pid)))
        #expect(click.reason == .unsupported)
        let none = try await answer(rig, nil, message(rig, stat))
        #expect(none.reason == .unsupported)
        let off = try await answer(
            rig, files, message(rig, ["op": "stat", "paths": ["~/Library/Keychains"], "purpose": "trash"]))
        #expect(off.status == .refused && off.reason == .offLimits)
    }

    @Test func aScreenshotIsRefusedWhenTheFrontAppIsNeverCaptured() async throws {
        let rig = CuRig()
        let files = try FileRig()
        rig.front = CuApp(pid: 7, bundleID: "com.1password.1password", name: nil)
        let one = ["count": 1, "overwrite": false, "runnable": false, "items": []] as [String: Any]
        let shot =
            ["op": "screenshot", "paths": ["~/Documents"], "window": "screen", "judged": one] as [String: Any]
        let body = try await answer(rig, files, message(rig, shot), capture: ImageCapture())
        #expect(body.status == .failed && body.reason == .failed)
        rig.front = CuApp(pid: CuRig.pid, bundleID: "com.apple.Safari", name: "Safari")
        let ok = try await answer(rig, files, message(rig, shot), capture: ImageCapture())
        #expect(ok.status == .done && ok.files?.undo?.first?.dst?.hasSuffix(".png") == true, "\(ok)")
        let front =
            ["op": "screenshot", "paths": ["~/Documents"], "window": "front", "judged": one] as [String: Any]
        let noWindow = try await answer(rig, files, message(rig, front), capture: ImageCapture())
        #expect(noWindow.reason == .failed)  // the fake world has no front window frame
    }

    /// Security pass M5: no full-screen picture while any visible window is a private browsing window.
    @Test func aScreenshotIsRefusedWhileAnyVisibleWindowIsPrivate() async throws {
        let rig = CuRig()
        let files = try FileRig()
        rig.privatePids = [77]
        var world = rig.world
        world.visibleApps = { [CuRig.pid, 77] }
        let checks = CuChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: ReplayWindow(), fence: nil,
            shots: rig.shots, world: world)
        let got = Box<[HCMessage]>([])
        let service = CuService(
            checks: checks, input: CuInput(checks: checks, ledger: rig.ledger), capture: ImageCapture(),
            files: files.tools, send: { m in got.update { $0.append(m) } })
        let one = ["count": 1, "overwrite": false, "runnable": false, "items": []] as [String: Any]
        let shot =
            ["op": "screenshot", "paths": ["~/Documents"], "window": "screen", "judged": one] as [String: Any]
        service.handle(try message(rig, shot))
        for _ in 0..<200 where got.get.isEmpty { try await Task.sleep(nanoseconds: 10_000_000) }
        guard case .inputResult(let body)? = got.get.first?.body else { throw CancellationError() }
        #expect(body.status == .failed && body.files == nil)
    }
}

struct ImageCapture: DisplayCaptureBackend {
    func screenRecordingGranted() -> Bool { true }
    func mainDisplay() async throws(CaptureBackendError) -> DisplayFacts? {
        DisplayFacts(displayID: 1, frame: CaptureRect(x: 0, y: 0, w: 100, h: 80))
    }
    func captureDisplay(
        _ displayID: UInt32, size: PixelSize, source: CaptureRect?, excluded: @Sendable (String) -> Bool
    ) async throws(CaptureBackendError) -> CGImage {
        guard excluded("com.1password.1password"), let image = FileToolsTests.image() else {
            throw .permissionDenied
        }
        return image
    }
}
