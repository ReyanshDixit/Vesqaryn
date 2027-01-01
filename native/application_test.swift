@main struct ApplicationPolicyChecks {
    static func main() throws {
        for launcher in ["com.apple.Terminal","com.googlecode.iterm2"] {
            try checkApplication(launcher,preflight:true)
            do {
                try checkApplication(launcher,preflight:false)
                fatalError("Permission probe must not authorize launcher input")
            } catch let fault as Fault {
                precondition(fault.reason == "manual_application","Wrong launcher refusal")
            }
        }
        for probe in [false,true] {
            try checkApplication("com.apple.TextEdit",preflight:probe)
            do {
                try checkApplication("com.apple.SecurityAgent",preflight:probe)
                fatalError("Security dialog must remain protected")
            } catch let fault as Fault {
                precondition(fault.reason == "manual_application","Wrong security dialog refusal")
            }
        }
        print("Application policy passed for launchers, TextEdit and SecurityAgent")
    }
}
