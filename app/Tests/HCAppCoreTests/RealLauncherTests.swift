import Darwin
import Dispatch
import Foundation
import Testing

@testable import HCAppCore

/// F101 with real processes (offline; a /bin/sh stand-in brain in a temp dir, never the real brain, never a
/// client): the descriptors and session the brain gets (I8, R3, R5), group emptiness on the real kernel (Rev 3),
/// and test step 4 for real: a brain that ignores SIGTERM and leaves a grandchild is gone after the quit, with
/// nothing left in its group; the app's fd count is unchanged over many respawns.
@Suite(.serialized) struct RealLauncherTests {
    static let script = """
        #!/bin/sh
        mode=$(cat "$HOME/mode")
        fds=""
        for n in 0 1 2 3 4 5 6 7 8 9; do [ -e /dev/fd/$n ] && fds="$fds$n "; done
        echo "$fds" > "$HOME/fds"
        ps -o pgid=,tty=,stat= -p $$ > "$HOME/ps"
        echo $$ > "$HOME/pid"
        case "$mode" in
          keyed) exec 2>>"$HOME/stderr"; env > "$HOME/env"; echo "$0 $*" > "$HOME/argv"; echo "brain says hi" >&2
                 sleep 0.05 & wait; exit 0 ;;
          healthy) sleep 0.05 & wait; exit 0 ;;
          grandchild) sleep 60 & echo $! > "$HOME/gc"; exit 0 ;;
          stubborn) trap '' TERM; sleep 60 & echo $! > "$HOME/gc"; while :; do sleep 1; done ;;
        esac
        """

    final class Home {
        let dir: String
        let spec: SessionSpec

        init(mode: String) throws {
            dir = (NSTemporaryDirectory() as NSString).appendingPathComponent(
                "hc-f101-brain-\(UUID().uuidString)")
            try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
            chmod(dir, 0o755)
            let brain = dir + "/hc"
            try RealLauncherTests.script.write(toFile: brain, atomically: false, encoding: .utf8)
            chmod(brain, 0o755)
            try mode.write(toFile: dir + "/mode", atomically: false, encoding: .utf8)
            let location = try BrainLocator.check(path: brain).get()
            spec = SessionSpec(brain: location, env: BrainEnvironment(from: ["HOME": dir, "PATH": "/evil"]))
        }

        deinit { try? FileManager.default.removeItem(atPath: dir) }

        func read(_ name: String) -> String? {
            try? String(contentsOfFile: dir + "/" + name, encoding: .utf8).trimmingCharacters(
                in: .whitespacesAndNewlines)
        }
    }

    static func wait(_ seconds: Double, until check: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            if check() { return true }
            Thread.sleep(forTimeInterval: 0.01)
        }
        return check()
    }

    static func openFDs() -> Int {
        (try? FileManager.default.contentsOfDirectory(atPath: "/dev/fd").count) ?? -1
    }

    @Test func theBrainGetsExactlyFds0To4ANewSessionAndNoTerminal() throws {
        let home = try Home(mode: "healthy")
        let launched = try RealSpawnLauncher().launch(home.spec)
        defer {
            close(launched.channel)
            close(launched.stopWrite)
        }
        #expect(Self.wait(10) { home.read("ps") != nil && home.read("pid") != nil })
        #expect(home.read("fds") == "0 1 2 3 4")  // I8, M16
        // pgid, tty, stat (s: session leader)
        let ps = home.read("ps")!.split(separator: " ").map(String.init)
        #expect(ps.count == 3 && ps[0] == String(launched.pid) && ps[1] == "??" && ps[2].contains("s"))
        #expect(fcntl(launched.stopWrite, F_GETNOSIGPIPE) == 1)  // M34
        var on: Int32 = 0
        var size = socklen_t(MemoryLayout<Int32>.size)
        getsockopt(launched.channel, SOL_SOCKET, SO_NOSIGPIPE, &on, &size)
        #expect(on != 0)
        #expect(fcntl(launched.stopWrite, F_GETFL) & O_NONBLOCK != 0)
        #expect(fcntl(launched.channel, F_GETFD) & FD_CLOEXEC != 0)
        _ = Self.wait(10) { RealGroupControl().probeErrno(launched.pid) != 0 }
        _ = RealGroupControl().reap(launched.pid)
    }

    @Test func aHealthyTreeIsGoneAfterItsLeaderExitsWithNoSignal() throws {
        let home = try Home(mode: "healthy")
        let launcher = RealSpawnLauncher()
        let launched = try launcher.launch(home.spec)
        defer {
            close(launched.channel)
            close(launched.stopWrite)
        }
        let exited = DispatchSemaphore(value: 0)
        _ = launcher.watchExit(launched.pid, queue: DispatchQueue(label: "test.exit")) { exited.signal() }
        #expect(exited.wait(timeout: .now() + 10) == .success)
        let group = RealGroupControl()
        // Rev 3: the zombie leader alone gives EPERM; with the exit fired that is gone, in well under 3 s.
        #expect(
            Self.wait(0.5) {
                GroupProbe.state(errno: group.probeErrno(launched.pid), leaderExited: true) == .gone
            })
        #expect(group.probeErrno(launched.pid) == EPERM)
        #expect(group.reap(launched.pid) == 0)  // reaped only now (rule i)
        #expect(group.probeErrno(launched.pid) == ESRCH)
    }

    @Test func aZombieLeaderWithALiveGrandchildIsNotGone() throws {
        let home = try Home(mode: "grandchild")
        let launcher = RealSpawnLauncher()
        let launched = try launcher.launch(home.spec)
        defer {
            close(launched.channel)
            close(launched.stopWrite)
        }
        let exited = DispatchSemaphore(value: 0)
        _ = launcher.watchExit(launched.pid, queue: DispatchQueue(label: "test.exit")) { exited.signal() }
        #expect(exited.wait(timeout: .now() + 10) == .success)
        let group = RealGroupControl()
        #expect(GroupProbe.state(errno: group.probeErrno(launched.pid), leaderExited: true) == .alive)
        group.send(SIGKILL, toGroup: launched.pid)
        #expect(
            Self.wait(5) {
                GroupProbe.state(errno: group.probeErrno(launched.pid), leaderExited: true) == .gone
            })
        _ = group.reap(launched.pid)
        let grandchild = pid_t(home.read("gc") ?? "") ?? 0
        #expect(grandchild > 0 && kill(grandchild, 0) != 0)
    }

    @Test func quitLeavesNothingOfAStubbornBrainAndRepliesOnce() throws {  // test step 4
        let home = try Home(mode: "stubborn")
        let queue = DispatchQueue(label: "test.host")
        let location = home.spec.brain
        let replies = Counter()
        let host = queue.sync {
            SessionHost(
                queue: queue, launcher: RealSpawnLauncher(), group: RealGroupControl(),
                scheduler: DispatchScheduler(queue: queue), locate: { .success(location) },
                environment: ["HOME": home.dir], onChange: { _ in })
        }
        queue.sync { host.start() }
        #expect(Self.wait(10) { home.read("gc") != nil })
        let pid = pid_t(home.read("pid")!)!
        let grandchild = pid_t(home.read("gc")!)!
        let started = Date()
        queue.sync { host.quit { _ in replies.add() } }
        #expect(Self.wait(5) { replies.value == 1 })
        #expect(Date().timeIntervalSince(started) < 4)  // capped (2.5 s + slack on a loaded machine)
        #expect(Self.wait(3) { killpg(pid, 0) != 0 && errno == ESRCH })
        #expect(kill(grandchild, 0) != 0)
        Thread.sleep(forTimeInterval: 0.3)
        #expect(replies.value == 1 && queue.sync { host.spawned } == 1)
    }

    @Test func theAppsDescriptorsDontGrowOverManyRespawns() throws {
        let home = try Home(mode: "healthy")
        let queue = DispatchQueue(label: "test.host")
        let location = home.spec.brain
        var timing = SessionHost.Timing()
        timing.crashLimit = 1000
        let before = Self.openFDs()
        let host = queue.sync {
            SessionHost(
                queue: queue, launcher: RealSpawnLauncher(), group: RealGroupControl(),
                scheduler: DispatchScheduler(queue: queue), locate: { .success(location) },
                environment: ["HOME": home.dir], timing: timing, onChange: { _ in })
        }
        queue.sync { host.start() }
        #expect(Self.wait(60) { queue.sync { host.spawned } >= 20 })
        let replies = Counter()
        queue.sync { host.quit { _ in replies.add() } }
        #expect(Self.wait(5) { replies.value == 1 })
        #expect(Self.wait(3) { Self.openFDs() == before })  // M32
    }
}

final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    func add() { lock.withLock { count += 1 } }
    var value: Int { lock.withLock { count } }
}
