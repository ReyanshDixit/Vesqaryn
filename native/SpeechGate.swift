import SwiftUI
import Speech
import AVFoundation

import CoreAudio
import AudioToolbox

struct PCMReading {
    var frames: UInt64 = 0
    var buffers: UInt64 = 0
    var rate = 0.0
    var channels: UInt32 = 0
    var stable = true
    var energy = 0.0
    var speechFrames: UInt64 = 0
    var lastActiveFrame: UInt64 = 0
    var hasVoice: Bool {
        audible && rate > 0 && Double(speechFrames)/rate >= 0.10
    }
    var trailingSilence: Double {
        rate > 0 ? Double(frames - lastActiveFrame)/rate : 0
    }
    var shouldFinalize: Bool { hasVoice && trailingSilence >= 1.2 }
    func supportsFinal(confidence: Float) -> Bool {
        hasVoice && confidence.isFinite && confidence >= 0.2 && confidence <= 1
    }
    var duration: Double { rate > 0 ? Double(frames)/rate : 0 }
    var rms: Double {
        guard frames > 0, channels > 0 else { return 0 }
        return sqrt(energy/(Double(frames)*Double(channels)))
    }
    var audible: Bool { stable && buffers > 0 && rms.isFinite && rms > 0 }
    var evidence: [String:Any] {
        ["frames":frames,"sample_rate":rate,"channels":channels,"duration_s":duration,
         "buffers":buffers,"rms":rms.isFinite ? rms : 0,"stable_format":stable]
    }
}

final class PCMLevel {
    private let lock = NSLock()
    private var reading = PCMReading()

    func snapshot() -> PCMReading {
        lock.lock()
        defer { lock.unlock() }
        return reading
    }

    func append(_ buffer: AVAudioPCMBuffer) -> Bool {
        let f = buffer.format
        guard buffer.frameLength > 0, let samples = buffer.floatChannelData,
              f.channelCount > 0, f.sampleRate > 0, f.sampleRate.isFinite else { return false }
        var sum = 0.0
        for channel in 0..<Int(f.channelCount) {
            for frame in 0..<Int(buffer.frameLength) {
                let value = Double(samples[channel][frame * buffer.stride])
                sum += value * value
            }
        }
        lock.lock()
        defer { lock.unlock() }
        if !sum.isFinite || (reading.frames > 0 && (reading.rate != f.sampleRate || reading.channels != f.channelCount)) {
            reading.stable = false
            return false
        }
        reading.frames += UInt64(buffer.frameLength)
        reading.buffers += 1
        reading.channels = f.channelCount
        reading.rate = f.sampleRate
        reading.energy += sum
        let rms = sqrt(sum / (Double(buffer.frameLength) * Double(f.channelCount)))
        if rms >= 0.004 {
            reading.speechFrames += UInt64(buffer.frameLength)
            reading.lastActiveFrame = reading.frames
        }
        return true
    }
}

func permissionState() -> [String:String] {
    func name(_ value: AVAuthorizationStatus) -> String {
        switch value {
        case .notDetermined: return "notDetermined"
        case .authorized: return "authorized"
        case .restricted: return "restricted"
        case .denied: return "denied"
        @unknown default: return "unknown"
        }
    }
    let speech: String
    switch SFSpeechRecognizer.authorizationStatus() {
    case .notDetermined: speech = "notDetermined"
    case .authorized: speech = "authorized"
    case .restricted: speech = "restricted"
    case .denied: speech = "denied"
    @unknown default: speech = "unknown"
    }
    return ["Microphone":name(AVCaptureDevice.authorizationStatus(for:.audio)),"Speech Recognition":speech]
}

func engineDevice(_ node: AVAudioInputNode) -> AudioDeviceID? {
    guard let unit = node.audioUnit else { return nil }
    var id = AudioDeviceID(0)
    var size = UInt32(MemoryLayout<AudioDeviceID>.size)
    guard AudioUnitGetProperty(unit,kAudioOutputUnitProperty_CurrentDevice,
                               kAudioUnitScope_Global,0,&id,&size) == noErr else { return nil }
    return id
}

func scalar<T>(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector, _ initial:T,
               _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> T? {
    var a = AudioObjectPropertyAddress(mSelector:selector,mScope:scope,mElement:0)
    var n = UInt32(MemoryLayout<T>.size)
    var value = initial
    let code = withUnsafeMutableBytes(of:&value) {
        AudioObjectGetPropertyData(id, &a, 0, nil, &n, $0.baseAddress!)
    }
    return code == noErr ? value : nil
}

let systemAudio = AudioObjectID(kAudioObjectSystemObject)
func defaultInput() -> AudioObjectID? {
    scalar(systemAudio,kAudioHardwarePropertyDefaultInputDevice,AudioObjectID(0))
}

func devices() -> (OSStatus,[[String:Any]]) {
    var a = AudioObjectPropertyAddress(mSelector:kAudioHardwarePropertyDevices,
                                     mScope:kAudioObjectPropertyScopeGlobal,mElement:0)
    var size: UInt32 = 0
    var rc = AudioObjectGetPropertyDataSize(systemAudio,&a,0,nil,&size)
    guard rc == noErr, size > 0 else { return (rc,[]) }
    var list = [AudioObjectID](repeating:0,count:Int(size)/MemoryLayout<AudioObjectID>.size)
    rc = list.withUnsafeMutableBytes { AudioObjectGetPropertyData(systemAudio,&a,0,nil,&size,$0.baseAddress!) }
    guard rc == noErr else { return (rc,[]) }
    list = Array(list.prefix(Int(size)/MemoryLayout<AudioObjectID>.size))
    let selected = defaultInput()
    return (rc, list.enumerated().map { index,id -> [String:Any] in
        let f = scalar(id,kAudioDevicePropertyStreamFormat,AudioStreamBasicDescription(),
                       kAudioDevicePropertyScopeInput)
        return ["index":index, "device_id":id, "default_input":id == selected,
                "built_in":scalar(id,kAudioDevicePropertyTransportType,UInt32(0)) == kAudioDeviceTransportTypeBuiltIn,
                "sample_rate":f?.mSampleRate ?? 0,"input_channels":f?.mChannelsPerFrame ?? 0]
    })
}

func unlocked() -> Bool {
    let s = CGSessionCopyCurrentDictionary() as? [String:Any]
    return s?[kCGSessionOnConsoleKey as String] as? Bool == true &&
           s?[kCGSessionLoginDoneKey as String] as? Bool == true &&
           s?["CGSSessionScreenIsLocked"] as? Bool != true
}


struct SpeechGate {
    private var interrupted: String?

    mutating func accept(_ raw: String, final: Bool, wake: Bool = true) -> (String, String)? {
        let words = raw.split(whereSeparator: { $0.isWhitespace })
        let punctuation = CharacterSet(charactersIn: ",.!?:;")
        func token(_ index: Int) -> String {
            words[index].trimmingCharacters(in: punctuation).lowercased()
        }
        let prefix = wake ? 2 : 0
        guard words.count > prefix, raw.utf8.count <= 2048 else { return nil }
        if wake && (token(0) != "hey" || token(1) != "pilot") { return nil }
        let first = token(prefix)
        guard !first.isEmpty else { return nil }
        if first == "stop" || first == "pause" {
            guard interrupted != first, interrupted != "stop" else { return nil }
            interrupted = first
            return (first, "")
        }
        guard interrupted != "pause", interrupted != "stop" else { return nil }
        if first == "correct" || first == "correction" {
            if final && words.count > prefix + 1 && raw.utf8.count <= 2048 {
                return ("correct", words.dropFirst(prefix + 1).joined(separator: " "))
            }
            guard interrupted == nil else { return nil }
            interrupted = "correct"
            return ("correct", "")
        }
        guard interrupted == nil, final, raw.utf8.count <= 2048 else { return nil }
        return ("instruct", words.dropFirst(prefix).joined(separator: " "))
    }

    static func available(microphone: Bool, speech: Bool, onDevice: Bool, unlocked: Bool) -> Bool {
        microphone && speech && onDevice && unlocked
    }
}

final class Listener: ObservableObject {
    @Published private(set) var status = "Microphone off"
    @Published private(set) var listening = false
    @Published private(set) var partial = ""
    var onCommand: (String, String) -> Void = { _, _ in }

    private(set) var selected: AudioDeviceID?
    private(set) var level = PCMLevel()
    private(set) var trace = UUID()
    private(set) var block: [String:String] = [:]
    private(set) var installed = 0
    private(set) var removed = 0
    var released: Bool {
        !audio.isRunning && !tapped && !listening && speech == nil && request == nil &&
            watchdog == nil && installed == removed
    }
    private let audio = AVAudioEngine()
    private var recognizer: SFSpeechRecognizer?
    private var wake = true
    private var heardAt = ContinuousClock.now
    private var seenBuffers: UInt64 = 0
    private var utteranceLimit = ContinuousClock.now
    private var speech: SFSpeechRecognitionTask?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var generation = UUID()
    private var tapped = false
    private var gate = SpeechGate()
    private var watchdog: Timer?
    private var deadline = ContinuousClock.now
    private var finishing: ContinuousClock.Instant?

    private var available: Bool {
        return SpeechGate.available(
            microphone: AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
            speech: SFSpeechRecognizer.authorizationStatus() == .authorized,
            onDevice: recognizer?.supportsOnDeviceRecognition == true && recognizer?.isAvailable == true,
            unlocked: unlocked() && selected == defaultInput())
    }

    private func closeUtterance() {
        generation = UUID()
        audio.stop()
        if tapped { audio.inputNode.removeTap(onBus: 0); tapped = false; removed += 1 }
        if finishing == nil { request?.endAudio() }
        speech?.cancel()
        speech = nil
        request = nil
        partial = ""
        finishing = nil
        gate = SpeechGate()
    }

    func stop(_ reason: String = "Microphone off") {
        watchdog?.invalidate()
        watchdog = nil
        closeUtterance()
        recognizer = nil
        listening = false
        status = reason
    }

    private func deny(_ name:String, _ reason:String) {
        block = ["trace_id":trace.uuidString, "state":"blocked", "permission":name, "reason":reason]
        stop(name + " · " + reason)
    }

    func enable(locale:String = "en-US", wake:Bool = true) {
        guard !listening else { return }
        stop()
        self.wake = wake
        trace = UUID()
        block = [:]
        installed = 0
        removed = 0
        level = PCMLevel()
        guard unlocked() else { return deny("Aqua","inactive_or_locked") }
        let requested = locale.replacingOccurrences(of:"_", with:"-").lowercased()
        guard let chosen = SFSpeechRecognizer.supportedLocales().first(where: {
            $0.identifier.replacingOccurrences(of:"_", with:"-").lowercased() == requested
        }),
              let active = SFSpeechRecognizer(locale:chosen) else {
            return deny("Speech Recognition","unsupported_locale")
        }
        recognizer = active
        listening = true
        status = "Checking microphone and speech permissions"
        authorize(generation)
    }

    private func authorize(_ id:UUID) {
        guard id == generation else { return }
        guard unlocked() else { return deny("Aqua","inactive_or_locked") }
        let states = permissionState()
        if states["Microphone"] == "notDetermined" {
            AVCaptureDevice.requestAccess(for:.audio) { _ in
                DispatchQueue.main.async { self.authorize(id) }
            }
            return
        }
        guard states["Microphone"] == "authorized" else { return deny("Microphone",states["Microphone"]!) }
        if states["Speech Recognition"] == "notDetermined" {
            SFSpeechRecognizer.requestAuthorization { _ in
                DispatchQueue.main.async { self.authorize(id) }
            }
            return
        }
        guard states["Speech Recognition"] == "authorized" else {
            return deny("Speech Recognition",states["Speech Recognition"]!)
        }
        let (code,inputs) = devices()
        guard let device = defaultInput(), device != 0, code == noErr,
              inputs.contains(where: { $0["device_id"] as? AudioDeviceID == device &&
                  ($0["input_channels"] as? UInt32 ?? 0) > 0 }) else {
            return deny("CoreAudio","default_input_unavailable")
        }
        selected = device
        deadline = .now + .seconds(wake ? 300 : 35)
        let timer = Timer(timeInterval: 0.25, repeats: true) {
            [weak self] _ in self?.check()
        }
        watchdog = timer
        RunLoop.main.add(timer,forMode:.common)
        begin()
    }

    func finish() {
        guard listening, finishing == nil else { return }
        guard let request, tapped, available, level.snapshot().hasVoice else {
            return stop("No clear speech. Microphone off.")
        }
        finishing = .now
        audio.stop()
        audio.inputNode.removeTap(onBus:0)
        tapped = false
        removed += 1
        request.endAudio()
        status = "Finishing utterance locally"
    }

    private func check() {
        guard ContinuousClock.now < deadline else { return stop("Listening limit reached. Microphone off.") }
        for (name,state) in permissionState() where state != "authorized" { return deny(name,state) }
        guard unlocked() else { return deny("Aqua","inactive_or_locked") }
        guard selected == defaultInput(), engineDevice(audio.inputNode) == selected else {
            return deny("CoreAudio","input_changed")
        }
        guard available else { return deny("Speech Recognition","local_recognizer_unavailable") }
        if let finishing {
            if finishing.duration(to: .now) > .seconds(4) { stop("Recognition timed out") }
        } else if !audio.isRunning {
            stop("Input interrupted")
        } else {
            let sample = level.snapshot()
            guard sample.stable else { return deny("Microphone","invalid_pcm") }
            if sample.buffers != seenBuffers {
                seenBuffers = sample.buffers
                heardAt = .now
            }
            guard heardAt.duration(to:.now) < .seconds(2) else { return deny("Microphone","stream_stalled") }
            if sample.shouldFinalize || ContinuousClock.now >= utteranceLimit {
                finish()
            } else if !wake && sample.duration >= 6 && !sample.hasVoice {
                stop("No clear speech. Microphone off.")
            }
        }
    }

    private func begin() {
        guard available, let recognizer, ContinuousClock.now < deadline else {
            return deny("Speech Recognition","on_device_locale_unavailable")
        }
        let node = audio.inputNode
        let format = node.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0, format.commonFormat == .pcmFormatFloat32,
              let selected, engineDevice(node) == selected else { return deny("CoreAudio","default_input_mismatch") }
        let meter = PCMLevel()
        level = meter
        seenBuffers = 0
        heardAt = .now
        utteranceLimit = .now + .seconds(wake ? 60 : 30)
        let r = SFSpeechAudioBufferRecognitionRequest()
        r.requiresOnDeviceRecognition = true
        r.shouldReportPartialResults = true
        r.contextualStrings = wake ? ["Hey Pilot", "Hey Pilot correct", "Hey Pilot pause", "Hey Pilot stop"] : []
        request = r
        let id = generation
        speech = recognizer.recognitionTask(with: r) { result, error in
            DispatchQueue.main.async {
                guard id == self.generation else { return }
                guard error == nil, self.available, ContinuousClock.now < self.deadline else {
                    return self.stop("Local recognition interrupted. Microphone off.")
                }
                guard let result else { return }
                let words = result.bestTranscription.segments
                var end: TimeInterval?
                var command: [String] = []
                guard !words.isEmpty, words.count <= 256 else {
                    if result.isFinal { self.stop("Empty or long transcript. Microphone off.") }
                    return
                }
                if let finishing = self.finishing, finishing.duration(to:.now) >= .seconds(4) {
                    return self.stop("Late transcript discarded")
                }
                for word in words {
                    if let end, word.timestamp - end > 1.2 {
                        return self.stop("Speech gap. Review and try again.")
                    }
                    end = word.timestamp + word.duration
                    command.append(word.substring)
                }
                let sample = meter.snapshot()
                let transcript = command.joined(separator:" ")
                let confidence = words.reduce(Float.zero) { $0 + $1.confidence } / Float(words.count)
                if result.isFinal && !sample.supportsFinal(confidence:confidence) {
                    return self.stop("Unclear audio. Type the instruction or try again.")
                }
                guard sample.hasVoice else { return }
                let addressed = !self.wake || transcript.lowercased().hasPrefix("hey pilot ")
                self.partial = addressed ? String(transcript.prefix(160)) : ""
                if let (op, text) = self.gate.accept(transcript, final:result.isFinal, wake:self.wake) {
                    guard meter.snapshot().audible, engineDevice(node) == selected else {
                        return self.deny("Microphone","missing_nonzero_pcm_or_device_changed")
                    }
                    self.onCommand(op, text)
                    if op == "stop" { return self.stop() }
                }
                guard id == self.generation, result.isFinal else { return }
                if !self.wake { return self.stop() }
                self.closeUtterance()
                self.begin()
            }
        }
        node.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            if meter.append(buffer) { r.append(buffer) }
        }
        installed += 1
        tapped = true
        do { try audio.start(); status = wake ? "Listening on device · Hey Pilot" : "Listening on device · release to finish" }
        catch { deny("Microphone","engine_start_failed") }
    }
}
