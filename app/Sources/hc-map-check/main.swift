import Foundation

@testable import HCClient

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
if args.contains("--serve") {
    setvbuf(stdout, nil, _IOLBF, 0)
    MapProbe.serve(pid: pid, boxes: args.contains("--boxes"), read: { readLine() }, print: { print($0) })
} else {
    MapProbe.run(pid: pid, boxes: args.contains("--boxes"), steps: steps) { print($0) }
}
