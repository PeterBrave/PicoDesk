import AppKit
import ApplicationServices
import Foundation
import Security

// Invoked for one explicit, allowlisted action. Never types, changes focus by
// coordinate or answers a billing dialog. Report the verified result separately.
let identifier = "com.openai.sky.dive"
let targets = [
    FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".codex/skydive/Skydive.app"),
    URL(fileURLWithPath:"/Applications/ChatGPT.app/Contents/Resources/Skydive.app")
].map { $0.resolvingSymlinksInPath().standardizedFileURL }
func valid(_ url:URL) -> Bool {
    guard targets.contains(where: { $0.path == url.resolvingSymlinksInPath().standardizedFileURL.path }),
          Bundle(url:url)?.bundleIdentifier == identifier else {return false}
    let rule = "anchor apple generic and identifier \"com.openai.sky.dive\" and certificate leaf[subject.OU] = \"2DC432GLL2\""
    var requirement:SecRequirement?
    var code:SecStaticCode?
    return SecRequirementCreateWithString(rule as CFString,[],&requirement) == errSecSuccess &&
        SecStaticCodeCreateWithPath(url as CFURL,[],&code) == errSecSuccess &&
        code != nil && SecStaticCodeCheckValidity(code!,[],requirement) == errSecSuccess
}
func current()->NSRunningApplication?{
    NSRunningApplication.runningApplications(withBundleIdentifier:identifier).first { !$0.isTerminated && $0.bundleURL.map(valid) == true }
}
func read(_ node: AXUIElement,_ attribute: String) -> AnyObject? {
    var val:CFTypeRef?
    guard AXUIElementCopyAttributeValue(node,attribute as CFString,&val) == .success else{return nil}
    return val
}
func text(_ node:AXUIElement, _ attr:String)->String { read(node,attr) as? String ?? "" }
func children(_ obj:AXUIElement)->[AXUIElement] { read(obj,kAXChildrenAttribute) as? [AXUIElement] ?? [] }
func containsWarning(_ node:AXUIElement,_ depth:Int=0)->Bool {
    if depth>7{return false}
    let role=text(node,kAXRoleAttribute)
    if ["AXTextField","AXTextArea","AXWebArea","AXSecureTextField"].contains(role){return false}
    if ["AXSheet","AXAlert"].contains(role){return true}
    let phrase = (text(node,kAXTitleAttribute)+" "+text(node,kAXDescriptionAttribute)+" "+(role=="AXStaticText" ? text(node,kAXValueAttribute) : "")).lowercased()
    if ["continue using","resume with","use credits","usage limit","out of credits","buy credits","quota","continue task","额度","积分","继续使用","购买","达到上限"].contains(where:phrase.contains){ return true }
    return children(node).contains{containsWarning($0,depth+1)}
}
func voiceItem(_ app:NSRunningApplication, execute:Bool)->String {
    guard AXIsProcessTrusted() else{return "needsAccess"}
    let root=AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(root,0.6)
    let wins=read(root,kAXWindowsAttribute) as? [AXUIElement] ?? []
    if wins.contains(where:{containsWarning($0)}) {return "review"}
    guard let raw=read(root,kAXMenuBarAttribute),CFGetTypeID(raw)==AXUIElementGetTypeID() else{return "wait"}
    let bar=raw as! AXUIElement
    let groups=children(bar).filter{["Session","会话"].contains(text($0,kAXTitleAttribute))}
    guard groups.count==1,let menu=children(groups[0]).first else{return "wait"}
    let items=children(menu)
    let start=items.filter{["Start Voice","开始语音","启动语音"].contains(text($0,kAXTitleAttribute))}
    if items.contains(where:{["Mute","Mute Microphone","Stop Voice","静音","停止语音"].contains(text($0,kAXTitleAttribute))}){return "already"}
    guard start.count==1,read(start[0],kAXEnabledAttribute) as? Bool == true else{return "wait"}
    if !execute{return "available"}
    guard !app.isTerminated,app.bundleIdentifier==identifier,read(start[0],kAXEnabledAttribute) as? Bool == true,
          ["Start Voice","开始语音","启动语音"].contains(text(start[0],kAXTitleAttribute)) else{return "review"}
    return AXUIElementPerformAction(start[0],kAXPressAction as CFString) == .success ? "requested" : "blocked"
}
func wait(_ interval:Double) {RunLoop.current.run(until:Date().addingTimeInterval(interval))}
func action(_ option:String)->String{
    if option=="--ask" {
        let key=kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        return AXIsProcessTrustedWithOptions([key:true] as CFDictionary) ? "trusted":"needsAccess"
    }
    if option=="--access"{return AXIsProcessTrusted() ? "trusted":"needsAccess"}
    if option=="--probe"{
        if let live=current(){return voiceItem(live,execute:false)}
        return targets.contains(where:valid) ? "installed":"missing"
    }
    if option=="--quit"{
        guard let app=current() else{return "absent"}
        if !app.terminate(){return "blocked"}
        for _ in 0..<24 {if app.isTerminated{return "exited"};wait(0.1)}
        return "review"
    }
    guard option=="--listen" || option=="--launch" else{return "invalid"}
    guard let url=targets.first(where:valid) else{return "missing"}
    if current()==nil {
        if !NSRunningApplication.runningApplications(withBundleIdentifier:identifier).isEmpty{return "review"}
        let c=NSWorkspace.OpenConfiguration()
        c.createsNewApplicationInstance=false
        c.activates=true
        var done=false
        NSWorkspace.shared.openApplication(at:url,configuration:c){_,_ in done=true}
        for _ in 0..<40{if done{break};wait(0.1)}
        if current()==nil{return "launchFailed"}
    }
    if option=="--launch"{return "opened"}
    if !AXIsProcessTrusted(){return "needsAccess"}
    for _ in 0..<30{
        guard let app=current() else{return "launchFailed"}
        if controlState(app)["state"] as? String == "on"{return "already"}
        let result=voiceItem(app,execute:true)
        if result != "wait" {return result}
        wait(0.15)
    }
    return "review"
}
_ = NSApplication.shared
// Inspect ONLY non-editable Skydive controls. Never read the instruction field,
// a text area, a web view, another application, or a prompt in the reply layer.
func controlState(_ live:NSRunningApplication)->[String:Any] {
    var result:[String:Any] = ["pid":Int(live.processIdentifier),"trusted":AXIsProcessTrusted(),"state":"unknown","title":""]
    if !AXIsProcessTrusted(){return result}
    let root=AXUIElementCreateApplication(live.processIdentifier)
    AXUIElementSetMessagingTimeout(root,.init(0.33))
    let wins=read(root,kAXWindowsAttribute) as? [AXUIElement] ?? []
    var state="unknown",hadStop=false,task=""
    var maybeMute=false
    func visit(_ node:AXUIElement,depth:Int) {
        if depth>7{return}
        let role=text(node,kAXRoleAttribute)
        if ["AXTextArea","AXTextField","AXSecureTextField","AXWebArea","AXScrollArea","AXSheet","AXAlert"].contains(role){return}
        if role=="AXButton" {
            let desc=text(node,kAXDescriptionAttribute)
            let title=text(node,kAXTitleAttribute)
            let value=text(node,kAXValueAttribute)
            let terms=[desc,title].map{$0.lowercased()}
            if terms.contains(where:{["stop skydive","停止 skydive","停止任务"].contains($0)}) {hadStop=true}
            if terms.contains(where:{["mute microphone","mute","麦克风静音","将麦克风静音","静音麦克风","静音"].contains($0)}) || ["listening","正在聆听","正在听","聆听中"].contains(value.lowercased()) {state="on"}
            if terms.contains(where:{["unmute microphone","unmute","取消静音","取消麦克风静音","解除静音"].contains($0)}) || ["muted","已静音"].contains(value.lowercased()) {maybeMute=true}
            if state=="unknown" && terms.contains(where:{["speak to skydive","与 skydive 交谈","与 skydive 对话","向 skydive 说话"].contains($0)}) {state="idle"}
            return
        }
        if role=="AXStaticText" && hadStop && task.isEmpty {
            let t=text(node,kAXValueAttribute).trimmingCharacters(in:.whitespacesAndNewlines)
            let excluded=["talk or type","control computer","listening","muted","stop","stop skydive","skydive","正在聆听","控制电脑","说话或输入"]
            if !t.isEmpty && t.count<=72 && !excluded.contains(t.lowercased()) && t.rangeOfCharacter(from:.controlCharacters)==nil {
                task=t
            }
        }
        if role=="AXStaticText"{return}
        for child in children(node).prefix(26){visit(child,depth:depth+1)}
    }
    for w in wins where text(w,kAXTitleAttribute)=="Skydive Launcher" {visit(w,depth:0)}
    if maybeMute && state != "on" {state="muted"}
    result["state"]=state
    result["title"]=task
    return result
}
func streamState(_ path:String) {
    var info=stat()
    guard lstat(path,&info)==0,(info.st_mode & S_IFMT)==S_IFIFO,
          info.st_uid==getuid(),info.st_mode & 0o077==0 else{return}
    let fd=open(path,O_WRONLY|O_NONBLOCK|O_NOFOLLOW)
    if fd<0{return}
    defer{close(fd)}
    signal(SIGPIPE,SIG_IGN)
    var cached:NSRunningApplication?
    while true {
        let sent=autoreleasepool { () -> Bool in
            if cached?.isTerminated != false {cached=current()}
            let event:[String:Any]
            if let app=cached{event=controlState(app)}
            else{ event=["state":"off","pid":0,"trusted":AXIsProcessTrusted(),"title":""] }
            guard var data=try? JSONSerialization.data(withJSONObject:event) else{return false}
            data.append(10)
            return data.withUnsafeBytes{b in Darwin.write(fd,b.baseAddress!,b.count)==b.count}
        }
        if !sent {break}
        wait(0.38)
    }
}
if let arg=CommandLine.arguments.firstIndex(of:"--track"),CommandLine.arguments.count==arg+2 {
    streamState(CommandLine.arguments[arg+1])
    exit(0)
}

let option=CommandLine.arguments.last ?? ""
print(action(option));fflush(stdout)
