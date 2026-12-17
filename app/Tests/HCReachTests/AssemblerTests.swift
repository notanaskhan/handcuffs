import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// A real `ReachResult` for each code, produced by `Reach.check` over fakes.
func reachResult(_ code: ReachCode) throws -> ReachResult {
    let ax = FakeAXCounter(count: code == .ok ? 1 : 0)
    let ws: FakeWorkspace
    switch code {
    case .ok: ws = workspace([window(onScreen: true)])
    case .offSpace: ws = workspace([window(onScreen: false)])
    case .minimized: ws = workspace([window(onScreen: false, minimized: true)])
    case .fullscreen: ws = workspace([window(onScreen: false, fullscreen: true)])
    case .offStage: ws = workspace([window(onScreen: false)], stageManager: true)
    case .notRunning: ws = FakeWorkspace(apps: [])
    }
    let result = try check(ws, ax)
    #expect(result.code == code)
    return result
}

private let nonOK: [ReachCode] = [.offSpace, .minimized, .fullscreen, .offStage, .notRunning]

private let sampleElement = Element(
    ref: "e1", role: "AXButton", label: "SENTINEL-LABEL", value: nil, near: nil,
    frame: Rect(x: 1, y: 2, w: 3, h: 4), flags: [.enabled], fingerprint: "fp_00000000000000a1", secure: false,
    container: .none)

private func assemble(_ result: ReachResult, suppliedPID: Int? = 4242, gen: Int64 = 41) -> ObservationBody {
    ObservationGate.assemble(
        gen: gen, app: AppRef(bundleId: notesID, pid: suppliedPID, name: "Notes"), reach: result,
        window: WindowInfo(title: "SENTINEL-TITLE", frame: Rect(x: 0, y: 0, w: 800, h: 600)),
        capability: .axRich, elements: [sampleElement, sampleElement], truncated: true, walkUs: 1234)
}

private func canonical(_ body: ObservationBody) throws -> Data {
    try HCMessage(id: HCMessage.makeID(), agent: "agt_fixture", tsNs: 1, body: .observation(body))
        .encodeCanonical()
}

extension HCReachTests {
    @Test func shouldWalkOnlyForOK() {
        #expect(ObservationGate.shouldWalk(.ok))
        for code in nonOK {
            #expect(!ObservationGate.shouldWalk(code), "\(code)")
        }
    }

    @Test func nonOKBodiesDropElementsWindowAndWalkData() throws {
        for code in nonOK {
            let body = assemble(try reachResult(code))
            #expect(body.reach == code)
            #expect(body.elements.isEmpty)
            #expect(body.window == nil)
            #expect(body.capability == .axPartial)
            #expect(body.truncated == false)
            #expect(body.walkUs == 0)
            #expect(body.gen == 41)
            #expect(body.app.bundleId == notesID)
            #expect(body.app.name == "Notes")
        }
    }

    @Test func notRunningNullsASuppliedPID() throws {
        let body = assemble(try reachResult(.notRunning), suppliedPID: 4242)
        #expect(body.app.pid == nil)
        let text = String(decoding: try canonical(body), as: UTF8.self)
        #expect(text.contains("\"pid\":null"))
    }

    @Test func appPIDIsAlwaysTheVerifiedPIDNeverTheSuppliedOne() throws {
        for code in [ReachCode.ok, .offSpace, .minimized, .fullscreen, .offStage] {
            #expect(assemble(try reachResult(code), suppliedPID: 4242).app.pid == Int(notesPID))
            #expect(assemble(try reachResult(code), suppliedPID: nil).app.pid == Int(notesPID))
        }
        let ambiguous = FakeWorkspace(apps: [notesApp(pid: 812), notesApp(pid: 813)])
        let failClosed = try check(ambiguous, FakeAXCounter(count: 1), pid: nil)
        #expect(failClosed.code == .offSpace)
        #expect(assemble(failClosed, suppliedPID: 812).app.pid == nil)
    }

    @Test func okBodyKeepsTheWalk() throws {
        let body = assemble(try reachResult(.ok))
        #expect(body.reach == .ok)
        #expect(body.elements == [sampleElement, sampleElement])
        #expect(body.window?.title == "SENTINEL-TITLE")
        #expect(body.capability == .axRich)
        #expect(body.truncated)
        #expect(body.walkUs == 1234)
    }

    @Test func genIsTakenFromTheCallerForEveryCode() throws {
        for code in nonOK + [.ok] {
            #expect(assemble(try reachResult(code), gen: 7).gen == 7)
            #expect(assemble(try reachResult(code), gen: 8).gen == 8)
        }
    }

    @Test func everyBodyEncodesCanonicallyAndTheSchemaAcceptsIt() throws {
        for code in nonOK + [.ok] {
            let body = assemble(try reachResult(code))
            let line = try canonical(body)
            let decoded = try HCMessage.decode(line: line)
            #expect(decoded.body == .observation(body), "\(code)")
            if code != .ok {
                let text = String(decoding: line, as: UTF8.self)
                #expect(!text.contains("SENTINEL"), "\(code)")
                #expect(text.contains("\"elements\":[]"), "\(code)")
                #expect(text.contains("\"window\":null"), "\(code)")
            }
        }
    }

    @Test func schemaRejectsWhatTheAssemblerPrevents() throws {
        // The cross-field rules the assembler enforces are real schema rules: bypass it and encoding fails.
        let raw = ObservationBody(
            gen: 1, app: AppRef(bundleId: notesID, pid: 4242, name: "Notes"), window: nil, reach: .notRunning,
            capability: .axPartial, elements: [], truncated: false, walkUs: 0)
        #expect(throws: HCProtocolError.self) { try canonical(raw) }
        var withElements = raw
        withElements.app.pid = nil
        withElements.reach = .offSpace
        withElements.elements = [sampleElement]
        #expect(throws: HCProtocolError.self) { try canonical(withElements) }
    }
}
