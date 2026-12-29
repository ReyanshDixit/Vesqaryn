import AppKit
import ScreenCaptureKit
import CryptoKit

typealias Object = [String:Any]
struct Fault: Error { let reason: String; init(_ s: String) { reason = s } }
struct Command: Decodable {
    let op: String
    var context: String?
    var capture: Bool?
    var x,y,toX,toY,dy,code: Int?
    var text: String?
}

func digest(_ object: Object) throws -> String {
    let bytes = try JSONSerialization.data(withJSONObject: object, options: .sortedKeys)
    return Data(SHA256.hash(data: bytes)).base64EncodedString()
}

func environment() throws -> Object {
    let s = CGSessionCopyCurrentDictionary() as? Object
    guard s?[kCGSessionOnConsoleKey as String] as? Bool == true,
          s?[kCGSessionLoginDoneKey as String] as? Bool == true,
          s?["CGSSessionScreenIsLocked"] as? Bool != true,
          let app = NSWorkspace.shared.frontmostApplication,
          app.bundleIdentifier != "com.apple.loginwindow",
          let pointer = CGEvent(source:nil)?.location else { throw Fault("inactive_or_locked") }
    var ids = [CGDirectDisplayID](repeating:0,count:32)
    var count: UInt32 = 0
    guard CGGetActiveDisplayList(32,&ids,&count) == .success, count > 0, count < 32
        else { throw Fault("display_unavailable") }
    let displays: [Object] = try ids.prefix(Int(count)).sorted().map { id in
        let r = CGDisplayBounds(id)
        guard CGDisplayIsAsleep(id) == 0, let mode = CGDisplayCopyDisplayMode(id)
            else { throw Fault("display_asleep") }
        return ["id":id,"x":r.minX,"y":r.minY,"width":r.width,"height":r.height,
                "pixelWidth":mode.pixelWidth,"pixelHeight":mode.pixelHeight]
    }
    return ["pid":app.processIdentifier, "app":app.bundleIdentifier ?? "unknown",
            "pointer":["x":pointer.x,"y":pointer.y],"displays":displays,
            "screenRecording":CGPreflightScreenCaptureAccess(),"accessibility":AXIsProcessTrusted()]
}

func point(_ x:Int?, _ y:Int?, _ displays:[Object]) throws -> CGPoint {
    guard let x, let y else { throw Fault("missing_point") }
    let p = CGPoint(x:x,y:y)
    for d in displays {
        if let id = d["id"] as? UInt32, CGDisplayBounds(id).contains(p) { return p }
    }
    throw Fault("outside_displays")
}

func act(_ c:Command, _ displays:[Object]) throws {
    guard AXIsProcessTrusted(), CGPreflightScreenCaptureAccess(),
          try digest(environment()) == c.context else { throw Fault("permissions_or_context_changed") }
    func mouse(_ type:CGEventType,_ p:CGPoint) throws -> CGEvent {
        guard let e = CGEvent(mouseEventSource:nil,mouseType:type,mouseCursorPosition:p,mouseButton:.left)
            else { throw Fault("mouse_failed") }
        return e
    }
    switch c.op {
    case "key","text":
        var code = 0
        if c.op == "key" {
            guard let k = c.code, (0...53).contains(k) || (123...126).contains(k)
                else { throw Fault("invalid_key") }
            code = k
        }
        guard let down = CGEvent(keyboardEventSource:nil,virtualKey:CGKeyCode(code),keyDown:true),
              let up = CGEvent(keyboardEventSource:nil,virtualKey:CGKeyCode(code),keyDown:false)
            else { throw Fault("keyboard_failed") }
        if c.op == "text" {
            guard let text = c.text, (1...20).contains(text.utf16.count),
                  text.rangeOfCharacter(from:.controlCharacters) == nil else {throw Fault("invalid_text")}
            let chars = Array(text.utf16)
            for e in [down,up] { e.keyboardSetUnicodeString(stringLength:chars.count,unicodeString:chars) }
        }
        down.post(tap:.cghidEventTap)
        up.post(tap:.cghidEventTap)
    case "click","drag","move","scroll":
        let p = try point(c.x,c.y,displays)
        let end = c.op == "drag" ? try point(c.toX,c.toY,displays) : p
        var events = [try mouse(.mouseMoved,p)]
        if c.op == "scroll" {
            guard let dy = c.dy, (-50...50).contains(dy), dy != 0,
                  let wheel = CGEvent(scrollWheelEvent2Source:nil,units:.line,wheelCount:1,
                                      wheel1:Int32(dy),wheel2:0,wheel3:0) else { throw Fault("invalid_scroll") }
            events.append(wheel)
        } else if c.op != "move" {
            events.append(try mouse(.leftMouseDown,p))
            if c.op == "drag" { events.append(try mouse(.leftMouseDragged,end)) }
            events.append(try mouse(.leftMouseUp,end))
        }
        for event in events { event.post(tap:.cghidEventTap) }
    default: throw Fault("unknown_action")
    }
}

@main struct Desktop {
    static func run() async throws -> Object {
        let input = FileHandle.standardInput.readData(ofLength:65537)
        guard input.count <= 65536 else { throw Fault("oversized") }
        let c = try JSONDecoder().decode(Command.self,from:input)
        guard ["observe","health","key","text","move","click","drag","scroll"].contains(c.op)
            else { throw Fault("unknown_action") }
        if !["observe","health"].contains(c.op) {
            guard c.context != nil else { throw Fault("observation_required") }
            try act(c,try environment()["displays"] as! [Object])
            try await Task.sleep(for:.milliseconds(180))
        }
        var result = try environment()
        let context = try digest(result)
        if c.capture == true && c.op != "health" {
            guard CGPreflightScreenCaptureAccess() else { throw Fault("screen_recording_required") }
            let content = try await SCShareableContent.excludingDesktopWindows(false,onScreenWindowsOnly:true)
            var screens = [String]()
            for row in result["displays"] as! [Object] {
                guard let d = content.displays.first(where:{$0.displayID == row["id"] as? UInt32})
                    else { throw Fault("missing_display") }
                let cfg = SCStreamConfiguration()
                cfg.width = d.width
                cfg.height = d.height
                let filter = SCContentFilter(display:d,excludingWindows:[])
                let image = try await SCScreenshotManager.captureImage(contentFilter:filter,configuration:cfg)
                guard let data = NSBitmapImageRep(cgImage:image).representation(using:.png,properties:[:])
                    else { throw Fault("capture_failed") }
                screens.append(data.base64EncodedString())
            }
            guard try digest(environment()) == context else { throw Fault("changed_during_capture") }
            result["screens"] = screens
        }
        result["ok"] = true
        result["context"] = context
        result["observation"] = UUID().uuidString
        return result
    }
    static func main() async {
        do { print(String(decoding:try JSONSerialization.data(withJSONObject:try await run()),as:UTF8.self)) }
        catch { print("{\"ok\":false,\"error\":\"\((error as? Fault)?.reason ?? "invalid_or_unavailable")\"}") }
    }
}
