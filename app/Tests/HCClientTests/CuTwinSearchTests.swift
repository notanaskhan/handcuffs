import Foundation
import HCAccess
import Testing

@testable import HCClient

/// click-identity (ADR 0082): the bounded window walk for same-role, same-label candidates.
struct CuTwinSearchTests {
    /// window 100 → list 10 (far away) → row 11 "Select"; window → group 20 (zero area) → link 21 "Select"
    /// and link 22 "Details"; window → link 30 "Select" far from the region.
    static let tree: [Int: AXBatchFacts] = [
        100: facts("AXWindow", nil, (0, 0, 1000, 800), [10, 20, 30]),
        10: facts("AXList", nil, (600, 600, 200, 100), [11]),
        11: facts("AXLink", "Select", (600, 600, 100, 20), []),
        20: facts("AXGroup", nil, (0, 0, 0, 0), [21, 22]),
        21: facts("AXLink", "Select", (100, 100, 60, 20), []),
        22: facts("AXLink", "Details", (100, 100, 60, 20), []),
        30: facts("AXLink", "Select", (500, 500, 60, 20), []),
    ]

    static func facts(_ role: String, _ label: String?, _ f: (Double, Double, Double, Double), _ kids: [Int])
        -> AXBatchFacts
    {
        AXBatchFacts(
            role: role, subrole: nil, label: label, characters: nil,
            frame: AXRect(x: f.0, y: f.1, width: f.2, height: f.3), children: kids.map(axn))
    }

    func ids(_ nodes: [AXNode]) -> [Int] { nodes.compactMap { $0.handle(as: IdNode.self)?.id } }

    @Test func findsOnlySameRoleAndLabelInsideTheRegion() {
        var reads = 0
        let got = CuTwinSearch.find(
            window: axn(100), role: "AXLink", label: "Select",
            region: CuTwinSearch.region(around: AXRect(x: 100, y: 100, width: 60, height: 20)),
            read: { node in
                reads += 1
                return Self.tree[node.handle(as: IdNode.self)!.id]
            }, elapsedMs: { 0 })
        #expect(ids(got) == [21])
        #expect(reads == 6)  // the far list's row is never read (its list misses the region)
    }

    @Test func theWalkStopsAtItsBudget() {
        var clock = 0
        let got = CuTwinSearch.find(
            window: axn(100), role: "AXLink", label: "Select",
            region: AXRect(x: 0, y: 0, width: 1000, height: 1000),
            read: { node in
                clock += 100
                return Self.tree[node.handle(as: IdNode.self)!.id]
            }, elapsedMs: { clock })
        #expect(got.isEmpty)  // 150 ms: the window and one child only
    }
}
