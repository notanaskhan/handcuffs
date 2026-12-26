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
/// ADR 0083 echo cancellation: each start first tries Apple's voice processing on the input node (it "takes
/// out any of the audio that is played from the device" from the input: Housefly's spoken answer, a video), with
/// other-audio ducking at its minimum and advanced ducking off, so media keeps its volume. If enabling it or
/// starting the engine with it throws, or it gives `EchoWatch.silenceSeconds` of exact zeros, the raw
/// microphone takes over on a fresh engine (the frame count runs on, so the utterance continues) and that
/// device keeps the raw mic until the devices change (`EchoPlan`). `echoMode` says which is running;
/// `observeEcho` hears a mid-capture fallback.
///
/// Docs (checked 2026-12-17): AVAudioEngine https://developer.apple.com/documentation/avfaudio/avaudioengine ·
/// inputNode, installTap(onBus:bufferSize:format:block:), AVAudioConverter convert(to:error:withInputFrom:),
/// AVAudioApplication.recordPermission (macOS 14.0+). Checked 2026-12-24 (ADR 0083):
/// https://developer.apple.com/documentation/avfaudio/avaudioionode/setvoiceprocessingenabled(_:) (engine
/// stopped; enabling it on the input enables it on the output node too) ·
/// https://developer.apple.com/documentation/avfaudio/avaudioinputnode/voiceprocessingotheraudioduckingconfiguration
/// (macOS 14.0+; level `.min`).
public final class RealAudioBackend: AudioBackend, @unchecked Sendable {
    private let lock = NSLock()
    private var engine: AVAudioEngine?
    private var observer: (any NSObjectProtocol)?
    private var mode: EchoMode?
    private var plan = EchoPlan()
    private var device: UInt32?
    private var generation = 0
    private var startedAt = Date.distantPast
    private var echoObserver: (@Sendable (EchoMode) -> Void)?
    private var current: ConvertingTap?
    private var interrupt: (@Sendable (AudioBackendError) -> Void)?
    private let fallbacks = DispatchQueue(label: "handcuffs.audio.echo-fallback")
    /// A configuration change this soon after a voice-processing start is part of its start-up (ADR 0083).
    static let startupGrace: TimeInterval = 1.0

    public init() {}

    public func microphonePermission() -> MicPermission {
        switch AVAudioApplication.shared.recordPermission {
        case .granted: .granted
        case .undetermined: .notDetermined
        case .denied: .denied
        @unknown default: .denied
        }
    }

    public var echoMode: EchoMode? { lock.withLock { mode } }

    public func observeEcho(_ onChange: @escaping @Sendable (EchoMode) -> Void) {
        lock.withLock { echoObserver = onChange }
    }

    public func start(
        format: AudioFormatSpec, onChunk: @escaping @Sendable (AudioChunk) -> Void,
        onInterrupt: @escaping @Sendable (AudioBackendError) -> Void
    ) throws(AudioBackendError) {
        guard microphonePermission() == .granted else { throw .permissionDenied }
        stop()
        guard let target = Self.avFormat(format) else { throw .failed(code: -10) }
        let tap = ConvertingTap(target: target, onChunk: onChunk, onInterrupt: onInterrupt)
        let engine = AVAudioEngine()
        let device = engine.inputNode.auAudioUnit.deviceID
        let tries = lock.withLock {
            generation += 1
            self.device = device
            current = tap
            interrupt = onInterrupt
            return plan.tries(device)
        }
        if tries {
            do throws(AudioBackendError) {
                try run(engine, tap: tap, voice: true)
                return
            } catch {
                lock.withLock { plan.failed(on: device) }  // listening without it beats not listening
            }
        }
        try run(AVAudioEngine(), tap: tap, voice: false)
    }

    /// Starts `engine` with or without voice processing; on success it is the running engine.
    private func run(_ engine: AVAudioEngine, tap: ConvertingTap, voice: Bool) throws(AudioBackendError) {
        let input = engine.inputNode
        if voice {
            do {
                try input.setVoiceProcessingEnabled(true)  // before the format is read, engine stopped
            } catch {
                throw .failed(code: (error as NSError).code)
            }
            input.voiceProcessingOtherAudioDuckingConfiguration = .init(
                enableAdvancedDucking: false, duckingLevel: .min)
        }
        let hardware = input.outputFormat(forBus: 0)
        guard hardware.sampleRate > 0, hardware.channelCount > 0 else { throw .noInputDevice }
        // With voice processing the processed signal is channel 0; a mixdown would blend in raw channels.
        let firstOnly =
            voice && hardware.channelCount > 1 && hardware.commonFormat == .pcmFormatFloat32
            && !hardware.isInterleaved
        let source =
            firstOnly
            ? AVAudioFormat(standardFormatWithSampleRate: hardware.sampleRate, channels: 1) : hardware
        guard let source, let converter = AVAudioConverter(from: source, to: tap.target) else {
            throw .failed(code: -10)
        }
        let gen = lock.withLock { generation }
        tap.use(
            converter, firstChannelOnly: firstOnly,
            watch: voice ? EchoWatch(sampleRate: hardware.sampleRate) : nil,
            onSilent: { [weak self] in self?.fallBack(gen) })
        input.installTap(onBus: 0, bufferSize: 4096, format: hardware) { buffer, _ in tap.convert(buffer) }
        let observer = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil
        ) { [weak self] _ in self?.configurationChanged(gen) }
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
            mode = voice ? .cancelled : .raw
            startedAt = Date()
        }
    }

    /// The watch heard only zeros: the raw microphone on a fresh engine, same tap (frames run on).
    private func fallBack(_ gen: Int) {
        fallbacks.async { [weak self] in
            guard let self else { return }
            let (tap, onInterrupt, observer):
                (ConvertingTap?, (@Sendable (AudioBackendError) -> Void)?, (@Sendable (EchoMode) -> Void)?) =
                    lock.withLock {
                        guard generation == gen, mode == .cancelled else { return (nil, nil, nil) }
                        plan.failed(on: device)
                        return (current, interrupt, echoObserver)
                    }
            guard let tap else { return }
            halt()
            do throws(AudioBackendError) {
                try run(AVAudioEngine(), tap: tap, voice: false)
                if lock.withLock({ generation != gen }) { return halt() }  // stopped meanwhile
                observer?(.raw)
            } catch {
                onInterrupt?(error)
            }
        }
    }

    private func configurationChanged(_ gen: Int) {
        let report: (@Sendable (AudioBackendError) -> Void)? = lock.withLock {
            guard generation == gen else { return nil }
            if mode == .cancelled, Date().timeIntervalSince(startedAt) < Self.startupGrace { return nil }
            plan.deviceChanged()  // a new device gets voice processing tried again
            return interrupt
        }
        report?(.configurationChanged)
    }

    /// Stops the running engine; keeps the tap, the plan and the generation.
    private func halt() {
        let (engine, observer) = lock.withLock {
            defer {
                self.engine = nil
                self.observer = nil
                mode = nil
            }
            return (self.engine, self.observer)
        }
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        if let observer { NotificationCenter.default.removeObserver(observer) }
    }

    public func stop() {
        lock.withLock {
            generation += 1  // a fallback or change in flight is for an old capture
            current = nil
            interrupt = nil
        }
        halt()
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
    private var converter: AVAudioConverter?
    let target: AVAudioFormat
    private let onChunk: @Sendable (AudioChunk) -> Void
    private let onInterrupt: @Sendable (AudioBackendError) -> Void
    private var nextFrame: Int64 = 0
    private var firstChannelOnly = false
    private var watch: EchoWatch?
    private var onSilent: (@Sendable () -> Void)?

    init(
        target: AVAudioFormat, onChunk: @escaping @Sendable (AudioChunk) -> Void,
        onInterrupt: @escaping @Sendable (AudioBackendError) -> Void
    ) {
        self.target = target
        self.onChunk = onChunk
        self.onInterrupt = onInterrupt
    }

    /// A (re)started engine: its converter, whether only channel 0 is used, and the silence watch (voice
    /// processing only). The frame count runs on across engines.
    func use(
        _ converter: AVAudioConverter, firstChannelOnly: Bool, watch: EchoWatch?,
        onSilent: @escaping @Sendable () -> Void
    ) {
        lock.withLock {
            self.converter = converter
            self.firstChannelOnly = firstChannelOnly
            self.watch = watch
            self.onSilent = onSilent
        }
    }

    /// ADR 0083: every sample of channel 0 is exactly zero (voice processing that delivers nothing).
    static func allZero(_ buffer: AVAudioPCMBuffer) -> Bool {
        let count = Int(buffer.frameLength)
        if let samples = buffer.floatChannelData {
            return UnsafeBufferPointer(start: samples[0], count: count).allSatisfy { $0 == 0 }
        }
        if let samples = buffer.int16ChannelData {
            return UnsafeBufferPointer(start: samples[0], count: count).allSatisfy { $0 == 0 }
        }
        return false
    }

    /// Channel 0 of a float buffer as its own mono buffer.
    static func firstChannel(_ buffer: AVAudioPCMBuffer, as format: AVAudioFormat) -> AVAudioPCMBuffer? {
        guard let samples = buffer.floatChannelData,
            let mono = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: buffer.frameLength),
            let out = mono.floatChannelData
        else { return nil }
        mono.frameLength = buffer.frameLength
        out[0].update(from: samples[0], count: Int(buffer.frameLength))
        return mono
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

    func convert(_ tapBuffer: AVAudioPCMBuffer) {
        let silent: (@Sendable () -> Void)? = lock.withLock {
            guard watch != nil else { return nil }
            return watch?.add(frames: Int(tapBuffer.frameLength), allZero: Self.allZero(tapBuffer)) == true
                ? onSilent : nil
        }
        if let silent { return silent() }  // the raw mic takes over; this buffer held nothing
        let (converter, firstOnly) = lock.withLock { (self.converter, firstChannelOnly) }
        guard let converter else { return }
        let picked = firstOnly ? Self.firstChannel(tapBuffer, as: converter.inputFormat) : tapBuffer
        guard let buffer = picked else { return onInterrupt(.failed(code: -13)) }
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

/// ADR 0088: the mic buffer as 16 kHz mono PCM16 for cloud speech (channel 0; float or int16 input). Compiled,
/// never run in tests (no real audio there); the conversion itself is `CloudAudioTap.resample`, tested.
extension RealPCMPayload: PCM16Convertible {
    public func pcm16Mono(sampleRate target: Int) -> [Int16] {
        let frames = Int(buffer.frameLength)
        let rate = Int(buffer.format.sampleRate)
        guard frames > 0, rate > 0 else { return [] }
        if let floats = buffer.floatChannelData {
            return CloudAudioTap.resample(
                Array(UnsafeBufferPointer(start: floats[0], count: frames)), from: rate, to: target)
        }
        if let ints = buffer.int16ChannelData {
            let samples = Array(UnsafeBufferPointer(start: ints[0], count: frames))
            if rate == target { return samples }
            return CloudAudioTap.resample(
                samples.map { Float($0) / Float(Int16.max) }, from: rate, to: target)
        }
        return []
    }
}
