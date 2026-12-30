import Foundation
import CoreAudio
import Speech
import AVFoundation

typealias Fields = [String: Any]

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
        var reading = PCMReading()
        var facts: Fields = [
            "permissions":permissionState(),"transcript":NSNull(), "release_confirmed":NSNull(),
            "trace_id":"A-" + UUID().uuidString,"revision":env["TREE_REVISION"] ?? "",
            "source_sha256":env["SOURCE_FINGERPRINT"] ?? "",
            "command":physical ? "VESQ_PHYSICAL_MIC=isolated VESQ_VERIFY=A sh check.sh" : "VESQ_VERIFY=A sh check.sh",
            "utc":ISO8601DateFormatter().string(from:Date()),"devices":rows,"preconditions":pre,
            "evidence":"docs/native/A.json",
            "draft":NSNull(),"audio_retained":false,"listener_enabled":false,
            "assertions":["real built-in input","matched final speech draft","no start without review","microphone released"]]
        func finish(_ verdict:String, _ message:String, _ stopped:Bool) throws -> Never {
            let valid = reading.audible
            facts["recording"] = reading.evidence
            facts["stages"] = [
                "enumeration":status == noErr ? "completed" : "failed",
                "input":valid ? "buffers observed" : "unverified",
                "recognition":facts["draft"] is String ? "matched" : "unverified",
                "review":facts["draft_awaits_review"] as? Bool == true ? "pending" : "unverified"
            ]
            facts["postconditions"] = ["listener_off":stopped]
            facts["verdict"] = verdict == "live-verified" ? verdict : "blocked"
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
        if !blockers.isEmpty {
            for (name,state) in permissionState() where state != "authorized" {
                blockers.append(name + "=" + state)
            }
        }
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
        var played = false
        mic.onCommand = { op,text in
            callbacks += 1
            reading = mic.level.snapshot()
            guard played, reading.audible, mic.selected == id else {
                failure = "Draft requires current nonzero PCM after stimulus"
                return
            }
            session.command(op,text)
            matched = op == "instruct" &&
              session.draft.lowercased().trimmingCharacters(in:.punctuationCharacters) == "type hello"
        }
        facts["listener_enabled"] = true
        fputs("Physical microphone test active. Local speech only, 12-second deadline.\n",stderr)
        mic.enable()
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
        if callbacks == 0 { reading = mic.level.snapshot() }
        facts["listener_trace"] = mic.trace.uuidString
        facts["block"] = mic.block
        facts["permissions_after"] = permissionState()
        facts["taps_installed"] = mic.installed
        facts["taps_removed"] = mic.removed
        let stopped = mic.released
        facts["release_confirmed"] = stopped && mic.installed > 0
        let gated = !session.busy && session.online && session.phase == "ready" &&
            session.notice == "New draft · review before starting"
        facts["callbacks"] = callbacks
        facts["draft_awaits_review"] = gated
        if matched {
            facts["draft"] = session.draft
            facts["transcript"] = session.draft
        }
        if !stopped { try finish("fail","Mic release invariant violated",false) }
        if !failure.isEmpty { try finish("fail",failure,stopped) }
        guard played && say.terminationStatus == 0 && reading.audible, reading.duration > 1, reading.duration < 14, mic.installed > 0 else {
            try finish("fail","Real microphone stream and local stimulus required",stopped)
        }
        guard callbacks == 1 && matched && gated else {
            try finish("fail","Expected exactly one speech-derived draft awaiting human review",stopped)
        }
        try finish("live-verified","One matched draft with no automatic start",stopped)
    }
}
