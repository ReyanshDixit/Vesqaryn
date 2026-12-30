import Foundation
import CoreAudio
import Speech
import AVFoundation

typealias Fields = [String: Any]

// Instrumentation receives actual buffers immediately before the production
// SFSpeechAudioBufferRecognitionRequest append. No samples leave this call.
final class Capture {
    static let shared = Capture()
    private let lock = NSLock()
    private var frames: UInt64 = 0
    private var hz = 0.0
    private var channels: UInt32 = 0
    private var stable = true
    func observe(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        defer { lock.unlock() }
        let f = buffer.format
        if frames > 0 && (hz != f.sampleRate || channels != f.channelCount) { stable = false }
        hz = f.sampleRate
        channels = f.channelCount
        frames += UInt64(buffer.frameLength)
    }
    func snapshot() -> (Fields, Bool) {
        lock.lock()
        defer { lock.unlock() }
        let seconds = hz > 0 ? Double(frames) / hz : 0
        return (["frames":frames, "sample_rate":hz, "channels":channels, "duration_s":seconds],
                stable && channels > 0 && seconds > 1 && seconds < 14)
    }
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

func devices() -> (OSStatus,[Fields]) {
    var a = AudioObjectPropertyAddress(mSelector:kAudioHardwarePropertyDevices,
                                     mScope:kAudioObjectPropertyScopeGlobal,mElement:0)
    var size: UInt32 = 0
    var rc = AudioObjectGetPropertyDataSize(systemAudio,&a,0,nil,&size)
    guard rc == noErr, size > 0 else { return (rc,[]) }
    var list = [AudioObjectID](repeating:0,count:Int(size)/MemoryLayout<AudioObjectID>.size)
    rc = list.withUnsafeMutableBytes { AudioObjectGetPropertyData(systemAudio,&a,0,nil,&size,$0.baseAddress!) }
    guard rc == noErr else { return (rc,[]) }
    return (rc, list.enumerated().map { index,id -> Fields in
        let f = scalar(id,kAudioDevicePropertyStreamFormat,AudioStreamBasicDescription(),
                       kAudioDevicePropertyScopeInput)
        return ["index":index, "default_input":id == defaultInput(),
                "built_in":scalar(id,kAudioDevicePropertyTransportType,UInt32(0)) == kAudioDeviceTransportTypeBuiltIn,
                "sample_rate":f?.mSampleRate ?? 0,"input_channels":f?.mChannelsPerFrame ?? 0]
    })
}

func unlocked() -> Bool {
    let s = CGSessionCopyCurrentDictionary() as? Fields
    return s?[kCGSessionOnConsoleKey as String] as? Bool == true &&
           s?[kCGSessionLoginDoneKey as String] as? Bool == true &&
           s?["CGSSessionScreenIsLocked"] as? Bool != true
}

@main struct VerifyAudio {
    static func main() throws {
        let env = ProcessInfo.processInfo.environment
        let physical = env["VESQ_PHYSICAL_MIC"] == "isolated"
        let (status, rows) = devices()
        let id = defaultInput()
        let builtIn = rows.contains { $0["default_input"] as? Bool == true &&
            $0["built_in"] as? Bool == true && ($0["input_channels"] as? UInt32 ?? 0) > 0 }
        let ready = unlocked()
        let pre: Fields = ["unlocked":ready,"default_builtin_mic":builtIn,
                          "isolated_operator_opt_in":physical,"enumeration_status":status,
                          "mic_authorized":AVCaptureDevice.authorizationStatus(for:.audio) == .authorized,
                          "speech_authorized":SFSpeechRecognizer.authorizationStatus() == .authorized]
        var facts: Fields = [
            "trace_id":"A-" + UUID().uuidString,"revision":env["TREE_REVISION"] ?? "",
            "source_sha256":env["SOURCE_FINGERPRINT"] ?? "",
            "command":physical ? "VESQ_PHYSICAL_MIC=isolated VESQ_VERIFY=A sh check.sh" : "VESQ_VERIFY=A sh check.sh",
            "utc":ISO8601DateFormatter().string(from:Date()),"devices":rows,"preconditions":pre,
            "evidence":"docs/verification/A/trace.json",
            "draft":NSNull(),"audio_retained":false,"listener_enabled":false,
            "assertions":["real built-in input","matched final speech draft","no start without review","microphone released"]]
        func finish(_ verdict:String, _ message:String, _ stopped:Bool) throws -> Never {
            let (recording, valid) = Capture.shared.snapshot()
            facts["recording"] = recording
            facts["stages"] = [
                "enumeration":status == noErr ? "completed" : "failed",
                "input":valid ? "buffers observed" : "unverified",
                "recognition":facts["draft"] is String ? "matched" : "unverified",
                "review":facts["draft_awaits_review"] as? Bool == true ? "pending" : "unverified"
            ]
            facts["postconditions"] = ["listener_off":stopped]
            facts["verdict"] = verdict
            facts["reason"] = message
            facts["remaining_risk"] = "Requires unlocked Aqua, physical input, local en-US speech and operator consent. UI approval interaction is outside this probe."
            let data = try JSONSerialization.data(withJSONObject:facts,options:[.prettyPrinted,.sortedKeys])
            FileHandle.standardOutput.write(data)
            exit(verdict == "live-verified" ? 0 : 1)
        }
        var blockers: [String] = []
        if !ready { blockers.append("inactive_or_locked") }
        if status != noErr || !builtIn { blockers.append("no observable default built-in input") }
        if !physical { blockers.append("isolated recording consent absent") }
        guard blockers.isEmpty else {
            try finish("blocked", "Physical microphone precondition violated: " + blockers.joined(separator:", "),true)
        }
        let session = Session()
        session.receive(Update(state:"ready",detail:"",token:"",provider:"offline",account:nil))
        let mic = Listener()
        var callbacks = 0
        var matched = false
        var failure = ""
        let say = Process()
        say.executableURL = URL(fileURLWithPath:"/usr/bin/say")
        say.arguments = ["-v","Samantha","-r","135","Hey Pilot type hello"]
        say.standardError = FileHandle.nullDevice
        say.standardOutput = FileHandle.nullDevice
        mic.onCommand = { op,text in
            callbacks += 1
            session.command(op,text)
            matched = op == "instruct" &&
              session.draft.lowercased().trimmingCharacters(in:.punctuationCharacters) == "type hello"
        }
        facts["listener_enabled"] = true
        fputs("Physical microphone test active. Local speech only, 12-second deadline.\n",stderr)
        mic.enable()
        var played = false
        let end = ProcessInfo.processInfo.systemUptime + 12
        while mic.listening && callbacks == 0 && ProcessInfo.processInfo.systemUptime < end {
            RunLoop.current.run(until: Date(timeIntervalSinceNow:0.05))
            if !unlocked() || defaultInput() != id { failure = "Physical input or console changed"; break }
            if !played && mic.status.hasPrefix("Listening on device") {
                do { try say.run(); played = true }
                catch { failure = "Known local phrase could not play"; break }
            }
        }
        facts["listener_status"] = mic.status
        mic.stop()
        if say.isRunning { say.terminate() }
        if played { say.waitUntilExit() }
        let stopped = !mic.listening
        let gated = !session.busy && session.online && session.phase == "ready" &&
            session.notice == "New draft · review before starting"
        facts["callbacks"] = callbacks
        facts["draft_awaits_review"] = gated
        if matched { facts["draft"] = "type hello" }
        if !stopped { try finish("fail","Mic release invariant violated",false) }
        if !failure.isEmpty { try finish("fail",failure,stopped) }
        guard played && say.terminationStatus == 0 && Capture.shared.snapshot().1 else {
            try finish("fail","Real microphone stream and local stimulus required",stopped)
        }
        guard callbacks == 1 && matched && gated else {
            try finish("fail","Expected exactly one speech-derived draft awaiting human review",stopped)
        }
        try finish("live-verified","One matched draft with no automatic start",stopped)
    }
}
