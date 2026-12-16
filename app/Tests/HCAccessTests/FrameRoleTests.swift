import HCAccess
import HCAccessTestSupport
import Testing

extension HCAccessWalkTests {
    private func walkFrame(_ rect: AXRect?) throws -> (WalkFrame, Int) {
        let (fake, _) = groupOf([element("AXButton", title: "B", frame: rect)])
        let result = walk(fake)
        let row = try #require(result.rows.last)
        #expect(row.label == "B", "row kept")
        return (row.frame, result.errors)
    }

    @Test func frameMissingIsZeroWithoutError() throws {
        let (got, errors) = try walkFrame(nil)
        #expect(got == .zero)
        #expect(errors == 0)
    }

    @Test func frameNonFiniteIsZeroAndCountsError() throws {
        let bad: [AXRect] = [
            AXRect(x: .nan, y: 1, width: 1, height: 1), AXRect(x: 1, y: .infinity, width: 1, height: 1),
            AXRect(x: 1, y: 1, width: -.infinity, height: 1), AXRect(x: 1, y: 1, width: 1, height: .nan),
        ]
        for rect in bad {
            let (got, errors) = try walkFrame(rect)
            #expect(got == .zero, "\(rect)")
            #expect(errors == 1, "\(rect)")
        }
    }

    @Test func frameNegativeSizeClampsToZero() throws {
        let (got, errors) = try walkFrame(AXRect(x: -20, y: -30, width: -5, height: -1e12))
        #expect(got == frame(-20, -30, 0, 0))
        #expect(errors == 0)
    }

    @Test func frameHugeValuesClampWithoutTrapping() throws {
        let (big, _) = try walkFrame(AXRect(x: 1e12, y: -1e12, width: 1e12, height: 1e300))
        #expect(big == frame(1_000_000, -1_000_000, 1_000_000, 1_000_000))
        let (max, _) = try walkFrame(
            AXRect(x: .greatestFiniteMagnitude, y: -.greatestFiniteMagnitude, width: 0, height: 0))
        #expect(max == frame(1_000_000, -1_000_000, 0, 0))
    }

    @Test func frameRoundsTowardZero() throws {
        let (got, _) = try walkFrame(AXRect(x: 10.9, y: -10.9, width: 3.99, height: 0.5))
        #expect(got == frame(10, -10, 3, 0))
    }

    @Test func invalidRolesBecomeUnknown() throws {
        let bad = [
            String(repeating: "A", count: 65), "AX Button", "AXBüttön", "", "AX1", "AX-Button", "AX\n",
        ]
        for role in bad {
            let (fake, _) = groupOf([element(role, title: "X")])
            #expect(walk(fake).rows.last?.role == "AXUnknown", "\(role.debugDescription)")
        }
    }

    @Test func validRolesPassThroughRaw() throws {
        for role in ["AXButton", String(repeating: "a", count: 64), "X", "AXSomeFutureRole"] {
            let (fake, _) = groupOf([element(role, title: "X")])
            #expect(walk(fake).rows.last?.role == role)
        }
    }

    /// F024 security review: a missing role seals the subtree like a thrown role read (F022 walked it).
    @Test func noRoleIsNotEmittedAndChildrenAreSealed() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let anonymous = fake.add(element(nil, title: "Anon"), under: window)
        let button = fake.add(element("AXButton"), under: anonymous)
        let result = walk(fake)
        #expect(result.rows.map(\.role) == ["AXWindow"])
        #expect(result.secureChildrenSkipped == 1)
        #expect(!fake.requests.contains { $0.index == button })
    }

    @Test func labelledStructuralRolesAreEmitted() throws {
        for role in ["AXGroup", "AXScrollArea", "AXSplitGroup", "AXLayoutArea"] {
            let unlabelled = groupOf([element(role)]).0
            #expect(walk(unlabelled).rows.map(\.role) == ["AXWindow"], "\(role)")
            let labelled = groupOf([element(role, description: "Pane")]).0
            #expect(walk(labelled).rows.last?.role == role)
        }
    }
}
