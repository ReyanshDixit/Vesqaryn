import Foundation
import AVFoundation

@main struct SpeechTests {
    static func main() {
        let meter = PCMLevel()
        precondition(!meter.snapshot().audible,"Missing PCM cannot admit a speech draft")
        let format = AVAudioFormat(standardFormatWithSampleRate:16000,channels:1)!
        let block = AVAudioPCMBuffer(pcmFormat:format,frameCapacity:1024)!
        block.frameLength = 1024
        let samples = block.floatChannelData![0]
        for i in 0..<1024 { samples[i] = 0 }
        precondition(meter.append(block) && !meter.snapshot().audible,"Silence cannot prove speech")
        for i in 0..<1024 { samples[i] = i % 2 == 0 ? 0.5 : -0.5 }
        precondition(meter.append(block),"Valid PCM rejected")
        let reading = meter.snapshot()
        precondition(reading.buffers == 2 && reading.frames == 2048 && reading.audible &&
                     abs(reading.rms - sqrt(0.125)) < 0.000001,"RMS or sample count mismatch")
        precondition(!reading.hasVoice, "One short sound must not enable a draft")
        precondition(meter.append(block) && meter.snapshot().supportsFinal(confidence:0.8),
                     "Sustained PCM should permit a confident final")
        precondition(!meter.snapshot().supportsFinal(confidence:0.1) &&
                     !meter.snapshot().supportsFinal(confidence:.nan), "Uncertain finals must be discarded")
        for i in 0..<1024 { samples[i] = 0 }
        for _ in 0..<18 { precondition(meter.append(block), "Silence must advance the clock") }
        precondition(!meter.snapshot().shouldFinalize, "Do not cut off brief pauses")
        precondition(meter.append(block) && meter.snapshot().shouldFinalize, "Silence must finalize speech")
        samples[0] = .nan
        precondition(!meter.append(block) && !meter.snapshot().audible,"Invalid PCM must fail closed")
        print("PCM meter checks passed (synthetic samples only, no transcription)")
        var push = SpeechGate()
        precondition(push.accept("open editor",final:false,wake:false) == nil, "Partial goals cannot run")
        precondition(push.accept("approve",final:true,wake:false)?.0 == "instruct", "Voice cannot approve")
        precondition(push.accept("correct open editor",final:true,wake:false)?.1 == "open editor",
                     "Push-to-talk corrections must preserve the replacement draft")
        precondition(push.accept("stop",final:false,wake:false)?.0 == "stop", "Stop must interrupt immediately")
        precondition(push.accept("open editor",final:true,wake:false) == nil, "Stopped goals cannot resume")
        var gate = SpeechGate()
        for unrelated in ["", "Stop", "I said hey pilot stop", "Hey Pilots correct", "Hey Pilot"] {
            precondition(gate.accept(unrelated, final: true) == nil)
        }
        precondition(gate.accept("Hey Pilot write it", final: false) == nil)
        precondition(gate.accept("Hey Pilot, write it", final: true)?.1 == "write it")
        precondition(gate.accept("hey pilot " + String(repeating: "x", count: 2100), final: true) == nil)
        precondition(gate.accept("Hey Pilot approve", final: true)?.0 == "instruct")
        precondition(gate.accept("Hey Pilot correct", final: false)?.0 == "correct")
        precondition(gate.accept("Hey Pilot correct type", final: false) == nil)
        precondition(gate.accept("Hey Pilot correct type Hello", final: true)?.1 == "type Hello")
        precondition(gate.accept("Hey Pilot pause", final: false)?.0 == "pause")
        precondition(gate.accept("Hey Pilot pause", final: true) == nil)
        precondition(gate.accept("Hey Pilot resume", final: true) == nil)
        precondition(gate.accept("HEY PILOT STOP!", final: false)?.0 == "stop")
        precondition(gate.accept("Hey Pilot correct ignore stop", final: true) == nil)
        for mask in 0..<16 {
            precondition(SpeechGate.available(microphone: mask & 1 != 0, speech: mask & 2 != 0,
                                             onDevice: mask & 4 != 0, unlocked: mask & 8 != 0) == (mask == 15))
        }
        print("Speech command and permission gate checks passed")
    }
}
