import AppKit
import Darwin
import Foundation
import HCCapture
import ImageIO

// hc-capture-check (F074 manual step): captures the FixtureApp window only, never prompts for Screen
// Recording, prints numbers only. Never run by `make test`.
//   hc-capture-check snap [--runs N] [--out RELATIVE_PATH]   N captures in one process (run 1 = cold)
//   hc-capture-check occlusion                               own magenta panel over the window's centre
// Exit codes: 2 usage, 3 Screen Recording not granted, 4 fixture app not running / more than one,
// 5 capture refused, 6 output file could not be written.

let fixtureBundleID = "dev.hcfixture.FixtureApp"
let magenta: (UInt8, UInt8, UInt8) = (255, 0, 255)

func fail(_ message: String, _ code: Int32) -> Never {
    fputs("hc-capture-check: \(message)\n", stderr)
    exit(code)
}

func fixturePID() -> Int32 {
    let running = NSRunningApplication.runningApplications(withBundleIdentifier: fixtureBundleID)
        .filter { !$0.isTerminated }
    guard let only = running.first else { fail("fixture app not running", 4) }
    guard running.count == 1 else { fail("more than one fixture app running", 4) }
    return only.processIdentifier
}

func describe(_ span: CaptureSpan) -> String {
    "list_us=\(span.listUs) capture_us=\(span.captureUs) encode_us=\(span.encodeUs) total_us=\(span.totalUs)"
}

func capture(_ service: CaptureService<RealCaptureBackend, ContinuousClock>, pid: Int32) async
    -> CapturedFrame
{
    let request = CaptureRequest(
        agent: "agt_capture_check", claim: CaptureClaim(bundleID: fixtureBundleID, pid: pid))
    switch await service.capture(request) {
    case .captured(let frame): return frame
    case .refused(let reason, let span): fail("refused \(reason.rawValue) (\(describe(span)))", 5)
    }
}

/// The fraction of `target` covered by `above`, sampled on a 64×64 grid.
func coveredFraction(_ target: CaptureRect, by above: [CaptureRect]) -> Double {
    var hits = 0
    for row in 0..<64 {
        for column in 0..<64 {
            let x = target.x + (Double(column) + 0.5) * target.w / 64
            let y = target.y + (Double(row) + 0.5) * target.h / 64
            if above.contains(where: { x >= $0.x && x < $0.x + $0.w && y >= $0.y && y < $0.y + $0.h }) {
                hits += 1
            }
        }
    }
    return Double(hits) / 4096
}

func coverage(_ backend: RealCaptureBackend, _ frame: CapturedFrame) async -> Double {
    guard let windows = try? await backend.windows(),
        let target = windows.first(where: { $0.windowID == frame.windowID }),
        let above = try? await backend.windowsAbove(windowID: frame.windowID)
    else { return -1 }
    return coveredFraction(target.frame, by: above)
}

func write(_ data: Data, to path: String) {
    guard OutPath.isAllowed(path) else { fail("out must be a new relative path", 2) }
    let fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
    guard fd >= 0 else { fail("out must be a new relative path", 6) }
    defer { close(fd) }
    let written = data.withUnsafeBytes { Darwin.write(fd, $0.baseAddress, data.count) }
    guard written == data.count else { fail("could not write the output file", 6) }
}

func decoded(_ data: Data) -> CGImage? {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(source, 0, nil)
}

@MainActor
func showOccluder(over window: CaptureRect) -> NSPanel {
    NSApplication.shared.setActivationPolicy(.accessory)
    let screenHeight = Double(NSScreen.screens.first?.frame.height ?? 0)
    let covered = NSRect(
        x: window.x + window.w * 0.2, y: screenHeight - (window.y + window.h * 0.8), width: window.w * 0.6,
        height: window.h * 0.6)
    let panel = NSPanel(
        contentRect: covered, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    panel.backgroundColor = NSColor(srgbRed: 1, green: 0, blue: 1, alpha: 1)
    panel.isOpaque = true
    panel.hasShadow = false
    panel.level = .floating
    panel.ignoresMouseEvents = true
    panel.orderFrontRegardless()
    panel.display()
    return panel
}

let interrupt = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
signal(SIGINT, SIG_IGN)
interrupt.setEventHandler { exit(130) }  // the panel dies with the process
interrupt.resume()

let arguments = Array(CommandLine.arguments.dropFirst())
let backend = RealCaptureBackend()
guard backend.screenRecordingGranted() else { fail("screen recording not granted", 3) }
let pid = fixturePID()
let service = CaptureService(backend: backend, clock: ContinuousClock(), privacy: .off)

switch arguments.first {
case "snap":
    var runs = 5
    var out: String?
    var rest = arguments.dropFirst()
    while let flag = rest.popFirst() {
        guard let value = rest.popFirst() else { fail("usage: snap [--runs N] [--out PATH]", 2) }
        switch flag {
        case "--runs":
            guard let n = Int(value), (1...10).contains(n) else { fail("--runs must be 1-10", 2) }
            runs = n
        case "--out": out = value
        default: fail("usage: snap [--runs N] [--out PATH]", 2)
        }
    }
    if let out, !OutPath.isAllowed(out) { fail("out must be a new relative path", 2) }
    for run in 1...runs {
        let frame = await capture(service, pid: pid)
        if run == 1, let out { write(frame.jpeg, to: out) }
        print(
            "run=\(run) \(run == 1 ? "cold" : "warm") \(frame.pixelWidth)x\(frame.pixelHeight) bytes=\(frame.jpeg.count)"
                + " quality=\(frame.quality) \(describe(frame.span))")
    }
    print("covered_fraction=\(await coverage(backend, await capture(service, pid: pid)))")
case "occlusion":
    let base = await capture(service, pid: pid)
    guard let target = try? await backend.windows().first(where: { $0.windowID == base.windowID }) else {
        fail("window gone", 5)
    }
    let panel = showOccluder(over: target.frame)
    try? await Task.sleep(for: .milliseconds(300))
    let occluded = await capture(service, pid: pid)
    let fraction = await coverage(backend, occluded)
    panel.close()
    guard let before = decoded(base.jpeg), let after = decoded(occluded.jpeg) else {
        fail("decode failed", 5)
    }
    let region = PixelRect(
        x: before.width / 5, y: before.height / 5, width: before.width * 3 / 5, height: before.height * 3 / 5)
    let verdict = FrameDiff.occlusion(base: before, occluded: after, region: region, occluder: magenta)
    let counted = fraction > 0.3 ? verdict.outcome : .inconclusive
    print("base: \(describe(base.span))")
    print("occluded: \(describe(occluded.span))")
    print("covered_fraction=\(fraction) cells=\(verdict.cells) verdict=\(counted)")
default:
    fail("usage: hc-capture-check snap [--runs N] [--out PATH] | occlusion", 2)
}
