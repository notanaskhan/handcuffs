import AVFAudio
import Foundation

/// The converted samples of one chunk. Lives in memory only until the analyzer consumes it.
public struct RealPCMPayload: AudioPayload, @unchecked Sendable {
    public let buffer: AVAudioPCMBuffer
}

/// The microphone (ADR 0016): the only file that touches AVAudioEngine or the record permission.
/// Compiled, never run in tests. Never prompts: `start` refuses unless the permission is already granted,
/// before the input node is touched. Audio is never written to disk or logged.
///
/// Docs (checked 2026-12-17): AVAudioEngine https://developer.apple.com/documentation/avfaudio/avaudioengine ·
/// inputNode, installTap(onBus:bufferSize:format:block:), AVAudioConverter convert(to:error:withInputFrom:),
/// AVAudioApplication.recordPermission (macOS 14.0+).
public final class RealAudioBackend: AudioBackend, @unchecked Sendable {
    private let lock = NSLock()
    private var engine: AVAudioEngine?
    private var observer: (any NSObjectProtocol)?

    public init() {}

    public func microphonePermission() -> MicPermission {
        switch AVAudioApplication.shared.recordPermission {
        case .granted: .granted
        case .undetermined: .notDetermined
        case .denied: .denied
        @unknown default: .denied
        }
    }

    public func start(
        format: AudioFormatSpec, onChunk: @escaping @Sendable (AudioChunk) -> Void,
        onInterrupt: @escaping @Sendable (AudioBackendError) -> Void
    ) throws(AudioBackendError) {
        guard microphonePermission() == .granted else { throw .permissionDenied }
        stop()
        let engine = AVAudioEngine()
        let input = engine.inputNode
        let hardware = input.outputFormat(forBus: 0)
        guard hardware.sampleRate > 0, hardware.channelCount > 0 else { throw .noInputDevice }
        guard let target = Self.avFormat(format), let converter = AVAudioConverter(from: hardware, to: target)
        else { throw .failed(code: -10) }
        let tap = ConvertingTap(
            converter: converter, target: target, onChunk: onChunk, onInterrupt: onInterrupt)
        input.installTap(onBus: 0, bufferSize: 4096, format: hardware) { buffer, _ in tap.convert(buffer) }
        let observer = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil
        ) { _ in onInterrupt(.configurationChanged) }
        engine.prepare()
        do {
            try engine.start()
        } catch {
            input.removeTap(onBus: 0)
            NotificationCenter.default.removeObserver(observer)
            throw .failed(code: (error as NSError).code)
        }
        lock.withLock {
            self.engine = engine
            self.observer = observer
        }
    }

    public func stop() {
        let (engine, observer) = lock.withLock {
            defer {
                self.engine = nil
                self.observer = nil
            }
            return (self.engine, self.observer)
        }
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        if let observer { NotificationCenter.default.removeObserver(observer) }
    }

    static func avFormat(_ spec: AudioFormatSpec) -> AVAudioFormat? {
        let common: AVAudioCommonFormat = spec.sample == .int16 ? .pcmFormatInt16 : .pcmFormatFloat32
        return AVAudioFormat(
            commonFormat: common, sampleRate: Double(spec.sampleRate),
            channels: AVAudioChannelCount(spec.channels),
            interleaved: false)
    }
}

/// Converts each tap buffer to the analyzer format. The tap block runs off the main thread; it does the
/// conversion and a non-blocking hand-off only.
///
/// Converter hand-off: one `convert(to:error:withInputFrom:)` per tap buffer; the input block returns that
/// buffer once with `.haveData`, then `nil` with `.noDataNow`. Never `.endOfStream`, which would end the
/// converter for good (it keeps state across tap buffers). `startFrame` counts converted output frames at
/// the analyzer's rate (never the hardware time: converter priming shifts audio between buffers).
private final class ConvertingTap: @unchecked Sendable {
    private let lock = NSLock()
    private let converter: AVAudioConverter
    private let target: AVAudioFormat
    private let onChunk: @Sendable (AudioChunk) -> Void
    private let onInterrupt: @Sendable (AudioBackendError) -> Void
    private var nextFrame: Int64 = 0

    init(
        converter: AVAudioConverter, target: AVAudioFormat, onChunk: @escaping @Sendable (AudioChunk) -> Void,
        onInterrupt: @escaping @Sendable (AudioBackendError) -> Void
    ) {
        self.converter = converter
        self.target = target
        self.onChunk = onChunk
        self.onInterrupt = onInterrupt
    }

    /// F094: the RMS level of channel 0 of the converted buffer, in whole dBFS. Never stored or logged.
    static func level(_ buffer: AVAudioPCMBuffer) -> Int? {
        let count = Int(buffer.frameLength)
        if let samples = buffer.floatChannelData {
            return AudioLevel.dbfs(float: UnsafeBufferPointer(start: samples[0], count: count))
        }
        if let samples = buffer.int16ChannelData {
            return AudioLevel.dbfs(int16: UnsafeBufferPointer(start: samples[0], count: count))
        }
        return nil
    }

    func convert(_ buffer: AVAudioPCMBuffer) {
        let ratio = target.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount((Double(buffer.frameLength) * ratio).rounded(.up)) + 32
        guard let output = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else {
            return onInterrupt(.failed(code: -11))
        }
        let chunk: AudioChunk? = lock.withLock {
            var consumed = false
            var error: NSError?
            let status = converter.convert(to: output, error: &error) { _, inputStatus in
                if consumed {
                    inputStatus.pointee = .noDataNow
                    return nil
                }
                consumed = true
                inputStatus.pointee = .haveData
                return buffer
            }
            if status == .error {
                onInterrupt(.failed(code: error?.code ?? -12))
                return nil
            }
            guard output.frameLength > 0 else { return nil }
            defer { nextFrame += Int64(output.frameLength) }
            return AudioChunk(
                startFrame: nextFrame, frameCount: Int(output.frameLength),
                sampleRate: Int(target.sampleRate),
                payload: RealPCMPayload(buffer: output), level: Self.level(output))
        }
        if let chunk { onChunk(chunk) }
    }
}
