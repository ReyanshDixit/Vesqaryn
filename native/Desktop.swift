import Speech
import AVFoundation
import AppKit
import ScreenCaptureKit
import CryptoKit
import Vision
import Carbon.HIToolbox

typealias Object = [String:Any]
struct Fault: Error { let reason: String; init(_ s: String) { reason = s } }
struct Command: Decodable {
    let op: String
    var context: String?
    var capture: Bool?
    var stream: Bool?
    var modifiers: [String]?
    var scope: String?
    var windowID: CGWindowID?
    var x,y,toX,toY,dy,code: Int?
    var text: String?
}

func digest(_ object: Object) throws -> String {
    let bytes = try JSONSerialization.data(withJSONObject: object, options: .sortedKeys)
    return Data(SHA256.hash(data: bytes)).base64EncodedString()
}

private func attribute(_ e: AXUIElement, _ name: String) -> CFTypeRef? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(e, name as CFString, &value) == .success else { return nil }
    return value
}

private func element(_ e: AXUIElement, _ name: String) -> AXUIElement? {
    guard let v = attribute(e,name), CFGetTypeID(v)==AXUIElementGetTypeID() else { return nil }
    return (v as! AXUIElement)
}

private func bounds(_ e: AXUIElement) -> [Double]? {
    guard let p = attribute(e,"AXPosition"), let s = attribute(e,"AXSize"),
          CFGetTypeID(p)==AXValueGetTypeID(), CFGetTypeID(s)==AXValueGetTypeID() else { return nil }
    var pt = CGPoint.zero
    var size = CGSize.zero
    guard AXValueGetValue(p as! AXValue,.cgPoint,&pt),
          AXValueGetValue(s as! AXValue,.cgSize,&size),
          size.width>0, size.height>0 else { return nil }
    return [pt.x,pt.y,size.width,size.height]
}

private func treeDigest(_ window: AXUIElement) throws -> String {
    var queue = [window]
    var rows = [Object]()
    let start = ProcessInfo.processInfo.systemUptime
    while rows.count < queue.count {
        guard queue.count <= 256, ProcessInfo.processInfo.systemUptime - start < 2 else { throw Fault("ax_tree_limit") }
        let item = queue[rows.count]
        guard let role = attribute(item,"AXRole") as? String else { throw Fault("ax_tree_unavailable") }
        let names = ["AXTitle","AXIdentifier","AXSubrole","AXDescription","AXPlaceholderValue"]
        let labels = names.map { attribute(item,$0) as? String ?? "" }
        let sensitive = labels.joined(separator:" ").range(of:"secure|password|passcode|credential|secret|token|credit.?card|otp",
            options:[.regularExpression,.caseInsensitive]) != nil
        guard !sensitive else { throw Fault("sensitive_control") }
        var children: CFTypeRef?
        let code = AXUIElementCopyAttributeValue(item,kAXChildrenAttribute as CFString,&children)
        guard code == .success || code == .attributeUnsupported || code == .noValue else { throw Fault("ax_tree_incomplete") }
        let nodes = children as? [AXUIElement] ?? []
        guard queue.count + nodes.count <= 256 else { throw Fault("ax_tree_limit") }
        queue.append(contentsOf:nodes)
        var row:Object = ["role":role,"labels":labels,"children":nodes.count,"frame":bounds(item) ?? [],
                          "enabled":attribute(item,"AXEnabled") as? Bool ?? false,
                          "selected":attribute(item,"AXSelected") as? Bool ?? false]
        if role == "AXTextArea" || role == "AXStaticText" || role == "AXScrollBar" {
            if let v = attribute(item,"AXValue") {
                let text = String(describing:v)
                guard text.utf8.count <= 65536 else { throw Fault("ax_value_limit") }
                row["value"] = try digest(["v":text])
            }
        }
        rows.append(row)
    }
    return try digest(["nodes":rows])
}

private func focus(_ pid: pid_t) throws -> Object {
    guard AXIsProcessTrusted(), !IsSecureEventInputEnabled() else { return [:] }
    let app = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app,0.5)
    guard let window = element(app,"AXFocusedWindow"),
          let control = element(app,"AXFocusedUIElement"),
          let owner = element(control,"AXWindow"), CFEqual(window,owner),
          let w = bounds(window), let b = bounds(control),
          let role = attribute(control,"AXRole") as? String else { return [:] }
    let subrole = attribute(control,"AXSubrole") as? String ?? ""
    let label = attribute(control,"AXTitle") as? String ?? ""
    let identifier = attribute(control,"AXIdentifier") as? String ?? ""
    let title = attribute(window,"AXTitle") as? String ?? ""
    let windowID = attribute(window,"AXIdentifier") as? String ?? ""
    var selection = [Int]()
    if let selected = attribute(control,"AXSelectedTextRange"),
       CFGetTypeID(selected) == AXValueGetTypeID() {
        var range = CFRange()
        if AXValueGetValue(selected as! AXValue,.cfRange,&range) {
            selection = [range.location,range.length]
        }
    }
    let tree = try treeDigest(window)
    let signature = try digest(["tree":tree,"selection":selection,"window":w,"title":title,"windowID":windowID,
                                "bounds":b,"id":identifier,"label":label,"role":role,"subrole":subrole])
    let sensitive = [subrole,label,identifier].joined(separator:" ").range(
        of:"secure|password|secret|token|passcode|credential|credit.?card|otp",
        options:[.regularExpression,.caseInsensitive]) != nil
    let editable = role == "AXTextArea" || (role == "AXTextField" && subrole == "AXSearchField")
    return ["selection":selection,"tree_hash":tree,"windowBounds":w,"focus":signature,"inputAllowed":!sensitive,
            "typingAllowed":!sensitive && editable && attribute(control,"AXEnabled") as? Bool == true]
}

private func verifyPoint(_ p: CGPoint, _ pid: pid_t) throws {
    var hit: AXUIElement?
    let root = AXUIElementCreateSystemWide()
    guard AXUIElementCopyElementAtPosition(root,Float(p.x),Float(p.y),&hit) == .success,
          let hit, let owner = element(hit,"AXWindow"),
          let window = element(AXUIElementCreateApplication(pid),"AXFocusedWindow"),
          CFEqual(owner,window), let role = attribute(hit,"AXRole") as? String,
          !(role == "AXTextField" && attribute(hit,"AXSubrole") == nil),
          attribute(hit,"AXSubrole") as? String != "AXSecureTextField"
          else { throw Fault("pointer_target_uncertain") }
}

func environment(observe: Bool = true, scope: String? = nil) throws -> Object {
    let s = CGSessionCopyCurrentDictionary() as? Object
    guard s?[kCGSessionOnConsoleKey as String] as? Bool == true,
          s?[kCGSessionLoginDoneKey as String] as? Bool == true,
          s?["CGSSessionScreenIsLocked"] as? Bool != true,
          let app = NSWorkspace.shared.frontmostApplication,
          app.bundleIdentifier != "com.apple.loginwindow",
          let pointer = CGEvent(source:nil)?.location else { throw Fault("inactive_or_locked") }
    if let scope, app.bundleIdentifier != scope { throw Fault("wrong_application") }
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
    return ["focusState":observe ? try focus(app.processIdentifier) : Object(),"pid":app.processIdentifier, "app":app.bundleIdentifier ?? "unknown",
            "pointer":["x":pointer.x,"y":pointer.y],"displays":displays,
            "screenRecording":CGPreflightScreenCaptureAccess(),"accessibility":AXIsProcessTrusted()]
}

// Only the exact frontmost window is eligible. Never fall back to a display.
// Cursor motion while returning to the app does not invalidate keyboard input.
// Selection, process, window identity, focus and geometry remain bound.
private struct ScopedWindow {
    let id: CGWindowID
    let context: String
    let pid: pid_t
    let frame: CGRect

    init(_ env: Object, _ bundle: String) throws {
        guard AXIsProcessTrusted() else { throw Fault("accessibility_required") }
        guard CGPreflightScreenCaptureAccess() else { throw Fault("screen_recording_required") }
        guard !bundle.isEmpty, bundle != "unknown", env["app"] as? String == bundle,
              let process = env["pid"] as? pid_t else { throw Fault("wrong_application") }
        guard !IsSecureEventInputEnabled(),
              let focus = env["focusState"] as? Object, focus["inputAllowed"] as? Bool == true,
              let rect = focus["windowBounds"] as? [Double], rect.count == 4,
              let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements],
                                                       kCGNullWindowID) as? [Object]
            else { throw Fault("unsafe_or_missing_focus") }
        let bounds = CGRect(x:rect[0],y:rect[1],width:rect[2],height:rect[3])
        let candidates = windows.compactMap { row -> CGWindowID? in
            guard row[kCGWindowOwnerPID as String] as? pid_t == process,
                  row[kCGWindowLayer as String] as? Int == 0,
                  let info = row[kCGWindowBounds as String] as? Object,
                  CGRect(dictionaryRepresentation:info as CFDictionary) == bounds
                else { return nil }
            return row[kCGWindowNumber as String] as? CGWindowID
        }
        guard candidates.count == 1, let number = candidates.first else {
            throw Fault("ambiguous_or_missing_window")
        }
        id = number
        pid = process
        frame = bounds
        var state = env
        state.removeValue(forKey:"pointer")
        state["windowID"] = id
        context = "window-" + (try digest(state))
    }
}

private func scopedObservation(_ bundle: String, _ expected: CGWindowID?, stream: Bool = false) async throws -> Object {
    let env = try environment(scope:bundle)
    let target = try ScopedWindow(env,bundle)
    guard expected == nil || expected == target.id else { throw Fault("window_changed") }
    let content = try await SCShareableContent.excludingDesktopWindows(true,onScreenWindowsOnly:true)
    guard let window = content.windows.first(where: { $0.windowID == target.id }),
          window.owningApplication?.processID == target.pid,
          window.owningApplication?.bundleIdentifier == bundle, window.frame == target.frame,
          window.isOnScreen, window.frame.width <= 8192, window.frame.height <= 8192
        else { throw Fault("window_unavailable") }
    guard try ScopedWindow(environment(scope:bundle),bundle).context == target.context else { throw Fault("changed_during_capture") }
    let capture = try await captureWindow(window,stream:stream)
    guard try ScopedWindow(environment(scope:bundle),bundle).context == target.context else { throw Fault("changed_during_capture") }
    let focus = env["focusState"] as! Object
    let ops = focus["typingAllowed"] as? Bool == true ? ["text","key"] : []
    return ["ok":true,"screenRecording":true,"accessibility":true,"app":bundle,"bundle":bundle,"windowID":target.id,
            "context":target.context,"focusState":focus,"operations":ops,
            "ocr":capture.ocr,"screenshot_hash":capture.hash]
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
    let current = try environment()
    func matches(_ env: Object) throws -> Bool {
        if c.context?.hasPrefix("window-") == true {
            guard ["text","key"].contains(c.op), let app = env["app"] as? String else { return false }
            return try ScopedWindow(env,app).context == c.context
        }
        return try digest(env) == c.context
    }
    guard AXIsProcessTrusted(), CGPreflightScreenCaptureAccess(),
          let state = current["focusState"] as? Object, state["inputAllowed"] as? Bool == true,
          let pid = current["pid"] as? pid_t, try matches(current) else { throw Fault("permissions_or_context_changed") }
    func mouse(_ type:CGEventType,_ p:CGPoint) throws -> CGEvent {
        guard let e = CGEvent(mouseEventSource:nil,mouseType:type,mouseCursorPosition:p,mouseButton:.left)
            else { throw Fault("mouse_failed") }
        return e
    }
    switch c.op {
    case "key","text":
        guard state["typingAllowed"] as? Bool == true else { throw Fault("unsafe_text_target") }
        var code = 0
        if c.op == "key" {
            guard let k = c.code, (123...126).contains(k)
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
        let modifiers: CGEventFlags = [.maskControl,.maskAlternate,.maskCommand,.maskShift,.maskSecondaryFn]
        guard try matches(environment()), !IsSecureEventInputEnabled(),
              CGEventSource.flagsState(.combinedSessionState).intersection(modifiers).isEmpty
            else { throw Fault("focus_or_modifiers_changed") }
        down.flags = []
        up.flags = []
        down.postToPid(pid)
        up.postToPid(pid)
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
        try verifyPoint(p,pid)
        if end != p { try verifyPoint(end,pid) }
        guard try digest(environment()) == c.context else { throw Fault("focus_changed") }
        for event in events { event.postToPid(pid) }
    default: throw Fault("unknown_action")
    }
}

private func accessibility(_ c:Command) throws -> Object {
    let permissions: Object = ["accessibility":AXIsProcessTrusted(),
        "screenRecording":CGPreflightScreenCaptureAccess(),
        "inputMonitoring":CGPreflightListenEventAccess(),"postEvent":CGPreflightPostEventAccess(),
        "speechRecognition":SFSpeechRecognizer.authorizationStatus() == .authorized,
        "microphone":AVCaptureDevice.authorizationStatus(for:.audio) == .authorized]
    let missing = ["accessibility","screenRecording","inputMonitoring","postEvent"].filter { permissions[$0] as? Bool != true }
    let env: Object
    let trace = UUID().uuidString
    do { env = try environment(observe:c.op != "ax_preflight" && missing.isEmpty && c.scope != nil, scope:missing.isEmpty ? c.scope : nil) }
    catch { return ["ok":false,"status":"blocked","trace_id":trace,"error":(error as? Fault)?.reason ?? "inactive_or_locked","missing":missing,"permissions":permissions] }
    if !missing.isEmpty {
        return ["ok":false,"status":"blocked","trace_id":trace,"error":missing[0]+"_required","missing":missing,"permissions":permissions]
    }
    if c.op == "ax_preflight" { return ["ok":true,"trace_id":trace,"permissions":permissions] }
    guard let bundle = c.scope else { throw Fault("scope_required") }
    let target = try ScopedWindow(env,bundle)
    guard c.windowID == nil || c.windowID == target.id else { throw Fault("window_changed") }
    let app = AXUIElementCreateApplication(target.pid)
    AXUIElementSetMessagingTimeout(app,0.5)
    guard let node = element(app,"AXFocusedUIElement"),let rect = bounds(node),
          let role = attribute(node,"AXRole") as? String,
          let state = env["focusState"] as? Object else { throw Fault("unsafe_or_missing_focus") }
    let title = attribute(node,"AXTitle") as? String ?? ""
    let labels = ["AXTitle","AXSubrole","AXIdentifier","AXDescription","AXHelp","AXPlaceholderValue"]
        .compactMap{ attribute(node,$0) as? String }.joined(separator:" ")
    guard labels.range(of:"secure|pass(word|code)|secret|token|credential|credit|card|otp|pin|verification|login|sign.in|pay|buy|submit|delete|publish|send|account|transfer|confirm|upload|share|purchase|subscribe|remove|authorize|grant|allow|download",options:[.caseInsensitive,.regularExpression]) == nil else { throw Fault("sensitive_control") }
    let enabled = attribute(node,"AXEnabled") as? Bool == true
    var supported: CFArray?
    let actionStatus = AXUIElementCopyActionNames(node,&supported)
    let nativeActions = actionStatus == .success ? supported as? [String] ?? [] : []
    var actions = [String]()
    var raw = ""
    if enabled {
        actions.append("focus")
        if role == "AXButton" && !title.isEmpty && nativeActions.contains(kAXPressAction as String) { actions.append("press") }
        if ["AXRow","AXCell","AXRadioButton"].contains(role) { actions.append("select") }
        if state["typingAllowed"] as? Bool == true {
            guard let value = attribute(node,kAXValueAttribute as String) as? String else { throw Fault("ax_value_unavailable") }
            raw = value
            guard raw.utf8.count <= 8192 else { throw Fault("oversize_editor") }
            actions += ["type_text","set_value","key","move","click","drag","scroll"]
        }
        if role == "AXScrollArea" { actions.append("scroll") }
    }
    var visible = [Int]()
    if let value = attribute(node,"AXVisibleCharacterRange"),
       CFGetTypeID(value) == AXValueGetTypeID() {
        var range = CFRange()
        if AXValueGetValue(value as! AXValue,.cfRange,&range) {
            visible = [range.location,range.length]
        }
    }
    let record:Object = ["visible_range":visible,"node_id":"focused","role":role,"title":String(title.prefix(128)),
                         "enabled":enabled,"actions":actions,"frame":rect,"value":NSNull(),"value_hash":try digest(["value":raw]),"selection":state["selection"] as? [Int] ?? [],"native_actions":nativeActions.sorted()]
    let generation = try digest(["bundle":bundle,"window":target.id,"pid":target.pid])
    let signature = try digest(["focus":target.context,"node":record,"raw":raw,"labels":labels])
    guard try ScopedWindow(environment(scope:bundle),bundle).context == target.context,
          let current = element(app,"AXFocusedUIElement"), CFEqual(current,node)
        else { throw Fault("focus_changed") }
    if c.op == "ax_snapshot" {
        return ["ok":true,"app":bundle,"window":target.id,"nodes":[record],
                "root_generation":generation,"focus_fingerprint":signature,"tree_hash":state["tree_hash"] as! String]
    }
    let op = String(c.op.dropFirst(3))
    guard signature == c.context,actions.contains(op) else { throw Fault("stale_or_unsupported") }
    var result: AXError = .failure
    switch op {
    case "focus","select":
        let attr = op == "focus" ? "AXFocused":"AXSelected"
        result = AXUIElementSetAttributeValue(node, attr as CFString, kCFBooleanTrue)
    case "set_value","type_text":
        guard let text = c.text, !text.isEmpty, text.utf8.count<=4096,
              text.rangeOfCharacter(from:.controlCharacters) == nil else { throw Fault("invalid_text") }
        if op == "set_value" {
            result = AXUIElementSetAttributeValue(node,kAXValueAttribute as CFString,text as CFString)
        } else {
            var chunk = [UniChar]()
            func flush() throws {
                guard !chunk.isEmpty else { return }
                guard let down = CGEvent(keyboardEventSource:nil,virtualKey:0,keyDown:true),
                      let up = CGEvent(keyboardEventSource:nil,virtualKey:0,keyDown:false),
                      let current = element(app,"AXFocusedUIElement"),CFEqual(current,node),
                      let liveWindow = element(app,"AXFocusedWindow"),bounds(liveWindow)==[target.frame.minX,target.frame.minY,target.frame.width,target.frame.height],
                      NSWorkspace.shared.frontmostApplication?.processIdentifier==target.pid,
                      !IsSecureEventInputEnabled(), AXIsProcessTrusted(), CGPreflightPostEventAccess(),
                      CGEventSource.flagsState(.combinedSessionState).intersection([.maskControl,.maskAlternate,.maskCommand,.maskShift,.maskSecondaryFn]).isEmpty
                    else { throw Fault("focus_or_modifiers_changed") }
                let live = try environment(scope:bundle)
                let checked = try ScopedWindow(live,bundle)
                let freshLabels = ["AXTitle","AXSubrole","AXIdentifier","AXDescription","AXHelp","AXPlaceholderValue"]
                    .compactMap{ attribute(node,$0) as? String }.joined(separator:" ")
                guard checked.id == target.id, checked.pid == target.pid,
                      freshLabels == labels, attribute(node,"AXRole") as? String == role,
                      (live["focusState"] as? Object)?["typingAllowed"] as? Bool == true
                      else { throw Fault("unsafe_text_target") }
                for e in [down,up] {
                    e.flags = []
                    e.keyboardSetUnicodeString(stringLength:chunk.count,unicodeString:chunk)
                    e.postToPid(target.pid)
                }
                chunk.removeAll()
            }
            for scalar in text.unicodeScalars {
                if chunk.count + scalar.utf16.count > 20 { try flush() }
                chunk.append(contentsOf:scalar.utf16)
            }
            try flush()
            result = .success
        }
    case "press":
        result = AXUIElementPerformAction(node,kAXPressAction as CFString)
    case "move","click","scroll","drag":
        if op == "scroll" && c.x == nil && c.y == nil && role == "AXScrollArea" {
            guard let dy = c.dy, [-1,1].contains(dy) else { throw Fault("invalid_scroll") }
            result = AXUIElementPerformAction(node,(dy == 1 ? "AXScrollDownByPage":"AXScrollUpByPage") as CFString)
            break
        }
        guard role == "AXTextArea",let displays = env["displays"] as? [Object] else { throw Fault("unsafe_pointer") }
        let p = try point(c.x,c.y,displays)
        let end = op == "drag" ? try point(c.toX,c.toY,displays) : p
        let box = CGRect(x:rect[0],y:rect[1],width:rect[2],height:rect[3])
        for position in [p,end] {
            var hit: AXUIElement?
            guard box.contains(position),target.frame.contains(position),
                  AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(),Float(position.x),Float(position.y),&hit) == .success,
                  let hit,CFEqual(hit,node) else { throw Fault("pointer_target_uncertain") }
        }
        func mouse(_ type: CGEventType,_ pos: CGPoint) throws -> CGEvent {
            guard let event = CGEvent(mouseEventSource:nil,mouseType:type,mouseCursorPosition:pos,mouseButton:.left)
                else { throw Fault("mouse_failed") }
            return event
        }
        var events = [try mouse(.mouseMoved,p)]
        if op == "scroll" {
            guard let dy = c.dy,[-1,1].contains(dy),
                  let wheel = CGEvent(scrollWheelEvent2Source:nil,units:.line,wheelCount:1,wheel1:Int32(dy),wheel2:0,wheel3:0)
                else { throw Fault("invalid_scroll") }
            wheel.location = p
            events.append(wheel)
        } else if op != "move" {
            events.append(try mouse(.leftMouseDown,p))
            if op == "drag" { events.append(try mouse(.leftMouseDragged,end)) }
            events.append(try mouse(.leftMouseUp,end))
        }
        guard try ScopedWindow(environment(scope:bundle),bundle).context == target.context,
              !CGEventSource.buttonState(.combinedSessionState,button:.left),
              CGEventSource.flagsState(.combinedSessionState).intersection([.maskControl,.maskAlternate,.maskCommand,.maskShift,.maskSecondaryFn]).isEmpty
              else { throw Fault("pointer_context_changed") }
        for event in events { event.flags = []; event.postToPid(target.pid) }
        result = .success
    case "key":
        guard let code = c.code, (123...126).contains(code),
              let down = CGEvent(keyboardEventSource:nil,virtualKey:CGKeyCode(code),keyDown:true),
              let up = CGEvent(keyboardEventSource:nil,virtualKey:CGKeyCode(code),keyDown:false)
            else { throw Fault("invalid_key") }
        var flags = CGEventFlags()
        for m in c.modifiers ?? [] {
            switch m {
            case "shift":flags.insert(.maskShift)
            case "option":flags.insert(.maskAlternate)
            default:throw Fault("invalid_modifier")
            }
        }
        guard CGEventSource.flagsState(.combinedSessionState).intersection([.maskControl,.maskAlternate,.maskCommand,.maskShift,.maskSecondaryFn]).isEmpty else { throw Fault("physical_modifiers") }
        down.flags = flags
        up.flags = flags
        down.postToPid(target.pid)
        up.postToPid(target.pid)
        result = .success
    default: throw Fault("unsupported")
    }
    guard result == .success else { throw Fault("effect_uncertain") }
    return ["ok":true,"verification":"fresh_observation_required"]
}

@main struct Desktop {
    static func run() async throws -> Object {
        let input = FileHandle.standardInput.readData(ofLength:65537)
        guard input.count <= 65536 else { throw Fault("oversized") }
        let c = try JSONDecoder().decode(Command.self,from:input)
        if c.op.hasPrefix("ax_") {
            var data = try accessibility(c)
            if c.op == "ax_snapshot", c.capture == true, data["ok"] as? Bool == true,
               let scope = c.scope, let id = data["window"] as? CGWindowID {
                let shot = try await scopedObservation(scope,id,stream:c.stream == true)
                let after = try accessibility(c)
                guard let fingerprint = data["focus_fingerprint"] as? String,
                      after["focus_fingerprint"] as? String == fingerprint else { throw Fault("stale_capture") }
                data["screenshot_hash"] = shot["screenshot_hash"]
                data["ocr"] = shot["ocr"]
            }
            return data
        }
        guard ["observe","health","key","text","move","click","drag","scroll"].contains(c.op)
            else { throw Fault("unknown_action") }
        if let scope = c.scope {
            guard c.op == "observe", c.capture == false, !scope.isEmpty
                else { throw Fault("invalid_window_scope") }
            return try await scopedObservation(scope,c.windowID)
        }
        if !["observe","health"].contains(c.op) {
            guard c.capture != true else { throw Fault("use_separate_observe") }
            guard c.context != nil else { throw Fault("observation_required") }
            try act(c,try environment()["displays"] as! [Object])
            try await Task.sleep(for:.milliseconds(180))
        }
        var result = try environment(observe:c.op != "health")
        let context = try digest(result)
        if c.capture == true && c.op == "observe" {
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
        catch { print("{\"ok\":false,\"error\":\"\((error as? Fault)?.reason ?? (error as? WindowCaptureError)?.rawValue ?? "invalid_or_unavailable")\"}") }
    }
}
