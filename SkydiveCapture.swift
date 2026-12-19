// swiftc -parse-as-library SkydiveCapture.swift -o SkydiveCapture
// --list [--request] emits one JSON array. Streaming emits "J n\n" or "S n\n"
// followed by exactly n bytes of JPEG or UTF-8. Never capture a display.
import Foundation
import AppKit
import ScreenCaptureKit
import CoreGraphics
import Darwin

private struct WindowInfo: Encodable {
    // A title can contain private text. Keep it internal to candidate ranking.
    enum CodingKeys: String, CodingKey { case id, bundle, width, height, layer }
    let id: CGWindowID
    let title: String
    let app: String
    let bundle: String
    let width: Int
    let height: Int
    let layer: Int
}

private struct Candidate {
    let window: SCWindow
    let info: WindowInfo

    // A visible, reasonably wide floating panel is usually the response window.
    // Keep untitled panels as candidates. macOS does not guarantee a window title.
    var score: Int {
        var value = info.layer > 0 ? 10 : 0
        if info.bundle == "com.openai.sky.dive" { value += 4 }
        if (180...1500).contains(info.width) && info.height <= 1100 { value += 20 }
        if info.width >= 280 && info.height >= 60 { value += 6 }
        if info.title.localizedCaseInsensitiveContains("Skydive") { value += 2 }
        return value
    }
}

private let targetPaths = [
    "com.openai.sky.dive": "/Applications/ChatGPT.app/Contents/Resources/Skydive.app",
    "com.openai.sky.dive.agent": "/Applications/ChatGPT.app/Contents/Resources/Skydive.app/Contents/SharedSupport/SkydiveHelper.app"
]

private func write(_ data: Data, to handle: FileHandle = .standardOutput) {
    do { try handle.write(contentsOf: data) }
    catch { exit(0) } // The local bridge has closed its pipe.
}

private func packet(_ kind: String, _ payload: Data) {
    write(Data("\(kind) \(payload.count)\n".utf8))
    write(payload)
}

private func stop(_ text: String, list: Bool, code: Int32) -> Never {
    if list {
        write(Data("[]\n".utf8))
        write(Data((text + "\n").utf8), to: .standardError)
    } else {
        packet("S", Data(text.utf8))
    }
    exit(code)
}

private func windows() async throws -> [Candidate] {
    let shareable = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
    var result: [Candidate] = []
    for window in shareable.windows {
        guard window.isOnScreen, let owner = window.owningApplication,
              let expectedPath = targetPaths[owner.bundleIdentifier],
              let process = NSRunningApplication(processIdentifier: owner.processID),
              process.bundleIdentifier == owner.bundleIdentifier,
              let url = process.bundleURL,
              [expectedPath,expectedPath.replacingOccurrences(of: "/Applications/ChatGPT.app/Contents/Resources/",with: FileManager.default.homeDirectoryForCurrentUser.path + "/.codex/skydive/")].contains(where:{ url.resolvingSymlinksInPath().path == URL(fileURLWithPath: $0).resolvingSymlinksInPath().path })
        else { continue }
        let frame = window.frame
        guard frame.width >= 20, frame.height >= 16, frame.width <= 16384, frame.height <= 16384 else { continue }
        let title = String((window.title ?? "").prefix(96))
            .components(separatedBy: .controlCharacters).joined(separator: " ")
        let info = WindowInfo(id: window.windowID, title: title, app: owner.applicationName,
                              bundle: owner.bundleIdentifier, width: Int(frame.width.rounded()),
                              height: Int(frame.height.rounded()), layer: Int(window.windowLayer))
        result.append(Candidate(window: window, info: info))
    }
    return result.sorted { a, b in
        if a.score != b.score { return a.score > b.score }
        let aArea = a.info.width * a.info.height, bArea = b.info.width * b.info.height
        return aArea == bArea ? a.info.id < b.info.id : aArea > bArea
    }
}

// The answer bubbles live on Skydive's own transparent annotation surface.
// Only send the rectangle of visible ink. Ignore small isolated pointer shapes.
private func bubble(_ image: CGImage) -> CGImage? {
    let width=image.width,height=image.height
    guard let color=CGColorSpace(name:CGColorSpace.sRGB),
          let ctx=CGContext(data:nil,width:width,height:height,bitsPerComponent:8,bytesPerRow:width*4,space:color,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue),
          let ptr=ctx.data?.assumingMemoryBound(to:UInt8.self) else {return nil}
    ctx.clear(CGRect(x:0,y:0,width:width,height:height))
    ctx.draw(image,in:CGRect(x:0,y:0,width:width,height:height))
    // Independent replies can appear in opposite corners. Stack ink bands so that
    // the native panel does not scale a nearly empty full desktop to fit.
    var groups=[CGRect]()
    for y in stride(from:0,to:height,by:2) {
        var first=width,last=0,n=0
        for x in stride(from:0,to:width,by:2) {
            if ptr[(y*width+x)*4+3] > 95 { first=min(first,x);last=x;n+=1 }
        }
        if n<=25 { continue }
        let line=CGRect(x:first,y:y,width:last-first+2,height:2)
        if let previous=groups.last, line.minY-previous.maxY <= 7 {
            groups[groups.count-1]=previous.union(line)
        } else { groups.append(line) }
    }
    let screen=CGRect(x:0,y:0,width:width,height:height)
    let bands=groups.filter { $0.width>48 && $0.height>12 && !($0.width>screen.width*0.95 && $0.height>screen.height*0.95) }
        .map { $0.insetBy(dx:-7,dy:-6).intersection(screen).integral }
    guard !bands.isEmpty else { return nil }
    if bands.count==1 {return image.cropping(to:bands[0])}
    let outW=Int(bands.map(\.width).max() ?? 0)
    let outH=min(3072,bands.reduce(0){ $0+Int($1.height)+2 })
    guard let compact=CGContext(data:nil,width:outW,height:outH,bitsPerComponent:8,bytesPerRow:0,space:color,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue) else {return nil}
    compact.clear(CGRect(x:0,y:0,width:outW,height:outH))
    var yy=outH
    for rect in bands {
        yy-=Int(rect.height)
        if let part=image.cropping(to:rect) {
            compact.draw(part,in:CGRect(x:0,y:yy,width:Int(rect.width),height:Int(rect.height)))
        }
        yy-=2
    }
    return compact.makeImage()
}

private func jpeg(_ image: CGImage) -> Data? {
    autoreleasepool {
        // Composite transparent portions on an opaque, neutral backdrop.
        let width = image.width, height = image.height
        guard width > 0, height > 0, width <= 4096, height <= 4096,
              let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: nil, width: width, height: height,
                                     bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
                                     bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
        else { return nil }
        let rect = CGRect(x: 0, y: 0, width: width, height: height)
        context.setFillColor(CGColor(red: 0.085, green: 0.11, blue: 0.15, alpha: 1))
        context.fill(rect)
        context.draw(image, in: rect)
        guard let opaque = context.makeImage() else { return nil }
        return NSBitmapImageRep(cgImage: opaque)
            .representation(using: .jpeg, properties: [.compressionFactor: 0.88])
    }
}

private func frame(_ candidate: Candidate) async throws -> Data? {
    let filter = SCContentFilter(desktopIndependentWindow: candidate.window)
    let config = SCStreamConfiguration()
    let size = candidate.window.frame.size
    let scale = min(CGFloat(filter.pointPixelScale), 2560 / size.width, 2048 / size.height)
    config.width = max(1, Int((size.width * scale).rounded()))
    config.height = max(1, Int((size.height * scale).rounded()))
    config.showsCursor = false
    config.capturesAudio = false
    config.ignoreShadowsSingleWindow = true
    config.shouldBeOpaque = false
    // ScreenCaptureKit defaults to clear. Flatten the alpha channel in jpeg().
    let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
    guard let answer=bubble(image) else {return nil}
    return jpeg(answer)
}

@main
private struct SkydiveCapture {
    @MainActor static func main() async {
        guard getppid() > 1 else { return }
        _ = NSApplication.shared
        _ = NSApp.setActivationPolicy(.prohibited)
        _ = CGMainDisplayID()
        _ = NSScreen.screens
        var list = false, request = false
        var selected: CGWindowID?
        var args = CommandLine.arguments.dropFirst().makeIterator()
        while let arg = args.next() {
            switch arg {
            case "--list": list = true
            case "--request": request = true
            case "--window":
                guard let raw = args.next(), let id = CGWindowID(raw), id != 0, selected == nil
                else { stop("窗口编号无效", list: list, code: 64) }
                selected = id
            default: stop("不支持的参数", list: list, code: 64)
            }
        }
        let permissionMessage = "缺少屏幕录制权限。请在系统设置的隐私与安全性中允许屏幕录制，然后重新启动本地服务。"
        if !CGPreflightScreenCaptureAccess() && !(request && CGRequestScreenCaptureAccess()) {
            stop(permissionMessage, list: list, code: 77)
        }
        if list {
            do {
                let all = try await windows()
                write(try JSONEncoder().encode(all.map(\.info)))
                write(Data([10]))
            } catch {
                stop("无法读取 Skydive 窗口，请检查屏幕录制权限。", list: true, code: 69)
            }
            return
        }
        var lastNotice = ""
        func notify(_ message: String) {
            if message != lastNotice {
                packet("S", Data(message.utf8))
                lastNotice = message
            }
        }
        let clock = ContinuousClock()
        while !Task.isCancelled && getppid() > 1 {
            let tick = clock.now
            guard CGPreflightScreenCaptureAccess() else {
                stop(permissionMessage, list: false, code: 77)
            }
            var delay = Duration.milliseconds(333)
            do {
                // Revalidate ownership on every frame, even for an explicit --window.
                let available = try await windows()
                let current: Candidate?
                if let id = selected {
                    current = available.first { $0.info.id == id }
                } else {
                    current = available.first { $0.info.layer == 102 && $0.info.width >= 500 && $0.info.height >= 300 }
                }
                if let current {
                    if let data = try await frame(current) {
                        packet("J", data)
                        lastNotice = ""
                    } else {
                        notify("等待 Skydive 在 Mac 上显示文字回复。")
                        delay = .milliseconds(420)
                    }
                } else {
                    notify(selected == nil ? "等待 Skydive 窗口，请在 Mac 上打开并展开 Skydive。" :
                           "所选 Skydive 窗口已隐藏或关闭，请展开窗口或重新选择。")
                    delay = .milliseconds(800)
                }
            } catch {
                notify("暂时无法读取 Skydive 画面，请确认窗口可见并检查屏幕录制权限。")
                delay = .seconds(1)
            }
            try? await clock.sleep(until: tick.advanced(by: delay))
        }
    }
}
