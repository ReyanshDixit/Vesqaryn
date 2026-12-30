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
        samples[0] = .nan
        precondition(!meter.append(block) && !meter.snapshot().audible,"Invalid PCM must fail closed")
        print("PCM meter checks passed (synthetic samples only, no transcription)")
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
