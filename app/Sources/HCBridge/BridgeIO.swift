import Darwin
import Dispatch
import Foundation

/// Socket reads and writes for `Bridge`. Everything here runs on the bridge queue.
extension Bridge {
    /// Closes the fd after both sources are cancelled (cancel handlers run on the bridge queue).
    private final class FDCloser: @unchecked Sendable {
        private var remaining = 2
        private let fd: Int32

        init(fd: Int32) {
            self.fd = fd
        }

        func release() {
            remaining -= 1
            if remaining == 0 { Darwin.close(fd) }
        }
    }

    func installSources() {
        let closer = FDCloser(fd: fd)
        let read = DispatchSource.makeReadSource(fileDescriptor: fd, queue: queue)
        read.setEventHandler { [weak self] in _ = self?.readAvailable() }
        read.setCancelHandler { closer.release() }
        let write = DispatchSource.makeWriteSource(fileDescriptor: fd, queue: queue)
        write.setEventHandler { [weak self] in self?.flush() }
        write.setCancelHandler { closer.release() }
        readSource = read
        writeSource = write
        read.activate()
        write.activate()
        write.suspend()  // resumed only while output is pending
        writeSuspended = true
    }

    private var isOpen: Bool {
        switch state {
        case .handshaking, .connected: true
        case .idle, .closed: false
        }
    }

    /// One read: true when bytes were read and the session is still open (so another read may follow).
    func readAvailable() -> Bool {
        guard isOpen else { return false }
        let count = readBuffer.withUnsafeMutableBytes { Darwin.read(fd, $0.baseAddress, $0.count) }
        if count > 0 {
            let lines: [Data]
            do throws(LineFramer.Failure) {
                lines = try framer.push(Data(readBuffer[0..<count]))
            } catch {
                fail(.framing, .malformedReply)
                return false
            }
            for line in lines {
                handle(line: line)
                guard isOpen else { return false }
            }
            return true
        } else if count == 0 {
            do throws(LineFramer.Failure) {
                try framer.finish()
                fail(.eof, .closedBeforeHello)
            } catch {
                fail(.framing, .malformedReply)
            }
        } else {
            let code = errno
            if code == EAGAIN { return false }
            if code == EINTR { return isOpen }
            socketFailed(code)
        }
        return false
    }

    /// A read or write failed. During the handshake, a peer that hung up (EPIPE, ECONNRESET) is the same
    /// as EOF before any reply: a busy brain dropping the connection, so `Bridge.open` may retry.
    private func socketFailed(_ code: Int32) {
        let hungUp = code == EPIPE || code == ECONNRESET
        fail(.socketError(errno: code), hungUp ? .closedBeforeHello : .socketError(errno: code))
    }

    /// Appends to the output buffer and writes what the socket takes. Returns the error if this closed
    /// the session.
    func enqueue(_ data: Data) -> BridgeError? {
        guard output.count - outputOffset + data.count <= Self.maxOutputBytes else {
            fail(.writeOverflow, .writeOverflow)
            return .writeOverflow
        }
        output.append(contentsOf: data)
        return flush()
    }

    @discardableResult
    func flush() -> BridgeError? {
        guard isOpen else { return .closed }
        while outputOffset < output.count {
            let offset = outputOffset
            let written = output.withUnsafeBytes { raw in
                Darwin.write(fd, raw.baseAddress! + offset, raw.count - offset)
            }
            if written > 0 {
                outputOffset += written
                continue
            }
            let code = written == 0 ? EAGAIN : errno
            if code == EINTR { continue }
            if code == EAGAIN {
                if outputOffset >= 1024 * 1024 {
                    output.removeFirst(outputOffset)
                    outputOffset = 0
                }
                if writeSuspended {
                    writeSuspended = false
                    writeSource?.resume()
                }
                return nil
            }
            socketFailed(code)
            return .socketError(errno: code)
        }
        output = []
        outputOffset = 0
        if !writeSuspended {
            writeSuspended = true
            writeSource?.suspend()
        }
        return nil
    }
}
