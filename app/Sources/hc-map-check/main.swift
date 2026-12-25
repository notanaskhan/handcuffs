import Foundation
import HCAccess
@_spi(MapProbe) import HCClient
import HCInput
import HCStop

// Live map smoke on a self-made target (tools/engine_smoke.sh). Usage:
//   hc-map-check <pid> [--boxes] [kind:expect:label[:text]]...
// e.g. hc-map-check 123 click:page:Continue type:text:Search:Dubai
let args = Array(CommandLine.arguments.dropFirst())
guard let first = args.first, let pid = Int32(first) else {
    fputs("usage: hc-map-check <pid> [--boxes] [kind:expect:label[:text]]...\n", stderr)
    exit(2)
}
var steps: [MapProbe.Step] = []
for arg in args.dropFirst() where !arg.hasPrefix("--") {
    let parts = arg.split(separator: ":", maxSplits: 3).map(String.init)
    guard parts.count >= 3 else { continue }
    steps.append(
        MapProbe.Step(
            label: parts[2], kind: parts[0], expect: parts[1], text: parts.count > 3 ? parts[3] : nil))
}
// its own process: its own latch, Live state, arm tag and ledger on the real sink (self-made targets only)
let latch = StopLatch()
let arming = LiveArming()
_ = arming.tryArm()
let armTag = ArmTag()
_ = armTag.setOnce("msg_mapprobe0001")
let ledger = StopRelease.ledger(
    sink: RealEventSink(), latch: latch, processStart: ProcessFacts.processStart(pid:),
    isLive: { arming.isLive })
// --enhanced: Chromium's fuller tree the way the app leases it (AXEnhancedUserInterface on the app element)
if args.contains("--enhanced") { _ = RealAXFlagBackend().set(.enhancedUserInterface, pid: pid, on: true) }
if args.contains("--serve") {
    setvbuf(stdout, nil, _IOLBF, 0)
    MapProbe.serve(
        latch: latch, arming: arming, armTag: armTag, ledger: ledger, pid: pid,
        boxes: args.contains("--boxes"),
        read: { readLine() }, print: { print($0) })
} else {
    MapProbe.run(
        latch: latch, arming: arming, armTag: armTag, ledger: ledger, pid: pid,
        boxes: args.contains("--boxes"),
        steps: steps
    ) { print($0) }
}
