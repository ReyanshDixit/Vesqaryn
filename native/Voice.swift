import SwiftUI
import Speech
import AVFoundation

final class Listener: ObservableObject {
    @Published var status = "Microphone off"
    @Published var listening = false
    @Published var draft = ""
    @Published var interim = ""
    @Published var task = ""
    @Published var message = ""
    let audio = AVAudioEngine()
    let recognizer = SFSpeechRecognizer()
    var speech: SFSpeechRecognitionTask?
    var request: SFSpeechAudioBufferRecognitionRequest?
    var generation = UUID()
    var tapped = false
    let queue = DispatchQueue(label:"dev.vesqaryn.instructions")

    func stop(_ reason:String = "Microphone off") {
        generation = UUID()
        audio.stop()
        if tapped { audio.inputNode.removeTap(onBus:0); tapped = false }
        request?.endAudio()
        speech?.cancel()
        speech = nil
        request = nil
        interim = ""
        listening = false
        status = reason
    }

    func enable() {
        stop()
        listening = true
        status = "Checking permissions"
        let id = generation
        AVCaptureDevice.requestAccess(for:.audio) { granted in
            DispatchQueue.main.async {
                guard id == self.generation else { return }
                guard granted else { return self.stop("Microphone denied") }
                SFSpeechRecognizer.requestAuthorization { auth in
                    DispatchQueue.main.async {
                        guard id == self.generation else { return }
                        guard auth == .authorized else { return self.stop("Speech denied") }
                        self.begin()
                    }
                }
            }
        }
    }

    func begin() {
        guard let recognizer, recognizer.supportsOnDeviceRecognition, recognizer.isAvailable,
              AVCaptureDevice.authorizationStatus(for:.audio) == .authorized,
              SFSpeechRecognizer.authorizationStatus() == .authorized
            else { return stop("Local speech unavailable. Type instead.") }
        let node = audio.inputNode
        let format = node.outputFormat(forBus:0)
        guard format.channelCount > 0, format.sampleRate > 0 else { return stop("No input") }
        let r = SFSpeechAudioBufferRecognitionRequest()
        r.requiresOnDeviceRecognition = true
        r.shouldReportPartialResults = true
        request = r
        let id = generation
        speech = recognizer.recognitionTask(with:r) { result,error in
            DispatchQueue.main.async {
                guard id == self.generation else { return }
                if error != nil { return self.stop("Speech interrupted") }
                guard let result else { return }
                let text = result.bestTranscription.formattedString
                self.interim = text
                if result.isFinal {
                    if self.draft.isEmpty { self.draft = text }
                    else { self.message = "Draft pending. Repeat after review." }
                    self.stop()
                    self.listening = true
                    self.begin()
                }
            }
        }
        node.installTap(onBus:0,bufferSize:1024,format:format) { buffer,_ in r.append(buffer) }
        tapped = true
        do { try audio.start(); status = "Listening · on device" }
        catch { stop("Microphone unavailable") }
    }

    func send(_ op:String) {
        let target = task.trimmingCharacters(in:.whitespacesAndNewlines)
        guard op == "start" || (!target.isEmpty && !target.hasPrefix("-")) else {
            message = "Enter a task ID"
            return
        }
        var args = [op]
        if op != "start" { args.append(target) }
        if ["start","replan"].contains(op) {
            let text = draft.trimmingCharacters(in:.whitespacesAndNewlines)
            guard !text.isEmpty, !text.hasPrefix("@"), !text.hasPrefix("-") else { message = "Review instruction"; return }
            args.append(text)
            draft = ""
        }
        message = "Queued · \(op)"
        let command = args
        let lane = ["stop","pause"].contains(op) ? DispatchQueue.global(qos:.userInitiated) : queue
        lane.async {
            let p = Process()
            let root = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
            p.currentDirectoryURL = root
            guard let python = ["/opt/homebrew/bin/python3","/usr/local/bin/python3"]
                .first(where: { FileManager.default.isExecutableFile(atPath:$0) }) else {
                DispatchQueue.main.async { self.message = "Install Python 3.14 or use the CLI." }
                return
            }
            p.executableURL = URL(fileURLWithPath:python)
            p.arguments = ["v.py"] + command
            let pipe = Pipe()
            p.standardOutput = pipe
            p.standardError = FileHandle.nullDevice
            do {
                try p.run()
                let output = pipe.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                let summary = String(decoding:output.prefix(300),as:UTF8.self)
                DispatchQueue.main.async { self.message = p.terminationStatus == 0 ? summary : "Command failed. Inspect CLI." }
            } catch { DispatchQueue.main.async { self.message = "Check Python and app location." } }
        }
    }
}

@main struct Voice: App {
    @StateObject var mic = Listener()
    var body: some Scene {
        Window("Vesqaryn",id:"voice") {
            VStack(alignment:.leading,spacing:14) {
                HStack {
                    Text(mic.status).font(.headline)
                    Spacer()
                    Button(mic.listening ? "Stop listening" : "Enable local microphone") {
                        if mic.listening { mic.stop() } else { mic.enable() }
                    }
                }
                Text("Audio stays local. Confirmed instructions may reach the configured planner.")
                Text("Provisional · " + mic.interim).foregroundStyle(.secondary)
                TextField("Review or type an instruction",text:$mic.draft,axis:.vertical)
                Button("Confirm new task") { mic.send("start") }
                TextField("Existing task ID",text:$mic.task)
                HStack {
                    ForEach(["pause","stop","resume","replan"],id:\.self) { op in
                        Button(op == "replan" ? "Confirm correction" : op.capitalized) { mic.send(op) }
                    }
                }
                Text(mic.message).textSelection(.enabled)
            }.padding(24).frame(width:580).onDisappear { mic.stop() }
             .onReceive(Timer.publish(every:1,on:.main,in:.common).autoconnect()) { _ in
                if mic.tapped && (!mic.audio.isRunning || AVCaptureDevice.authorizationStatus(for:.audio) != .authorized || SFSpeechRecognizer.authorizationStatus() != .authorized) { mic.stop("Input interrupted") }
             }
        }
        MenuBarExtra(mic.listening ? "Vesqaryn · MIC ON" : "Vesqaryn · Off") {
            Button("Stop listening") { mic.stop() }
            Button("Quit") { mic.stop(); NSApp.terminate(nil) }
        }
    }
}
