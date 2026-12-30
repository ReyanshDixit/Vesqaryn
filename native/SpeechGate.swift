import SwiftUI
import Speech
import AVFoundation

/// One utterance per recognition request. No partial transcript enters the UI.
struct SpeechGate {
    private var interrupted: String?

    mutating func accept(_ raw: String, final: Bool) -> (String, String)? {
        let words = raw.split(whereSeparator: { $0.isWhitespace })
        let punctuation = CharacterSet(charactersIn: ",.!?:;")
        func token(_ index: Int) -> String {
            words[index].trimmingCharacters(in: punctuation).lowercased()
        }
        guard words.count >= 3, token(0) == "hey", token(1) == "pilot" else { return nil }
        let first = token(2)
        if first == "stop" || first == "pause" {
            guard interrupted != first, interrupted != "stop" else { return nil }
            interrupted = first
            return (first, "")
        }
        guard interrupted != "pause", interrupted != "stop" else { return nil }
        if first == "correct" || first == "correction" {
            if final && words.count > 3 && raw.utf8.count <= 2048 {
                return ("correct", words.dropFirst(3).joined(separator: " "))
            }
            guard interrupted == nil else { return nil }
            interrupted = "correct"
            return ("correct", "")
        }
        guard interrupted == nil, final, raw.utf8.count <= 2048 else { return nil }
        return ("instruct", words.dropFirst(2).joined(separator: " "))
    }

    static func available(microphone: Bool, speech: Bool, onDevice: Bool, unlocked: Bool) -> Bool {
        microphone && speech && onDevice && unlocked
    }
}

final class Listener: ObservableObject {
    @Published private(set) var status = "Microphone off"
    @Published private(set) var listening = false
    var onCommand: (String, String) -> Void = { _, _ in }

    private let audio = AVAudioEngine()
    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    private var speech: SFSpeechRecognitionTask?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var generation = UUID()
    private var tapped = false
    private var gate = SpeechGate()
    private var watchdog: Timer?
    private var deadline = ContinuousClock.now
    private var lastWord: ContinuousClock.Instant?
    private var finishing: ContinuousClock.Instant?

    private var available: Bool {
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        return SpeechGate.available(
            microphone: AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
            speech: SFSpeechRecognizer.authorizationStatus() == .authorized,
            onDevice: recognizer?.supportsOnDeviceRecognition == true && recognizer?.isAvailable == true,
            unlocked: session?[kCGSessionOnConsoleKey as String] as? Bool == true &&
                session?["CGSSessionScreenIsLocked"] as? Bool != true)
    }

    private func closeUtterance() {
        generation = UUID()
        audio.stop()
        if tapped { audio.inputNode.removeTap(onBus: 0); tapped = false }
        if finishing == nil { request?.endAudio() }
        speech?.cancel()
        speech = nil
        request = nil
        lastWord = nil
        finishing = nil
        gate = SpeechGate()
    }

    func stop(_ reason: String = "Microphone off") {
        watchdog?.invalidate()
        watchdog = nil
        closeUtterance()
        listening = false
        status = reason
    }

    func enable() {
        stop()
        listening = true
        status = "Checking microphone and speech permissions"
        let id = generation
        AVCaptureDevice.requestAccess(for: .audio) { granted in
            DispatchQueue.main.async {
                guard id == self.generation else { return }
                guard granted else { return self.stop("Microphone denied. Check Privacy & Security.") }
                SFSpeechRecognizer.requestAuthorization { auth in
                    DispatchQueue.main.async {
                        guard id == self.generation else { return }
                        guard auth == .authorized else {
                            return self.stop("Speech Recognition denied. Check Privacy & Security.")
                        }
                        self.deadline = .now + .seconds(300)
                        self.watchdog = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) {
                            [weak self] _ in self?.check()
                        }
                        self.begin()
                    }
                }
            }
        }
    }

    private func check() {
        guard ContinuousClock.now < deadline else { return stop("Five minutes elapsed. Microphone off.") }
        guard available else { return stop("Local speech or unlocked session unavailable") }
        if let finishing {
            if finishing.duration(to: .now) > .seconds(4) { stop("Recognition timed out") }
        } else if !audio.isRunning {
            stop("Input interrupted")
        } else if let lastWord, lastWord.duration(to: .now) >= .milliseconds(1200) {
            // Request a final result rather than using an incomplete hypothesis as a draft.
            finishing = .now
            audio.stop()
            if tapped { audio.inputNode.removeTap(onBus: 0); tapped = false }
            request?.endAudio()
            status = "Finishing utterance locally"
        }
    }

    private func begin() {
        guard available, let recognizer, ContinuousClock.now < deadline else {
            return stop("Local English speech unavailable. Type instead.")
        }
        let node = audio.inputNode
        let format = node.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0 else { return stop("No audio input") }
        let r = SFSpeechAudioBufferRecognitionRequest()
        r.requiresOnDeviceRecognition = true
        r.shouldReportPartialResults = true
        r.contextualStrings = ["Hey Pilot", "Hey Pilot correct", "Hey Pilot pause", "Hey Pilot stop"]
        request = r
        let id = generation
        speech = recognizer.recognitionTask(with: r) { result, error in
            DispatchQueue.main.async {
                guard id == self.generation else { return }
                guard error == nil, self.available, ContinuousClock.now < self.deadline else {
                    return self.stop("Local recognition interrupted. Microphone off.")
                }
                guard let result else { return }
                self.lastWord = .now
                let words = result.bestTranscription.segments
                var end: TimeInterval?
                var command: [String] = []
                for word in words {
                    if let end, word.timestamp - end > 1.2 { break }
                    end = word.timestamp + word.duration
                    command.append(word.substring)
                }
                if let (op, text) = self.gate.accept(command.joined(separator: " "), final: result.isFinal) {
                    self.onCommand(op, text)
                    if op == "stop" { return self.stop() }
                }
                guard id == self.generation, result.isFinal else { return }
                self.closeUtterance()
                self.begin()
            }
        }
        node.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in r.append(buffer) }
        tapped = true
        do { try audio.start(); status = "Listening on device · Hey Pilot" }
        catch { stop("Microphone unavailable") }
    }
}
