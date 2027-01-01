import AppKit
import Carbon.HIToolbox

struct LaunchRequest: Decodable {
    let path: String
    let bundle_id: String
}

enum Refusal: String, Error {
    case invalid_request, inactive_or_locked, identity_mismatch, foreground_unconfirmed, activation_uncertain
}

@main struct Launch {
    @MainActor static func active() throws -> NSRunningApplication {
        let session = CGSessionCopyCurrentDictionary() as? [String:Any]
        guard session?[kCGSessionOnConsoleKey as String] as? Bool == true,
              session?[kCGSessionLoginDoneKey as String] as? Bool == true,
              session?["CGSSessionScreenIsLocked"] as? Bool != true,
              !IsSecureEventInputEnabled(),
              let app = NSWorkspace.shared.frontmostApplication,
              app.activationPolicy == .regular,
              app.bundleIdentifier != "com.apple.loginwindow"
            else { throw Refusal.inactive_or_locked }
        return app
    }

    @MainActor static func run() async throws -> [String:Any] {
        let data = FileHandle.standardInput.readData(ofLength:8193)
        guard data.count <= 8192, let request = try? JSONDecoder().decode(LaunchRequest.self,from:data),
              request.path.hasPrefix("/"), request.path.hasSuffix(".app"), !request.bundle_id.isEmpty
            else { throw Refusal.invalid_request }
        let ws = NSWorkspace.shared
        let url = URL(fileURLWithPath:request.path,isDirectory:true)
        guard url.resolvingSymlinksInPath().path == request.path,
              let bundle = Bundle(url:url), bundle.bundleIdentifier == request.bundle_id,
              let executable = bundle.executableURL,
              executable.resolvingSymlinksInPath().path.hasPrefix(request.path+"/Contents/MacOS/"),
              FileManager.default.isExecutableFile(atPath:executable.path),
              ws.urlForApplication(withBundleIdentifier:request.bundle_id)?.resolvingSymlinksInPath().path == request.path
            else { throw Refusal.identity_mismatch }
        func matches(_ app:NSRunningApplication) -> Bool {
            app.bundleIdentifier == request.bundle_id &&
            app.bundleURL?.resolvingSymlinksInPath().path == request.path &&
            app.executableURL?.resolvingSymlinksInPath() == executable.resolvingSymlinksInPath() &&
            !app.isTerminated
        }
        let existing = NSRunningApplication.runningApplications(withBundleIdentifier:request.bundle_id)
        guard existing.count <= 1, existing.allSatisfy(matches) else { throw Refusal.identity_mismatch }
        let before = try active()
        let target: NSRunningApplication
        if matches(before) {
            target = before
        } else if let running = existing.first {
            guard running.activate(options:[]) else { throw Refusal.activation_uncertain }
            target = running
        } else {
            let config = NSWorkspace.OpenConfiguration()
            config.activates = true
            config.createsNewApplicationInstance = false
            config.promptsUserIfNeeded = false
            config.addsToRecentItems = false
            target = try await ws.openApplication(at:url,configuration:config)
        }
        guard matches(target) else { throw Refusal.activation_uncertain }
        for _ in 0..<30 {
            let current = try active()
            if current.processIdentifier == target.processIdentifier && matches(current) {
                return ["ok":true,"bundle_id":request.bundle_id,"pid":current.processIdentifier,
                        "previous_pid":before.processIdentifier,"observation":UUID().uuidString]
            }
            if current.processIdentifier != before.processIdentifier { break }
            try await Task.sleep(for:.milliseconds(100))
        }
        throw Refusal.foreground_unconfirmed
    }

    static func main() async {
        let result:[String:Any]
        do { result = try await run() }
        catch { result = ["ok":false,"error":((error as? Refusal) ?? .activation_uncertain).rawValue] }
        if let data = try? JSONSerialization.data(withJSONObject:result) {
            FileHandle.standardOutput.write(data)
        }
    }
}
