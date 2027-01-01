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
    var op: String
    var deadlineMs: Int64?
    var context: String?
    var capture: Bool?
    var includePNG: Bool?
    var stream: Bool?
    var modifiers: [String]?
    var scope: String?
    var windowID: CGWindowID?
    var x,y,toX,toY,dy,code: Int?
    var text: String?
}

private nonisolated(unsafe) var interrupted: sig_atomic_t = 0

private func ready(_ c: Command, _ pid: pid_t) throws {
    guard interrupted == 0, !Task.isCancelled else { throw Fault("cancelled") }
    if let deadline = c.deadlineMs, Int64(Date().timeIntervalSince1970 * 1000) >= deadline {
        throw Fault("expired_observation")
    }
    let flags: CGEventFlags = [.maskCommand,.maskAlternate,.maskControl,.maskShift,.maskSecondaryFn]
    guard AXIsProcessTrusted(), CGPreflightScreenCaptureAccess(), CGPreflightPostEventAccess(),
          CGPreflightListenEventAccess(), !IsSecureEventInputEnabled(),
          NSWorkspace.shared.frontmostApplication?.processIdentifier == pid,
          !CGEventSource.buttonState(.combinedSessionState,button:.left),
          !CGEventSource.buttonState(.combinedSessionState,button:.right),
          CGEventSource.flagsState(.combinedSessionState).intersection(flags).isEmpty
          else { throw Fault("input_takeover_or_revoked") }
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

private func safeName(_ title: String, role: String) -> String {
    guard ["AXButton","AXCheckBox","AXRadioButton","AXMenuButton","AXPopUpButton","AXTab"].contains(role),
          title.range(of:"^[A-Za-z ]{1,48}$", options:.regularExpression) != nil,
          ["open","save","save as","cancel","close","ok","find","next","previous","back","forward",
           "help","done","edit","search","replace","undo","redo","copy","paste","select all","new",
           "cut","zoom","minimize","bold","italic","underline","show details","hide details",
           "preferences","settings","clear","reset","continue","stop","pause","play","refresh"]
            .contains(title.lowercased()) else { return title.isEmpty ? "" : "[redacted]" }
    return title
}

private func checkedMetadata(_ item: AXUIElement, _ pid: pid_t) throws -> (String,[String]) {
    var owner: pid_t = 0
    guard AXUIElementGetPid(item,&owner) == .success, owner == pid else { throw Fault("ax_owner_changed") }
    func read(_ key: String) throws -> CFTypeRef? {
        var raw: CFTypeRef?
        switch AXUIElementCopyAttributeValue(item,key as CFString,&raw) {
        case .success: return raw
        case .attributeUnsupported,.noValue: return nil
        default: throw Fault("ax_tree_incomplete")
        }
    }
    guard let role = try read("AXRole") as? String,
          role.range(of:"^AX[A-Za-z]{1,64}$",options:.regularExpression) != nil else { throw Fault("ax_tree_unavailable") }
    guard !["AXSheet","AXDialog","AXAlert"].contains(role) else { throw Fault("manual_dialog") }
    if role == "AXWindow" {
        guard try read("AXSubrole") as? String == "AXStandardWindow",
              try read("AXModal") as? Bool != true else { throw Fault("manual_dialog") }
    }
    if let protected = try read("AXProtectedContent"), protected as? Bool != false { throw Fault("sensitive_control") }
    var labels = [String]()
    for key in ["AXSubrole","AXIdentifier","AXTitle","AXDescription","AXHelp","AXPlaceholderValue"] {
        let label = try read(key) as? String ?? ""
        guard label.utf8.count <= 2048 else { throw Fault("ax_label_limit") }
        guard (role+" "+label).range(of:#"secure|protected|password|passcode|passphrase|credential|secret|token|credit.?card|otp|\bpin\b|verification.?code|api.?key|bearer|nvapi-|sk-"#,
            options:[.regularExpression,.caseInsensitive]) == nil else { throw Fault("sensitive_control") }
        labels.append(label)
    }
    return (role,labels)
}

private func exactWindow(_ pid: pid_t, _ rect: [Double]) throws -> CGWindowID {
    guard rect.count == 4, let windows = CGWindowListCopyWindowInfo(
        [.optionOnScreenOnly,.excludeDesktopElements],kCGNullWindowID) as? [Object] else { throw Fault("window_unavailable") }
    let box = CGRect(x:rect[0],y:rect[1],width:rect[2],height:rect[3])
    let candidates = windows.compactMap { row -> CGWindowID? in
        guard row[kCGWindowOwnerPID as String] as? pid_t == pid,
              row[kCGWindowLayer as String] as? Int == 0,
              let info = row[kCGWindowBounds as String] as? Object,
              CGRect(dictionaryRepresentation:info as CFDictionary) == box else { return nil }
        return row[kCGWindowNumber as String] as? CGWindowID
    }
    guard candidates.count == 1, let number = candidates.first else { throw Fault("ambiguous_or_missing_window") }
    return number
}

private func semanticTree(_ window: AXUIElement, _ control: AXUIElement, _ pid: pid_t,
                          _ number: CGWindowID?) throws -> (hash:String, tree:[Object], focused:String) {
    var queue = [(window,"","0")]
    var rows = [Object]()
    var summaries = [Object]()
    var focusID = ""
    let start = ProcessInfo.processInfo.systemUptime
    while rows.count < queue.count {
        guard queue.count <= 256, ProcessInfo.processInfo.systemUptime - start < 2 else { throw Fault("ax_tree_limit") }
        let (item,parent,path) = queue[rows.count]
        let (role,labels) = try checkedMetadata(item,pid)
        if rows.count > 0 {
            guard role != "AXWindow" else { throw Fault("ax_window_changed") }
            if let other = element(item,"AXWindow"), !CFEqual(other,window) { throw Fault("ax_window_changed") }
        }
        let id = try digest(["pid":pid,"window":number ?? 0,"path":path,"role":role,"identifier":labels[1]])
        var children: CFTypeRef?
        let code = AXUIElementCopyAttributeValue(item,kAXChildrenAttribute as CFString,&children)
        guard code == .success || code == .attributeUnsupported || code == .noValue,
              code != .success || children is [AXUIElement] else { throw Fault("ax_tree_incomplete") }
        let nodes = children as? [AXUIElement] ?? []
        guard queue.count + nodes.count <= 256 else { throw Fault("ax_tree_limit") }
        for (i,child) in nodes.enumerated() { queue.append((child,id,path+"."+String(i))) }
        let focused = CFEqual(control,item)
        if focused {
            guard focusID.isEmpty else { throw Fault("ambiguous_focus") }
            focusID = id
        }
        let summary:Object = ["element_id":id,"parent_id":parent,"role":role,"title":safeName(labels[2],role:role),
                              "frame":bounds(item) ?? [],"focused":focused,
                              "enabled":attribute(item,"AXEnabled") as? Bool ?? false,
                              "selected":attribute(item,"AXSelected") as? Bool ?? false]
        summaries.append(summary)
        var row = summary
        row["labels"] = try digest(["labels":labels])
        rows.append(row)
    }
    guard !focusID.isEmpty else { throw Fault("ax_focus_missing") }
    if number != nil {
        for (i,entry) in queue.enumerated() where ["AXTextArea","AXStaticText","AXScrollBar"].contains(rows[i]["role"] as? String ?? "") {
            guard ProcessInfo.processInfo.systemUptime - start < 2, !IsSecureEventInputEnabled(),
                  NSWorkspace.shared.frontmostApplication?.processIdentifier == pid,
                  let current = element(AXUIElementCreateApplication(pid),"AXFocusedWindow"),CFEqual(current,window)
                else { throw Fault("unsafe_or_missing_focus") }
            let (role,labels) = try checkedMetadata(entry.0,pid)
            guard role == rows[i]["role"] as? String, try digest(["labels":labels]) == rows[i]["labels"] as? String
                else { throw Fault("ax_tree_changed") }
            if let v = attribute(entry.0,"AXValue") {
                let text = String(describing:v)
                guard text.utf8.count <= 65536 else { throw Fault("ax_value_limit") }
                rows[i]["value"] = try digest(["v":text])
            }
        }
    }
    return (try digest(["nodes":rows]),summaries,focusID)
}

private func focus(_ pid: pid_t, scoped: Bool, expected: CGWindowID?) throws -> Object {
    guard AXIsProcessTrusted(), !IsSecureEventInputEnabled() else { return [:] }
    let app = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app,0.5)
    guard let window = element(app,"AXFocusedWindow"),
          let control = element(app,"AXFocusedUIElement"),
          let owner = element(control,"AXWindow"), CFEqual(window,owner),
          let w = bounds(window), let b = bounds(control),
          let role = attribute(control,"AXRole") as? String else { return [:] }
    let number = scoped ? try exactWindow(pid,w) : nil
    guard expected == nil || number == expected else { throw Fault("window_changed") }
    let (_,labels) = try checkedMetadata(control,pid)
    let subrole = labels[0]
    let identifier = labels[1]
    let label = labels[2]
    let tree = try semanticTree(window,control,pid,number)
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
    let signature = try digest(["tree":tree.hash,"selection":selection,"window":w,"title":title,"windowID":windowID,
                                "bounds":b,"id":identifier,"label":label,"role":role,"subrole":subrole])
    let sensitive = [subrole,label,identifier].joined(separator:" ").range(
        of:"secure|password|secret|token|passcode|credential|credit.?card|otp",
        options:[.regularExpression,.caseInsensitive]) != nil
    let editable = role == "AXTextArea" || (role == "AXTextField" && subrole == "AXSearchField")
    return ["selection":selection,"tree_hash":tree.hash,"element_id":tree.focused,"tree":scoped ? tree.tree : [],"windowBounds":w,"focus":signature,"inputAllowed":!sensitive,
            "typingAllowed":!sensitive && editable && attribute(control,"AXEnabled") as? Bool == true]
}

func checkApplication(_ bundle:String?, preflight:Bool) throws {
    guard let bundle, !bundle.isEmpty,
          !["com.apple.SecurityAgent","com.apple.systempreferences","com.apple.AuthorizationHost",
            "com.apple.keychainaccess","com.apple.Passwords","com.apple.ScriptEditor2"].contains(bundle),
          preflight || !["com.apple.Terminal","com.googlecode.iterm2"].contains(bundle)
        else { throw Fault("manual_application") }
}

func environment(observe: Bool = true, scope: String? = nil, expected: CGWindowID? = nil, preflight: Bool = false) throws -> Object {
    let s = CGSessionCopyCurrentDictionary() as? Object
    guard s?[kCGSessionOnConsoleKey as String] as? Bool == true,
          s?[kCGSessionLoginDoneKey as String] as? Bool == true,
          s?["CGSSessionScreenIsLocked"] as? Bool != true,
          let app = NSWorkspace.shared.frontmostApplication,
          app.bundleIdentifier != "com.apple.loginwindow",
          let pointer = CGEvent(source:nil)?.location else { throw Fault("inactive_or_locked") }
    try checkApplication(app.bundleIdentifier,preflight:preflight && !observe && scope == nil && expected == nil)
    if let scope, app.bundleIdentifier != scope { throw Fault("wrong_application") }
    if observe && scope != nil && !CGPreflightScreenCaptureAccess() { throw Fault("screen_recording_required") }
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
    if preflight { return [:] }
    return ["focusState":observe ? try focus(app.processIdentifier,scoped:scope != nil,expected:expected) : Object(),"pid":app.processIdentifier, "app":app.bundleIdentifier ?? "unknown",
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
              let rect = focus["windowBounds"] as? [Double], rect.count == 4 else { throw Fault("unsafe_or_missing_focus") }
        let bounds = CGRect(x:rect[0],y:rect[1],width:rect[2],height:rect[3])
        id = try exactWindow(process,rect)
        pid = process
        frame = bounds
        var state = env
        state.removeValue(forKey:"pointer")
        state["windowID"] = id
        context = "window-\(process)-\(id)-" + (try digest(state))
    }
}

private func scopedObservation(_ bundle: String, _ expected: CGWindowID?, stream: Bool = false, includePNG: Bool = false) async throws -> Object {
    let env = try environment(scope:bundle,expected:expected)
    let target = try ScopedWindow(env,bundle)
    guard expected == nil || expected == target.id else { throw Fault("window_changed") }
    let content = try await SCShareableContent.excludingDesktopWindows(true,onScreenWindowsOnly:true)
    guard let window = content.windows.first(where: { $0.windowID == target.id }),
          window.owningApplication?.processID == target.pid,
          window.owningApplication?.bundleIdentifier == bundle, window.frame == target.frame,
          window.isOnScreen, window.frame.width <= 8192, window.frame.height <= 8192
        else { throw Fault("window_unavailable") }
    guard try ScopedWindow(environment(scope:bundle,expected:target.id),bundle).context == target.context else { throw Fault("changed_during_capture") }
    let capture = try await captureWindow(window,stream:stream,includePNG:includePNG)
    guard try ScopedWindow(environment(scope:bundle,expected:target.id),bundle).context == target.context else { throw Fault("changed_during_capture") }
    let focus = env["focusState"] as! Object
    let ops = focus["typingAllowed"] as? Bool == true ? ["text","key"] : []
    var observation:Object = ["ok":true,"screenRecording":true,"accessibility":true,"app":bundle,"bundle":bundle,"windowID":target.id,
            "pid":target.pid,"window_frame":focus["windowBounds"] as! [Double],"tree":focus["tree"] as! [Object],
            "context":target.context,"focusState":focus,"operations":ops,
            "capture_geometry":capture.geometry,"ocr_boxes":capture.boxes,
            "observed_at_ms":Int(Date().timeIntervalSince1970*1000),"observation_id":UUID().uuidString,
            "untrusted":true,"ocr":capture.ocr,"screenshot_hash":capture.hash]
    if let png = capture.png { observation["screens"] = [png] }
    return observation
}

func point(_ x:Int?, _ y:Int?, _ displays:[Object]) throws -> CGPoint {
    guard let x, let y else { throw Fault("missing_point") }
    let p = CGPoint(x:x,y:y)
    for d in displays {
        if let id = d["id"] as? UInt32, CGDisplayBounds(id).contains(p) { return p }
    }
    throw Fault("outside_displays")
}

private func act(_ c:Command) throws -> Object {
    guard let context = c.context, context.hasPrefix("window-"), ["text","key"].contains(c.op)
        else { throw Fault("scoped_observation_required") }
    let fields = context.split(separator:"-",maxSplits:3)
    guard fields.count == 4, let pid = pid_t(fields[1]), let window = CGWindowID(fields[2]),
          let app = NSWorkspace.shared.frontmostApplication, app.processIdentifier == pid,
          let bundle = app.bundleIdentifier, c.modifiers == nil, (c.text?.utf16.count ?? 0) <= 20
        else { throw Fault("permissions_or_context_changed") }
    var request = c
    request.scope = bundle
    request.windowID = window
    request.op = c.op == "text" ? "ax_type_text" : "ax_key"
    return try accessibility(request, windowContext:true)
}

private func accessibility(_ c:Command, windowContext: Bool = false) throws -> Object {
    let permissions: Object = ["accessibility":AXIsProcessTrusted(),
        "screenRecording":CGPreflightScreenCaptureAccess(),
        "inputMonitoring":CGPreflightListenEventAccess(),"postEvent":CGPreflightPostEventAccess(),
        "speechRecognition":SFSpeechRecognizer.authorizationStatus() == .authorized,
        "microphone":AVCaptureDevice.authorizationStatus(for:.audio) == .authorized]
    let missing = ["accessibility","screenRecording","inputMonitoring","postEvent"].filter { permissions[$0] as? Bool != true }
    let env: Object
    let trace = UUID().uuidString
    do {
        if c.op == "ax_preflight" {
            env = try environment(observe:false,preflight:true)
        } else {
            env = try environment(observe:missing.isEmpty && c.scope != nil,
                                  scope:missing.isEmpty ? c.scope : nil,expected:c.windowID)
        }
    }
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
    _ = try checkedMetadata(node,target.pid)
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
    let record:Object = ["visible_range":visible,"node_id":"focused","element_id":state["element_id"] as! String,"role":role,"title":safeName(title,role:role),
                         "enabled":enabled,"actions":actions,"frame":rect,"value":NSNull(),"value_hash":try digest(["value":raw]),"selection":state["selection"] as? [Int] ?? [],"native_actions":nativeActions.sorted()]
    let generation = try digest(["bundle":bundle,"window":target.id,"pid":target.pid])
    let signature = try digest(["focus":target.context,"node":record,"raw":raw,"labels":labels])
    guard try ScopedWindow(environment(scope:bundle,expected:target.id),bundle).context == target.context,
          let current = element(app,"AXFocusedUIElement"), CFEqual(current,node)
        else { throw Fault("focus_changed") }
    if c.op == "ax_snapshot" {
        return ["ok":true,"app":bundle,"window":target.id,"nodes":[record],"pid":target.pid,
                "window_frame":state["windowBounds"] as! [Double],"tree":state["tree"] as! [Object],
                "root_generation":generation,"focus_fingerprint":signature,"tree_hash":state["tree_hash"] as! String]
    }
    let op = String(c.op.dropFirst(3))
    guard (windowContext ? target.context : signature) == c.context,actions.contains(op) else { throw Fault("stale_or_unsupported") }
    let selection = state["selection"] as? [Int] ?? []
    var expected: String?
    var result: AXError = .failure
    try ready(c,target.pid)
    switch op {
    case "focus","select":
        let attr = op == "focus" ? "AXFocused":"AXSelected"
        result = AXUIElementSetAttributeValue(node, attr as CFString, kCFBooleanTrue)
    case "set_value","type_text":
        guard let text = c.text, !text.isEmpty, text.utf8.count<=4096,
              text.rangeOfCharacter(from:.controlCharacters) == nil else { throw Fault("invalid_text") }
        if op == "set_value" {
            expected = text
            result = AXUIElementSetAttributeValue(node,kAXValueAttribute as CFString,text as CFString)
            break
        }
        guard selection.count == 2, selection[0] >= 0, selection[0] <= raw.utf16.count,
              selection[1] >= 0, selection[1] <= raw.utf16.count - selection[0],
              let span = Range(NSRange(location:selection[0],length:selection[1]),in:raw)
            else { throw Fault("selection_unavailable") }
        expected = raw.replacingCharacters(in:span,with:text)
        guard let expected, expected.utf8.count <= 8192 else { throw Fault("oversize_editor") }
        var writable = DarwinBoolean(false)
        let availability = AXUIElementIsAttributeSettable(node,kAXSelectedTextAttribute as CFString,&writable)
        guard availability == .success || availability == .attributeUnsupported
            else { throw Fault("selection_unavailable") }
        if availability == .success && writable.boolValue {
            try ready(c,target.pid)
            result = AXUIElementSetAttributeValue(node,kAXSelectedTextAttribute as CFString,text as CFString)
        } else {
            var chunk = [UniChar]()
            var inserted = ""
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
                let live = try environment(scope:bundle,expected:target.id)
                let checked = try ScopedWindow(live,bundle)
                let freshLabels = ["AXTitle","AXSubrole","AXIdentifier","AXDescription","AXHelp","AXPlaceholderValue"]
                    .compactMap{ attribute(node,$0) as? String }.joined(separator:" ")
                guard checked.id == target.id, checked.pid == target.pid,
                      freshLabels == labels, attribute(node,"AXRole") as? String == role,
                      (live["focusState"] as? Object)?["typingAllowed"] as? Bool == true
                      else { throw Fault("unsafe_text_target") }
                let partial = inserted.isEmpty ? raw : raw.replacingCharacters(in:span,with:inserted)
                let caret = inserted.isEmpty ? selection : [selection[0]+inserted.utf16.count,0]
                guard (live["focusState"] as? Object)?["selection"] as? [Int] == caret,
                      attribute(node,"AXValue") as? String == partial,
                      !inserted.isEmpty || checked.context == target.context
                    else { throw Fault("focus_changed") }
                try ready(c,target.pid)
                for e in [down,up] {
                    e.flags = []
                    e.keyboardSetUnicodeString(stringLength:chunk.count,unicodeString:chunk)
                    e.postToPid(target.pid)
                }
                inserted += String(decoding:chunk,as:UTF16.self)
                chunk.removeAll()
                if inserted != expected { Thread.sleep(forTimeInterval:0.05) }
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
        guard try ScopedWindow(environment(scope:bundle,expected:target.id),bundle).context == target.context,
              !CGEventSource.buttonState(.combinedSessionState,button:.left),
              CGEventSource.flagsState(.combinedSessionState).intersection([.maskControl,.maskAlternate,.maskCommand,.maskShift,.maskSecondaryFn]).isEmpty
              else { throw Fault("pointer_context_changed") }
        try ready(c,target.pid)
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
        guard try ScopedWindow(environment(scope:bundle,expected:target.id),bundle).context == target.context
            else { throw Fault("focus_changed") }
        try ready(c,target.pid)
        down.flags = flags
        up.flags = flags
        down.postToPid(target.pid)
        up.postToPid(target.pid)
        result = .success
    default: throw Fault("unsupported")
    }
    guard result == .success else { throw Fault("effect_uncertain") }
    Thread.sleep(forTimeInterval:0.18)
    var read = c
    read.op = "ax_snapshot"
    read.windowID = target.id
    guard interrupted == 0,
          let refreshed = try? accessibility(read),
          refreshed["root_generation"] as? String == generation,
          let fresh = (refreshed["nodes"] as? [Object])?.first,
          let current = element(app,"AXFocusedUIElement"), CFEqual(current,node),
          let after = fresh["selection"] as? [Int],
          let visibleAfter = fresh["visible_range"] as? [Int],
          let fingerprint = refreshed["focus_fingerprint"] as? String
        else { throw Fault("effect_uncertain") }
    let unchanged = fresh["value_hash"] as? String == record["value_hash"] as? String
    let verified: Bool
    switch op {
    case "type_text","set_value":
        guard let expected else { throw Fault("effect_uncertain") }
        verified = fresh["value_hash"] as? String == (try digest(["value":expected]))
    case "key":
        verified = unchanged && selection.count == 2 && after.count == 2 && after != selection &&
            ((c.modifiers ?? []).contains("shift") || after[1] == 0)
    case "drag","click":
        verified = unchanged && after.count == 2 && selection != after &&
            (op == "drag" ? after[1] > 0 : after[1] == 0)
    case "scroll":
        verified = unchanged && visible.count == 2 && visibleAfter.count == 2 && visibleAfter[0] != visible[0]
    case "move":
        verified = CGEvent(source:nil)?.location == CGPoint(x:c.x ?? 0,y:c.y ?? 0)
    case "focus": verified = attribute(node,"AXFocused") as? Bool == true
    case "select": verified = attribute(node,"AXSelected") as? Bool == true
    default: verified = false
    }
    guard verified else { throw Fault("effect_uncertain") }
    return ["ok":true,"verification":"observed","before":signature,"after":fingerprint,
            "root_generation":generation,"app":bundle,"window":target.id]
}

#if !APPLICATION_POLICY_TEST
@main
#endif
struct Desktop {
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
                data["capture_geometry"] = shot["capture_geometry"]
                data["ocr_boxes"] = shot["ocr_boxes"]
            }
            return data
        }
        guard ["observe","health","key","text","move","click","drag","scroll"].contains(c.op)
            else { throw Fault("unknown_action") }
        if let scope = c.scope {
            guard c.op == "observe", c.capture == false, !scope.isEmpty
                else { throw Fault("invalid_window_scope") }
            return try await scopedObservation(scope,c.windowID,includePNG:c.includePNG == true)
        }
        if c.capture == true && c.op == "observe" { throw Fault("scope_required") }
        if !["observe","health"].contains(c.op) {
            guard c.capture != true else { throw Fault("use_separate_observe") }
            guard c.context != nil else { throw Fault("observation_required") }
            return try act(c)
        }
        var result = try environment(observe:c.op != "health")
        let context = try digest(result)
        result["ok"] = true
        result["context"] = context
        result["observation"] = UUID().uuidString
        return result
    }
    static func main() async {
        signal(SIGTERM) { _ in interrupted = 1 }
        signal(SIGINT) { _ in interrupted = 1 }
        do { print(String(decoding:try JSONSerialization.data(withJSONObject:try await run()),as:UTF8.self)) }
        catch { print("{\"ok\":false,\"error\":\"\((error as? Fault)?.reason ?? (error as? WindowCaptureError)?.rawValue ?? "invalid_or_unavailable")\"}") }
    }
}
