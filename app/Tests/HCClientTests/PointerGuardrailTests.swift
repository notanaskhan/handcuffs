import Foundation
import Testing

/// pointer-click (ADR 0071) guardrails: the AX hit-test lives in one file and asks only the target app; the one
/// button down comes right after the effect gate and is a left button at the checked point; the pointer read and
/// warp are built only in the wiring; ActPress reaches the pointer only through `PointerClick`. Banned tokens
/// are spelled in pieces.
struct PointerGuardrailTests {
    static let hitFile = "HCAccess/RealAX" + "HitTest.swift"
    static let clickFile = "HCClient/PointerClick.swift"
    static let atPosition = "AXUIElementCopy" + "ElementAtPosition"
    static let ownerFile = "HCAccess/RealAXPoint" + "Owner.swift"

    static func violations(_ files: [SourceFile]) -> [String] {
        var found: [String] = []
        let hitters = ActGuardrailTests.hits(atPosition, files, keepStrings: true)
        if hitters != [hitFile, ownerFile] { found.append("hit-test in \(hitters.sorted())") }
        // 2026-12-25: the point's owner asks the system-wide element but returns only a pid, read-only
        if let owner = files.first(where: { $0.path == ownerFile }) {
            let code = SwiftSource.squeezed(owner.text, keepStrings: true)
            if !code.contains("AXUIElementGet" + "Pid(") || code.contains("AXNode(")
                || code.contains("->AXNode")
                || code.contains("Perform" + "Action") || code.contains("SetAttribute" + "Value")
            {
                found.append("the point owner returns only a pid and is read-only")
            }
        }
        if let hit = files.first(where: { $0.path == hitFile }) {
            let code = SwiftSource.squeezed(hit.text, keepStrings: true)
            if code.contains("CreateSystem" + "Wide") || !code.contains(atPosition + "(app,") {
                found.append("the hit-test asks only the target app")
            }
            if code.contains("Perform" + "Action") || code.contains("SetAttribute" + "Value") {
                found.append("the hit-test is read-only")
            }
        }
        if let click = files.first(where: { $0.path == clickFile }) {
            let code = SwiftSource.squeezed(click.text)
            let gated =
                "iflet" + "refusal=executor.gate(passed){return.refused(refusal)}letstart=world.nowNs()"
                + "varstamp:Int64?letdown=executor.ledger.down(.button(.left),pid:pid,agent:passed.agent,at:point,"
            if !code.contains(gated) || code.components(separatedBy: "ledger.down(").count != 2 {
                found.append("the one button down follows the effect gate")
            }
            if code.contains(".right") || code.contains(".other(") { found.append("left button only") }
        } else {
            found.append("no \(clickFile)")
        }
        if let ladder = files.first(where: { $0.path == "HCClient/ClickLadder.swift" }) {
            let code = SwiftSource.squeezed(ladder.text)
            let gated =
                "iflet" + "refusal=executor.gate(passed){return.refused(refusal)}letstart=world.nowNs()"
                + "letwrote=io.select(row)"
            if !code.contains(gated) || code.components(separatedBy: "io.select(").count != 2 {
                found.append("the one selection write follows the effect gate")
            }
        }
        let clicks = ActGuardrailTests.hits("PointerClick(", files)
        if clicks != ["HCClient/ActPress.swift"] { found.append("PointerClick run from \(clicks.sorted())") }
        let warps = ActGuardrailTests.hits(".warp(", files)
        // vision-core: the computer-use input moves the pointer to its checked point (CuInput, CuWiring)
        let movers: Set = [
            clickFile, "HCClient/ActWiring.swift", "HCClient/CuInput.swift", "HCClient/CuWiring.swift",
            // live map (v1.25): the map actor moves to the point it checked twice, then posts the move event
            "HCClient/MapActor.swift",
        ]
        if !warps.isSubset(of: movers) {
            found.append("warp from \(warps.sorted())")
        }
        return found
    }

    @Test func thePointerPathHoldsItsGuardrails() throws {
        #expect(Self.violations(try SwiftSource.files(under: ActGuardrailTests.sources)) == [])
    }

    @Test func plantedPointerBypassesAreCaught() throws {
        let real = try SwiftSource.files(under: ActGuardrailTests.sources)
        func with(_ path: String, _ text: String) -> [SourceFile] {
            real.filter { $0.path != path } + [SourceFile(path: path, text: text)]
        }
        let click = try #require(real.first { $0.path == Self.clickFile })
        let late = click.text.replacingOccurrences(
            of: "let start = world.nowNs()\n        var stamp",
            with: "world.sleepMs(1)\n        let start = world.nowNs()\n        var stamp")
        let sneaky: [[SourceFile]] = [
            with("HCClient/Sneaky.swift", "let e = \(Self.atPosition)(app, 1, 1, &x)\n"),
            with(
                Self.hitFile, "let w = AXUIElement" + "CreateSystemWide(); \(Self.atPosition)(w, 1, 1, &x)\n"),
            with(Self.clickFile, late),
            with("HCClient/Sneaky.swift", "let c = PointerClick(executor: e)\n"),
            with("HCClient/Sneaky.swift", "_ = world.pointer.warp(p)\n"),
        ]
        for (at, tree) in sneaky.enumerated() { #expect(!Self.violations(tree).isEmpty, "planted \(at)") }
    }
}
