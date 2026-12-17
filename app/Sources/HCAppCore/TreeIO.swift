import Darwin
import Dispatch
import Foundation

/// F101 (§ 0.3 layer 1): the tree's stop line. One non-blocking `write` of one byte; EAGAIN (the pipe is full of
/// stops already) and EPIPE (no reader left) are both fine. The fd has `F_SETNOSIGPIPE`, so EPIPE is never a
/// signal. Never blocks, never throws; safe to call from the main thread before anything else.
public protocol StopWriting: Sendable {
    func writeStop()
    func close()
}

public final class StopLine: StopWriting, @unchecked Sendable {
    private let lock = NSLock()
    private var fd: Int32

    public init(fd: Int32) { self.fd = fd }

    public func writeStop() {
        let fd = lock.withLock { self.fd }
        guard fd >= 0 else { return }
        var byte: UInt8 = 0x73
        _ = Darwin.write(fd, &byte, 1)
    }

    public func close() {
        let fd = lock.withLock {
            defer { self.fd = -1 }
            return self.fd
        }
        if fd >= 0 { Darwin.close(fd) }
    }
}

/// F101: the app's end of the app channel. Reads on `queue` (a dispatch read source) and hands each decoded
/// line to `onMessage`, a bad line to `onInvalid`, EOF to `onClosed` (all on `queue`). Writes never block: the
/// fd is non-blocking and the outbox holds at most `outboxLimit` messages (a full outbox drops the new one and
/// counts it); a partial write is finished by a write source.
public protocol ChannelWriting: Sendable {
    /// Whether the line was queued (F180: a refused `task` is reported to the task bar, never retried).
    @discardableResult func send(_ message: AppChannelCodec.AppMessage) -> Bool
    func shutdownWrite()
    func close()
}

public final class TreeChannel: ChannelWriting, @unchecked Sendable {
    public static let outboxLimit = 8

    private let fd: Int32
    private let queue: DispatchQueue
    private let lock = NSLock()
    private var outbox: [Data] = []
    private var partial = Data()
    private var reader: DispatchSourceRead?
    private var writer: DispatchSourceWrite?
    private var writerRunning = false
    private var closed = false
    private var readerDone = false
    private var closeOnCancel = false
    private var buffer = Data()
    public private(set) var dropped = 0

    public init(fd: Int32, queue: DispatchQueue) {
        self.fd = fd
        self.queue = queue
        _ = fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK)
    }

    public func start(
        onMessage: @escaping @Sendable (AppChannelCodec.BrainMessage) -> Void,
        onInvalid: @escaping @Sendable () -> Void, onClosed: @escaping @Sendable () -> Void
    ) {
        let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: queue)
        source.setEventHandler { [self] in
            var chunk = [UInt8](repeating: 0, count: 65536)
            let count = chunk.withUnsafeMutableBytes { Darwin.read(fd, $0.baseAddress, 65536) }
            if count < 0, errno == EAGAIN || errno == EINTR { return }
            guard count > 0 else {
                source.cancel()
                onClosed()
                return
            }
            buffer.append(contentsOf: chunk[0..<count])
            while let newline = buffer.firstIndex(of: 0x0A) {
                let line = buffer[buffer.startIndex..<newline]
                buffer = Data(buffer[(newline + 1)...])
                do {
                    onMessage(try AppChannelCodec.decode(Data(line)))
                } catch {
                    onInvalid()
                }
            }
            if buffer.count > AppChannelCodec.maxLine {
                buffer = Data()
                onInvalid()
            }
        }
        source.setCancelHandler { [self] in readerCancelled() }
        lock.withLock { reader = source }
        source.activate()
    }

    @discardableResult
    public func send(_ message: AppChannelCodec.AppMessage) -> Bool {
        let start = lock.withLock { () -> Bool in
            guard !closed else { return false }
            if outbox.count >= Self.outboxLimit {
                dropped += 1
                return false
            }
            guard let line = try? AppChannelCodec.encode(message) else { return false }  // never sent
            outbox.append(line)
            return true
        }
        if start { flush() }
        return start
    }

    /// Writes what it can now; the rest waits for the write source. Never blocks.
    func flush() {
        lock.withLock {
            while !closed {
                if partial.isEmpty {
                    guard !outbox.isEmpty else { break }
                    partial = outbox.removeFirst()
                }
                let written = partial.withUnsafeBytes { Darwin.write(fd, $0.baseAddress, partial.count) }
                if written < 0 {
                    if errno == EAGAIN || errno == EINTR {
                        armWriter()
                        return
                    }
                    outbox.removeAll()  // EPIPE or worse: the tree is gone
                    partial = Data()
                    return
                }
                partial = Data(partial.dropFirst(written))
                if !partial.isEmpty {
                    armWriter()
                    return
                }
            }
        }
    }

    /// Under `lock`.
    private func armWriter() {
        if writer == nil {
            let source = DispatchSource.makeWriteSource(fileDescriptor: fd, queue: queue)
            source.setEventHandler { [weak self] in
                guard let self else { return }
                self.lock.withLock {
                    if self.writerRunning {
                        self.writerRunning = false
                        self.writer?.suspend()
                    }
                }
                self.flush()
            }
            writer = source
            writerRunning = true
            source.activate()
        } else if !writerRunning {
            writerRunning = true
            writer?.resume()
        }
    }

    public func shutdownWrite() {
        _ = Darwin.shutdown(fd, SHUT_WR)
    }

    /// Cancels the sources and closes the fd, once. With a read source still registered, the fd is closed in its
    /// cancel handler (libdispatch: never close a source's fd before its cancellation has finished).
    public func close() {
        let taken = lock.withLock { () -> (DispatchSourceRead?, DispatchSourceWrite?, Bool)? in
            guard !closed else { return nil }
            closed = true
            closeOnCancel = reader != nil && !readerDone
            defer {
                reader = nil
                writer = nil
            }
            return (closeOnCancel ? reader : nil, writer, writerRunning)
        }
        guard let (read, write, running) = taken else { return }
        if let write {
            if !running { write.resume() }  // a suspended source must be resumed before it can be cancelled
            write.cancel()
        }
        if let read {
            read.cancel()
        } else {
            Darwin.close(fd)
        }
    }

    private func readerCancelled() {
        let close = lock.withLock { () -> Bool in
            readerDone = true
            return closeOnCancel
        }
        if close { Darwin.close(fd) }
    }
}
