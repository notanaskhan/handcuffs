import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import Testing

/// chrome-task: a browser's own controls (address bar, tabs, back/forward) and the focused element must
/// survive the 400-row cap however much web content the page has. A window's native rows are emitted before
/// its web areas' content, windows in order (web-act: the front window whole first); row identity (paths,
/// fingerprints) is unchanged, only the order moves.
extension HCAccessWalkTests {
    static let toolbarLabels = ["Back", "Forward", "Tab 1", "Tab 2", "New Tab", "Address and search bar"]

    /// A Chrome-shaped window: a content group holding a web area of `links` link rows (in groups of 200,
    /// the per-node child cap) and, after them, a focused search field; then the toolbar, AFTER the web
    /// area in child order. Returns the fake and the focused field.
    static func chromeShaped(links: Int = 600) -> (FakeAXBackend, focus: Int) {
        let fake = FakeAXBackend()
        let window = fake.add(
            element("AXWindow", title: "Chrome", frame: AXRect(x: 0, y: 0, width: 1200, height: 900)))
        let content = fake.add(element("AXGroup"), under: window)
        let web = fake.add(element("AXWebArea", title: "Page"), under: content)
        var made = 0
        while made < links {
            let group = fake.add(element("AXGroup"), under: web)
            for _ in 0..<min(200, links - made) {
                fake.add(element("AXLink", title: "Link \(made)"), under: group)
                made += 1
            }
        }
        let form = fake.add(element("AXGroup"), under: web)
        fake.add(element("AXStaticText", value: .string("Email")), under: form)
        let focus = fake.add(element("AXTextField", value: .string("me")), under: form)
        let toolbar = fake.add(element("AXToolbar"), under: window)
        fake.add(element("AXButton", title: "Back"), under: toolbar)
        fake.add(element("AXButton", title: "Forward"), under: toolbar)
        let tabs = fake.add(element("AXTabGroup"), under: toolbar)
        fake.add(element("AXRadioButton", title: "Tab 1"), under: tabs)
        fake.add(element("AXRadioButton", title: "Tab 2"), under: tabs)
        fake.add(element("AXButton", title: "New Tab"), under: toolbar)
        fake.add(element("AXTextField", description: "Address and search bar"), under: toolbar)
        fake.appFocused = focus
        return (fake, focus)
    }

    static func uncapped() -> WalkLimits {
        var limits = WalkLimits()
        limits.maxRows = 100_000
        return limits
    }

    /// The row's identity and content with the window's default-button fact left out (a cut walk makes it
    /// unknown by design).
    static func identity(_ row: WalkRow) -> WalkRow {
        var row = row
        row.windowDefaultButton = nil
        return row
    }

    @Test func chromesControlsAndFocusSurviveTheRowCap() throws {
        let (fake, _) = Self.chromeShaped()
        let result = walk(fake)
        #expect(result.rows.count <= 400)
        #expect(result.truncated)
        #expect(result.reason == .cap)
        let labels = Set(result.rows.compactMap(\.label))
        for label in Self.toolbarLabels { #expect(labels.contains(label), "missing \(label)") }
        let focused = result.rows.filter { $0.flags.contains(.focused) }
        #expect(focused.count == 1)
        #expect(focused.first?.role == "AXTextField")
        #expect(focused.first?.value == "me")

        let (full, _) = Self.chromeShaped()
        let all = walk(full, limits: Self.uncapped())
        #expect(!all.truncated)
        for label in Self.toolbarLabels {
            let capped = try #require(result.rows.first { $0.label == label })
            let whole = try #require(all.rows.first { $0.label == label })
            #expect(Self.identity(capped) == Self.identity(whole))
        }
        let wholeFocus = try #require(all.rows.first { $0.flags.contains(.focused) })
        #expect(Self.identity(try #require(focused.first)) == Self.identity(wholeFocus))
        #expect(wholeFocus.near == "Email")
        let elements = ObservationRows.elements(from: result.rows).map(\.fingerprint)
        let fullElements = ObservationRows.elements(from: all.rows).map(\.fingerprint)
        #expect(Set(elements).isSubset(of: Set(fullElements)))
    }

    @Test func nativeRowsComeBeforeWebContentButTheWebAreaRowKeepsItsPlace() throws {
        let (fake, _) = Self.chromeShaped(links: 3)
        let labels = walk(fake, limits: Self.uncapped()).rows.map { $0.label ?? $0.value ?? $0.role }
        #expect(
            labels == [
                "Chrome", "Page", "AXToolbar", "Back", "Forward", "AXTabGroup", "Tab 1", "Tab 2", "New Tab",
                "Address and search bar", "Link 0", "Link 1", "Link 2", "Email", "me",
            ])
    }

    @Test func deferredWebRowsKeepTheirPathsContextAndFacts() throws {
        let (fake, _) = Self.chromeShaped(links: 3)
        let rows = walk(fake, limits: Self.uncapped()).rows
        let link = try #require(rows.first { $0.label == "Link 2" })
        #expect(
            link.axPath == [
                AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXWebArea", index: 0),
                AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXLink", index: 2),
            ])
        #expect(link.inWeb == true)
        #expect(link.windowTitle == "Chrome")
        #expect(link.windowOrigin == WalkPoint(x: 0, y: 0))
        #expect(link.windowDefaultButton == false)
        let back = try #require(rows.first { $0.label == "Back" })
        #expect(
            back.axPath == [AXPathStep(role: "AXToolbar", index: 0), AXPathStep(role: "AXButton", index: 0)])
        #expect(back.inWeb == false)
    }

    /// web-act: each window whole (native, then its web content) before the next, frontmost first, so a
    /// background window's toolbar never pushes the front page out under the cap.
    @Test func eachWindowsNativeRowsComeBeforeItsOwnWebContentFrontWindowFirst() {
        let fake = FakeAXBackend()
        for name in ["One", "Two"] {
            let window = fake.add(element("AXWindow", title: name))
            let web = fake.add(element("AXWebArea", title: "\(name) page"), under: window)
            fake.add(element("AXLink", title: "\(name) link"), under: web)
            let inner = fake.add(element("AXWebArea", title: "\(name) frame"), under: web)
            fake.add(element("AXButton", title: "\(name) inner"), under: inner)
            fake.add(element("AXButton", title: "\(name) native"), under: window)
        }
        let labels = walk(fake).rows.map(\.label)
        #expect(
            labels == [
                "One", "One page", "One native", "One link", "One frame", "One inner", "Two", "Two page",
                "Two native", "Two link", "Two frame", "Two inner",
            ])
    }

    /// An unlabelled cell takes its first static text as child text; a web area inside it is walked in
    /// place so that text (a fingerprint input) is the same as before.
    @Test func aWebAreaInsideAnUnlabelledCellIsWalkedInPlace() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W"))
        let cell = fake.add(element("AXCell"), under: window)
        let web = fake.add(element("AXWebArea", title: "Card"), under: cell)
        fake.add(element("AXStaticText", value: .string("Inside")), under: web)
        fake.add(element("AXButton", title: "After"), under: window)
        let rows = walk(fake).rows
        #expect(rows.map { $0.label ?? $0.value ?? $0.role } == ["W", "AXCell", "Card", "Inside", "After"])
        #expect(rows.first { $0.role == "AXCell" }?.childText == "Inside")
    }

    /// A tree with no web area walks exactly as before: plain depth-first preorder.
    @Test func aTreeWithoutWebAreasWalksInDepthFirstOrder() {
        let fake = FakeAXBackend()
        var expected: [String] = []
        func add(_ role: String, _ title: String?, under parent: Int?) -> Int {
            if let title {
                expected.append(title)
            } else if !AXRolesTestView.structural.contains(role) {
                expected.append(role)
            }
            return fake.add(element(role, title: title), under: parent)
        }
        for name in ["A", "B"] {
            let window = add("AXWindow", name, under: nil)
            let split = add("AXSplitGroup", nil, under: window)
            let left = add("AXGroup", "\(name) left", under: split)
            _ = add("AXButton", "\(name) one", under: left)
            let inner = add("AXGroup", nil, under: left)
            _ = add("AXCheckBox", "\(name) two", under: inner)
            _ = add("AXToolbar", nil, under: split)
            _ = add("AXTextField", "\(name) field", under: window)
        }
        let result = walk(fake)
        #expect(result.rows.map { $0.label ?? $0.role } == expected)
        #expect(!result.truncated)
    }

    /// F186 Rev 4 across the deferred pass: a hosting view found only in a window's web content makes the
    /// whole window's default-button fact unknown (its native rows too); the other window keeps its fact.
    @Test func aHostingViewInDeferredWebContentSealsOnlyItsWindow() {
        let fake = FakeAXBackend()
        let one = fake.add(element("AXWindow", title: "One"))
        let web = fake.add(element("AXWebArea", title: "Page"), under: one)
        fake.add(element("AXGroup", title: "Host", subrole: "AXHostingView"), under: web)
        fake.add(element("AXButton", title: "One native"), under: one)
        let two = fake.add(element("AXWindow", title: "Two"))
        fake.add(element("AXButton", title: "Two native"), under: two)
        let rows = walk(fake).rows
        let byLabel = Dictionary(uniqueKeysWithValues: rows.compactMap { r in r.label.map { ($0, r) } })
        for label in ["One", "Page", "Host", "One native"] {
            #expect(byLabel[label]?.windowDefaultButton == nil, "\(label)")
        }
        for label in ["Two", "Two native"] {
            #expect(byLabel[label]?.windowDefaultButton == false, "\(label)")
        }
    }

    @Test func aDefaultButtonFactReachesDeferredWebRows() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "One"))
        let web = fake.add(element("AXWebArea", title: "Page"), under: window)
        fake.add(element("AXTextField", title: "Find"), under: web)
        let buy = fake.add(element("AXButton", title: "Buy"), under: window)
        fake.update(window) { $0.defaultButton = buy }
        let rows = walk(fake).rows
        #expect(rows.allSatisfy { $0.windowDefaultButton == true })
        #expect(rows.last?.label == "Find")
    }

    /// A walk cut in the deferred pass leaves the cut window's facts unknown on all its rows.
    @Test func aWalkCutInTheDeferredPassLeavesThatWindowUnknown() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "One"))
        let web = fake.add(element("AXWebArea", title: "Page"), under: window)
        for index in 0..<5 { fake.add(element("AXLink", title: "L\(index)"), under: web) }
        fake.add(element("AXButton", title: "Native"), under: window)
        var limits = WalkLimits()
        limits.maxRows = 5
        let result = walk(fake, limits: limits)
        #expect(result.rows.map(\.label) == ["One", "Page", "Native", "L0", "L1"])
        #expect(result.truncated)
        #expect(result.rows.allSatisfy { $0.windowDefaultButton == nil })
    }

    /// web-act: under the cap, the front window's page beats a background window's native rows.
    @Test func theFrontWindowsPageSurvivesTheCapBeforeABackgroundWindow() {
        let fake = FakeAXBackend()
        let front = fake.add(element("AXWindow", title: "Front"))
        let web = fake.add(element("AXWebArea", title: "Page"), under: front)
        fake.add(element("AXTextField", title: "Search"), under: web)
        fake.add(element("AXButton", title: "Front native"), under: front)
        let back = fake.add(element("AXWindow", title: "Back"))
        for index in 0..<5 { fake.add(element("AXButton", title: "Back \(index)"), under: back) }
        var limits = WalkLimits()
        limits.maxRows = 5
        let result = walk(fake, limits: limits)
        #expect(result.rows.map(\.label) == ["Front", "Page", "Front native", "Search", "Back"])
        #expect(result.truncated)
    }
}

/// The walker's structural roles (no row when unlabelled), mirrored for the depth-first expectation.
enum AXRolesTestView {
    static let structural: Set<String> = ["AXGroup", "AXScrollArea", "AXSplitGroup", "AXLayoutArea"]
}
