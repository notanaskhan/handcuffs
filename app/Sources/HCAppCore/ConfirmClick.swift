import CoreGraphics

/// F153 (contract § 1.4, Rev 2 R4/R5/R6/R7; ADR 0053): the pure rules behind a click on the pop-up. AppKit reads
/// the facts off the real event (HCAppUI/ConfirmButton); these decide.

/// What one mouse event says about where it came from (fields 41 and 45 of its event, the user data field and
/// the subtype). Read, never written: the app posts nothing.
public struct EventOrigin: Sendable, Equatable {
    public let sourcePid: Int64
    public let sourceStateID: Int64
    public let userData: Int64
    public let subtype: Int64

    public init(sourcePid: Int64, sourceStateID: Int64, userData: Int64 = 0, subtype: Int64 = 0) {
        self.sourcePid = sourcePid
        self.sourceStateID = sourceStateID
        self.userData = userData
        self.subtype = subtype
    }
}

/// R6: only an event the HID system made counts: source pid 0 and the HID-system state (1). A posted event
/// carries its poster's pid or another state; a missing event (nil) is refused. Widening this rule needs a
/// measured ADR amendment and a security re-review (batch B C4).
public enum ConfirmOrigin {
    // the HID-system state id (CoreGraphics event types header :483)
    public static let hidSystemState: Int64 = 1

    public static func isHuman(_ origin: EventOrigin?) -> Bool {
        guard let origin else { return false }
        return origin.sourcePid == 0 && origin.sourceStateID == hidSystemState
    }
}

/// R7: assistive pointers (Voice Control, Switch Control, Mouse Keys, dwell clicks) must not approve. Refused on
/// any fact that tells such a click apart from a hardware one: a non-zero user data field or a non-zero mouse
/// subtype (tablet point / proximity). Batch B C5b measures each method; one that can't be told apart is a
/// residual for the human (ADR 0053), and the feature waits for that decision.
///
/// music-fixes (human 2026-12-22, Yes "wasn't registering"): the mouse subtype may be 0 (a mouse) or 3, the touch
/// subtype a built-in trackpad's clicks carry (`NX_SUBTYPE_MOUSE_TOUCH`, IOLLEvent.h; `NSEventSubtypeTouch`).
/// Tablet point / proximity (1, 2) and any other value are still refused; the origin rule is unchanged.
public enum ConfirmAssist {
    /// Mouse subtypes a real pointer click may carry: default (0) and touch (3, a trackpad).
    public static let pointerSubtypes: Set<Int64> = [0, 3]

    public static func refuses(_ origin: EventOrigin?) -> Bool {
        guard let origin else { return true }
        return origin.userData != 0 || !pointerSubtypes.contains(origin.subtype)
    }
}

/// R4: one click is an answer only when the mouse-down and the mouse-up are on the same button, the up is
/// inside it, both came while the card was armed in the same epoch (a hide in between moves it; epochs never
/// repeat across cards), both are single clicks, and both events pass the origin and assistive checks.
public enum ClickGate {
    public struct Press: Sendable, Equatable {
        public let button: ConfirmCardModel.Button
        public let inside: Bool
        public let epoch: Int?
        public let origin: EventOrigin?
        public let clickCount: Int

        public init(
            button: ConfirmCardModel.Button, inside: Bool, epoch: Int?, origin: EventOrigin?,
            clickCount: Int = 1
        ) {
            self.button = button
            self.inside = inside
            self.epoch = epoch
            self.origin = origin
            self.clickCount = clickCount
        }
    }

    public static func decide(down: Press?, up: Press, armed: Int?) -> ConfirmCardModel.Button? {
        guard let down, let armed, down.button == up.button, up.inside, down.inside else { return nil }
        guard down.clickCount == 1, up.clickCount == 1 else { return nil }  // never a double click
        guard down.epoch == armed, up.epoch == armed else { return nil }
        for origin in [down.origin, up.origin] {
            guard ConfirmOrigin.isHuman(origin), !ConfirmAssist.refuses(origin) else { return nil }
        }
        return up.button
    }
}

/// R5: the card goes on the screen under the pointer (else the main screen, else the first), top right of its
/// visible frame, inset `inset` points.
public enum CardPlacement {
    public static let inset: CGFloat = 12

    public struct Screen: Sendable, Equatable {
        public let frame: CGRect
        public let visible: CGRect

        public init(frame: CGRect, visible: CGRect) {
            self.frame = frame
            self.visible = visible
        }
    }

    public static func frame(pointer: CGPoint, screens: [Screen], main: Int?, size: CGSize) -> CGRect? {
        let index =
            screens.firstIndex { $0.frame.contains(pointer) } ?? main.flatMap {
                screens.indices.contains($0) ? $0 : nil
            }
            ?? (screens.isEmpty ? nil : 0)
        guard let index else { return nil }
        let area = screens[index].visible
        let width = min(size.width, area.width - 2 * inset)
        let height = min(size.height, area.height - 2 * inset)
        return CGRect(
            x: area.maxX - inset - width, y: area.maxY - inset - height, width: width, height: height)
    }
}
