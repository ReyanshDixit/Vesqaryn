import SwiftUI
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
    private var permissions: some View {
        HStack {
            Button("Request Screen Recording") {
                task.notice = CGRequestScreenCaptureAccess() ? "Screen access granted" : "Check Privacy & Security, then relaunch"
            }
            Button("Request Accessibility") {
                let options = ["AXTrustedCheckOptionPrompt":true] as CFDictionary
                task.notice = AXIsProcessTrustedWithOptions(options) ? "Accessibility granted" : "Check Privacy & Security, then relaunch"
            }
        }.disabled(task.busy)
    }
    @ViewBuilder private var settingsPanel: some View {
        HStack {
            Circle().fill(mic.listening ? Color.orange : .secondary).frame(width:9)
            Text(mic.status).font(.headline)
            Spacer()
            Button(mic.listening ? "Mute" : "Listen locally · 5 min") {
                if mic.listening { mic.stop() } else { mic.enable() }
            }
        }
        Text("On-device English speech processes nearby sound while enabled. Say “Hey Pilot” before an instruction, “pause”, “stop” or “correct …”. Voice cannot approve.").foregroundStyle(.secondary)
        if !task.browser { permissions }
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
                    Button("Pause") { task.command("pause") }.disabled(!task.busy)
                    Button("Stop + mute",role:.destructive) { task.command("stop"); mic.stop() }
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
             .onAppear { mic.onCommand = { task.command($0,$1) }; task.boot() }
             .onDisappear { task.command("stop"); mic.stop(); secret = "" }
        }
        MenuBarExtra((mic.listening ? "MIC ON · " : "Mic off · ") + task.phase) {
            Button("Pause") { task.command("pause") }
            Button("Stop + mute") { task.command("stop"); mic.stop() }
            Button("Quit") { task.command("stop"); mic.stop(); NSApp.terminate(nil) }
        }
    }
}
