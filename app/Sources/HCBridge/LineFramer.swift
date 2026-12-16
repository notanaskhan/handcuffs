import Foundation

/// Splits a byte stream into `\n`-terminated lines. A line may span any number of reads. The cap counts
/// the trailing `\n` (same as `HCMessage.decode` and the brain), and an incomplete line is dropped as soon
/// as it can no longer fit, so the buffer never holds more than `maxLine` plus one read.
struct LineFramer {
    enum Failure: Error, Equatable {
        case lineTooLong
        case partialLineAtEOF
    }

    static let defaultMaxLine = 4 * 1024 * 1024

    let maxLine: Int
    private var buffer: [UInt8] = []
    /// Bytes before this offset in `buffer` are known to hold no `\n`.
    private var scanned = 0

    init(maxLine: Int = defaultMaxLine) {
        self.maxLine = maxLine
    }

    var bufferedCount: Int { buffer.count }

    /// Appends bytes and returns every complete line (each ending in `\n`), in order.
    mutating func push(_ bytes: UnsafeRawBufferPointer) throws(Failure) -> [Data] {
        buffer.append(contentsOf: bytes)
        var lines: [Data] = []
        var start = 0
        var index = scanned
        while let newline = buffer[index...].firstIndex(of: 0x0A) {
            guard newline - start + 1 <= maxLine else { throw .lineTooLong }
            lines.append(Data(buffer[start...newline]))
            start = newline + 1
            index = start
        }
        if start > 0 { buffer.removeFirst(start) }
        scanned = buffer.count
        // The rest has no `\n`; with one it would be at least count + 1 bytes long.
        guard buffer.count + 1 <= maxLine else { throw .lineTooLong }
        return lines
    }

    mutating func push(_ data: Data) throws(Failure) -> [Data] {
        var result: Result<[Data], Failure> = .success([])
        data.withUnsafeBytes { raw in
            do throws(Failure) {
                result = .success(try push(raw))
            } catch {
                result = .failure(error)
            }
        }
        return try result.get()
    }

    /// End of stream: anything still buffered is a partial line.
    func finish() throws(Failure) {
        guard buffer.isEmpty else { throw .partialLineAtEOF }
    }
}
