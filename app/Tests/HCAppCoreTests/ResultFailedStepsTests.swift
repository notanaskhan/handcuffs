import Foundation
import Testing

@testable import HCAppCore

/// App channel 1.7 (chrome-task): steps the app failed are not gate denials. `launch_failed` (with the app's
/// name when known) and `steps_failed` each read as one plain sentence, never "every step was not allowed".
@Suite struct ResultFailedStepsTests {
    static func result(_ name: String) throws -> AppChannelCodec.TaskResult? {
        guard case .result(let r) = try AppChannelTaskTests.decode(name) else { return nil }
        return r
    }

    @Test func aFailedLaunchSaysItCouldntOpenTheApp() throws {
        let r = try #require(try Self.result("valid/result_launch_failed_app.json"))
        #expect(r.reason == .launchFailed && r.appName == "Google Chrome")
        #expect(TaskLines.result(r, mode: .live) == "I couldn't open Google Chrome.")
        let nameless = AppChannelCodec.TaskResult(
            task: r.task, agent: r.agent, outcome: .failed, reason: .launchFailed, planned: 0, denied: 1)
        #expect(TaskLines.result(nameless, mode: .live) == "I couldn't open the app.")
    }

    @Test func failedStepsAreNotDenials() throws {
        let r = try #require(try Self.result("valid/result_steps_failed.json"))
        let line = TaskLines.result(r, mode: .live)
        #expect(line == AppText.stepsFailed && !line.contains("not allowed"))
    }

    @Test func anAppNameOnAnyOtherReasonIsRefused() {
        #expect(throws: (any Error).self) {
            try AppChannelTaskTests.decode("invalid/result_app_name_wrong_reason.json")
        }
    }
}
