import SwiftUI
import AVFoundation
import Speech
import ApplicationServices
import Security

// Bind a local login Keychain item to the planner's endpoint and credential name.
enum Vault {
    static func query(_ account: String) -> [String:Any] {
        [kSecClass as String:kSecClassGenericPassword,
         kSecAttrService as String:"dev.vesqaryn.live.planner",
         kSecAttrAccount as String:account,
         kSecAttrSynchronizable as String:false]
    }
    static func save(_ account: String, _ key: String) -> Bool {
        guard !account.isEmpty, !key.isEmpty, key.utf8.count <= 4096,
              key.utf8.allSatisfy({ $0 > 32 && $0 < 127 }) else { return false }
        var q = query(account)
        let data = [kSecValueData as String:Data(key.utf8)]
        let result = SecItemUpdate(q as CFDictionary, data as CFDictionary)
        if result != errSecItemNotFound { return result == errSecSuccess }
        q[kSecValueData as String] = Data(key.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(q as CFDictionary, nil) == errSecSuccess
    }
    static func read(_ account: String) -> String? {
        var q = query(account)
        q[kSecReturnData as String] = true
        var value: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary,&value) == errSecSuccess,
              let data = value as? Data else { return nil }
        return String(data:data,encoding:.utf8)
    }
}

struct Update: Decodable {
    let state, detail, token: String
    let provider, account: String?
}

final class Session: ObservableObject {
    @Published var phase = "Starting"
    @Published var detail = ""
    @Published var draft = ""
    @Published var provider = ""
    @Published var notice = ""
    @Published var busy = false
    @Published var online = false
    @Published var account = ""
    @Published var local = true
    @Published var browser = false
    @Published var scope = "com.apple.TextEdit"
    private var token = ""
    private var interrupted = false
    private var requestedStop = false
    private var started = false
    private let process = Process()
    private let input = Pipe()
    private let output = Pipe()

    func boot() {
        guard !started else { return }
        started = true
        let root = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
        process.currentDirectoryURL = root
        let python = ["/usr/local/bin/python3","/opt/homebrew/bin/python3"].first {
            FileManager.default.isExecutableFile(atPath:$0)
        }
        guard let python else { phase = "Install Python 3.14"; return }
        process.executableURL = URL(fileURLWithPath:python)
        process.arguments = ["-E","-s","-u","live.py"]
        process.environment = ["HOME":NSHomeDirectory(), "PATH":"/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        do { try process.run() } catch { phase = "Check Python and app location"; return }
        let reader = output.fileHandleForReading
        Task {
            do {
                for try await line in reader.bytes.lines {
                    let value = try JSONDecoder().decode(Update.self, from:Data(line.utf8))
                    await MainActor.run { self.receive(value) }
                }
            } catch { try? input.fileHandleForWriting.close() }
            await MainActor.run {
                self.phase = "Disconnected"
                self.detail = "Check config and app location. Run recover before retrying."
                self.busy = false
                self.online = false
            }
        }
    }

    func receive(_ event: Update) {
        if let p = event.provider { provider = p; account = event.account ?? ""; online = true }
        let active = ["working","send","act","verify"].contains(event.state)
        if interrupted && active { return }
        busy = active
        phase = interrupted && event.state == "paused" && requestedStop ? "Stopped" : event.state
        token = event.token
        detail = event.detail
    }

    private func write(_ value: [String:Any]) {
        do {
            var data = try JSONSerialization.data(withJSONObject:value)
            data.append(10)
            try input.fileHandleForWriting.write(contentsOf:data)
        } catch {
            phase = "Connection failed"
            online = false
            try? input.fileHandleForWriting.close()
        }
    }

    func start() {
        guard online, !busy else { return }
        interrupted = false
        busy = true
        phase = "working"
        notice = ""
        detail = "Starting scoped observation"
        write(["op":"start","kind":browser ? "browser":"desktop","scope":scope,
               "goal":draft,"local":local])
    }

    func command(_ op:String, _ text:String = "") {
        if busy {
            interrupted = true
            requestedStop = op == "stop"
            token = ""
            phase = "Interrupting"
            detail = "Waiting for outstanding work to settle. No further approvals."
            write(["op":op == "instruct" ? "correct":op])
        }
        if !text.isEmpty { draft = text; notice = "New draft · review before starting" }
        if op == "correct" && text.isEmpty { draft = "" }
    }

    func decide(_ op:String, more:Bool = false) {
        guard busy, !interrupted, phase == op, !token.isEmpty else { return }
        var reply: [String:Any] = ["op":op,"token":token,"more":more]
        if op == "send" && !account.isEmpty {
            guard let key = Vault.read(account) else { notice = "Add or unlock the planner key first"; return }
            reply["key"] = key
        }
        guard busy, !interrupted, phase == op, !token.isEmpty else { return }
        phase = "working"
        detail = "Waiting for the operator"
        token = ""
        write(reply)
    }
}

@main struct Voice: App {
    @StateObject private var mic = Listener()
    @StateObject private var task = Session()
    @State private var secret = ""
    @State private var synthesizer = AVSpeechSynthesizer()
    @State private var spoken = false
    @State private var access = false

    private func silence() {
        synthesizer.stopSpeaking(at:.immediate)
    }

    private func halt() {
        silence()
        mic.stop()
        task.command("stop")
        secret = ""
    }

    private func announce(_ phase:String) {
        silence()
        let prompts = ["send":"Review the text before sharing.", "act":"Review the proposed action.",
                       "verify":"Check the result.", "paused":"Paused.", "completed":"Task completed."]
        guard spoken, !mic.listening, unlocked(), let prompt = prompts[phase] else { return }
        let utterance = AVSpeechUtterance(string:prompt)
        utterance.voice = AVSpeechSynthesisVoice(language:"en-US")
        synthesizer.speak(utterance)
    }

    @ViewBuilder private var settingsPanel: some View {
        HStack {
            Button("Setup & permissions") { access = true }.disabled(task.busy || mic.listening)
            Text("Choose a target, type or dictate, then review before Observe.").font(.callout)
            Spacer()
        }
        VoiceControls(mic:mic, spoken:$spoken, silence:silence)
        Divider()
        HStack {
            Picker("Target",selection:$task.browser) {
                Text("Window OCR").tag(false)
                Text("CDP tab").tag(true)
            }.frame(width:205).onChange(of:task.browser) { _, b in task.scope = b ? "" : "com.apple.TextEdit" }
            TextField(task.browser ? "Dedicated tab ID" : "Bundle identifier", text:$task.scope)
            Toggle("Literal · offline",isOn:$task.local)
        }.disabled(task.busy)
        if !task.local {
            Text(task.provider).textSelection(.enabled)
            if !task.account.isEmpty {
                HStack {
                    SecureField("Planner key · stored in login Keychain",text:$secret)
                    Button("Save key") {
                        task.notice = Vault.save(task.account,secret) ? "Key saved" : "Keychain save failed"
                        secret = ""
                    }.disabled(secret.isEmpty)
                }
            }
        }
    }
    var body: some Scene {
        Window("Vesqaryn Live", id:"voice") {
            VStack(alignment:.leading, spacing:12) {
                settingsPanel
                TextField(task.local ? (task.browser ? "Click #go" : "Type Hello") : "Instruction or replacement goal",text:$task.draft,axis:.vertical)
                    .lineLimit(1...4).textFieldStyle(.roundedBorder)
                    .onChange(of: task.draft) { _, _ in if task.busy && task.phase != "Interrupting" { task.command("correct",task.draft) } }
                Text("Allow local reads of this target for the task, including before and after input. Switch back within 4 seconds after Observe or Approve.").font(.callout)
                HStack {
                    Button("Observe target") { task.start() }.disabled(!task.online || task.busy || task.draft.isEmpty || task.scope.isEmpty)
                    Button("Pause") { silence(); task.command("pause") }.disabled(!task.busy)
                    Button("Stop + mute",role:.destructive) { halt() }
                    Spacer()
                    Text(task.phase.uppercased()).font(.headline).foregroundStyle(.blue)
                }
                Text(task.notice).foregroundStyle(.secondary)
                ScrollView {
                    Text(verbatim:task.detail).font(.system(.callout,design:.monospaced))
                        .textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                }.padding(10).background(.quaternary,in:RoundedRectangle(cornerRadius:9))
                if task.phase == "send" {
                    Text("Check the destination and every line above. Redaction can miss private details. Only the goal, shown evidence, tool schema and instructions go to the planner. Audio and pixels stay local.")
                    Button("Share text once with this planner") { task.decide("send") }
                } else if task.phase == "act" {
                    Button("Approve exact action and recheck") { task.decide("act") }
                } else if task.phase == "verify" {
                    HStack {
                        Button("I verified the effect · finish") { task.decide("verify") }
                        if !task.local { Button("Verified · observe next step") { task.decide("verify",more:true) } }
                    }
                }
            }.padding(22).frame(minWidth:690,idealWidth:740,minHeight:600,idealHeight:720)
             .sheet(isPresented:$access) { AccessPanel() }
             .onAppear {
                 mic.onCommand = { op, text in
                     silence()
                     task.command(op,text)
                 }
                 task.boot()
             }
             .onChange(of:task.phase) { _, next in announce(next) }
             .onReceive(NotificationCenter.default.publisher(for:NSApplication.willTerminateNotification)) { _ in halt() }
             .onDisappear { halt() }
        }
        MenuBarExtra((mic.listening ? "MIC ON · " : "Mic off · ") + task.phase) {
            Button("Pause") { silence(); task.command("pause") }
            Button("Stop + mute") { halt() }
            Button("Quit") { halt(); NSApp.terminate(nil) }
        }
    }
}

private struct VoiceControls: View {
    @ObservedObject var mic: Listener
    @Binding var spoken: Bool
    let silence: () -> Void
    @State private var language = "en-US"
    @GestureState private var holding = false
    @State private var ownsPress = false
    private static let languages = Set(SFSpeechRecognizer.supportedLocales().map {
        $0.identifier.replacingOccurrences(of:"_",with:"-")
    }).union(["en-US"]).sorted()

    var body: some View {
        VStack(alignment:.leading,spacing:6) {
            HStack {
                Circle().fill(mic.listening ? Color.orange : .secondary).frame(width:9)
                Text(mic.status).font(.headline).lineLimit(2)
                Spacer()
                Toggle("Speak status",isOn:$spoken)
                    .onChange(of:spoken) { _, on in if !on { silence() } }
                Button("Mute") { ownsPress = false; silence(); mic.stop() }
            }
            HStack {
                Picker("Language",selection:$language) {
                    ForEach(Self.languages,id:\.self) { id in
                        Text(Locale.current.localizedString(forIdentifier:id) ?? id).tag(id)
                    }
                }.frame(maxWidth:300).disabled(mic.listening || holding)
                Text(ownsPress ? "Release to finish" : "Hold to talk")
                    .frame(width:125,height:28)
                    .background(ownsPress ? Color.orange : Color.accentColor,in:RoundedRectangle(cornerRadius:6))
                    .foregroundStyle(.white)
                    .contentShape(Rectangle())
                    .gesture(DragGesture(minimumDistance:0).updating($holding) { _, down, _ in down = true })
                    .onChange(of:holding) { _, down in
                        if down && !mic.listening {
                            silence()
                            ownsPress = true
                            mic.enable(locale:language,wake:false)
                        } else if !down && ownsPress {
                            ownsPress = false
                            if mic.listening { mic.finish() }
                        }
                    }
                Button("Hey Pilot · 5 min") {
                    silence()
                    mic.enable(locale:language,wake:true)
                }.disabled(mic.listening || holding)
            }
            Text("On-device only. Nearby voices can be heard. Hold for one draft or enable “Hey Pilot” before each instruction. Controls in English: pause, stop, correct … Voice cannot approve.").font(.callout).foregroundStyle(.secondary)
            if mic.listening && !mic.partial.isEmpty {
                Text(verbatim:"Hearing · " + mic.partial).lineLimit(1)
            }
        }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.willResignActiveNotification)) { _ in
            if ownsPress { ownsPress = false; mic.stop() }
        }
    }
}

private struct AccessPanel: View {
    @Environment(\.dismiss) private var dismiss
    @State private var status: [String:String] = [:]

    private func refresh() {
        func label(_ allowed:Bool) -> String { allowed ? "authorized" : "not granted" }
        status = permissionState()
        status["Accessibility"] = label(AXIsProcessTrusted())
        status["Screen Recording"] = label(CGPreflightScreenCaptureAccess())
        status["Input Monitoring"] = label(CGPreflightListenEventAccess())
        status["Post Event"] = label(CGPreflightPostEventAccess())
    }

    private func row(_ name:String, _ why:String, request: (() -> Void)? = nil) -> some View {
        HStack {
            VStack(alignment:.leading) {
                Text(name + " · " + (status[name] ?? "checking")).bold()
                Text(why).foregroundStyle(.secondary)
            }
            Spacer()
            if let request, status[name] != "authorized" {
                Button("Request") { request(); refresh() }
                    .accessibilityLabel("Request " + name)
            }
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            Text("Choose only the access you need").font(.title2.bold())
            Text("Live app status. The desktop helper checks its own permissions again. For a local test, choose Literal and a dedicated CDP tab to avoid desktop permissions.")
            Divider()
            Text("Voice · requested when you start listening").bold()
            row("Microphone","Hear nearby audio during the selected session.")
            row("Speech Recognition","Create local drafts. If unavailable, type your instructions.")
            Text("Desktop · request only for window control").bold()
            row("Accessibility","Read controls and verify focus.") {
                _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt":true] as CFDictionary)
            }
            row("Screen Recording","Read the selected window with OCR. Also called Screen & System Audio Recording.") {
                _ = CGRequestScreenCaptureAccess()
            }
            row("Input Monitoring","Check input access before desktop control.") {
                _ = CGRequestListenEventAccess()
            }
            row("Post Event","Send approved input. Managed under Accessibility.") {
                _ = CGRequestPostEventAccess()
            }
            Divider()
            Text("System Settings → Privacy & Security → permission above. Toggle the requesting app on to grant or off to revoke. Stop and mute first. Relaunch if macOS asks, then recheck. You can always complete actions manually.")
            HStack {
                Button("Recheck") { refresh() }
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(22).frame(width:620)
        .onAppear { refresh() }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.didBecomeActiveNotification)) { _ in refresh() }
    }
}
