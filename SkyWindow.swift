// swiftc -parse-as-library -O SkyWindow.swift -o SkyWindow
// A single-window, image-only pipe. PNG packets: "P <byte count>\n" + bytes.
// "C 0\n" clears the last image. Clear on EOF too. Never request permission.
import AppKit
import CoreGraphics
import CoreMedia
import CoreVideo
import Darwin
import ImageIO
import ScreenCaptureKit

private let skyID = "com.openai.sky.dive"
private let skyName = "Skydive Launcher"
private let allowed = [
    URL(fileURLWithPath: "/Applications/ChatGPT.app/Contents/Resources/Skydive.app"),
    FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".codex/skydive/Skydive.app")
].map { $0.resolvingSymlinksInPath().path }

private func authentic(_ app: NSRunningApplication) -> Bool {
    guard !app.isTerminated, app.bundleIdentifier == skyID, let url = app.bundleURL else { return false }
    return allowed.contains(url.resolvingSymlinksInPath().path)
}

private struct Source {
    let window: SCWindow
    let app: NSRunningApplication

    // A desktop-independent window stream can outlive a hidden window.
    // Ask for this exact window's metadata again before accepting each frame.
    func visible() -> Bool {
        guard !app.isTerminated, CGPreflightScreenCaptureAccess(),
              let records = CGWindowListCopyWindowInfo(.optionIncludingWindow, window.windowID) as? [[String: Any]],
              let record = records.first, records.count == 1,
              record[kCGWindowNumber as String] as? CGWindowID == window.windowID,
              record[kCGWindowOwnerPID as String] as? pid_t == app.processIdentifier,
              record[kCGWindowLayer as String] as? Int == 104,
              record[kCGWindowName as String] as? String == skyName,
              record[kCGWindowIsOnscreen as String] as? Bool == true,
              let alpha = record[kCGWindowAlpha as String] as? Double, alpha > 0
        else { return false }
        return true
    }

    static func find() async -> Source? {
        let apps = NSRunningApplication.runningApplications(withBundleIdentifier: skyID).filter(authentic)
        guard !apps.isEmpty, CGPreflightScreenCaptureAccess(),
              let listing = try? await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
        else { return nil }
        for window in listing.windows {
            guard let owner = window.owningApplication, owner.bundleIdentifier == skyID,
                  let app = apps.first(where: { $0.processIdentifier == owner.processID && !$0.isTerminated }),
                  window.isOnScreen, window.windowLayer == 104, window.title == skyName,
                  (32...1100).contains(window.frame.width), (18...680).contains(window.frame.height)
            else { continue }
            let match = Source(window: window, app: app)
            if match.visible() { return match }
        }
        return nil
    }
}

// The transparent SCK surface is premultiplied BGRA. Find the tight bounding
// box of the launcher, leaving two pixels for antialiasing. Never flatten it.
private func png(_ buffer: CVPixelBuffer) -> Data? {
    guard CVPixelBufferGetPixelFormatType(buffer) == kCVPixelFormatType_32BGRA,
          CVPixelBufferLockBaseAddress(buffer, .readOnly) == kCVReturnSuccess else { return nil }
    defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
    let w = CVPixelBufferGetWidth(buffer), h = CVPixelBufferGetHeight(buffer)
    let stride = CVPixelBufferGetBytesPerRow(buffer)
    guard w > 0, h > 0, w <= 2200, h <= 1360, stride >= 4 * w,
          let base = CVPixelBufferGetBaseAddress(buffer) else { return nil }
    let pixel = base.assumingMemoryBound(to: UInt8.self)
    var x0 = w, x1 = -1, y0 = h, y1 = -1
    for y in 0..<h {
        let a = pixel.advanced(by: y * stride + 3)
        var l = 0, r = w - 1
        while l < w && a[l * 4] < 64 { l += 1 }
        if l == w { continue }
        while r > l && a[r * 4] < 64 { r -= 1 }
        x0 = min(x0, l); x1 = max(x1, r)
        y0 = min(y0, y); y1 = y
    }
    guard x1 - x0 > 8, y1 - y0 > 8 else { return nil }
    x0 = max(x0 - 2, 0); x1 = min(x1 + 2, w - 1)
    y0 = max(y0 - 2, 0); y1 = min(y1 + 2, h - 1)
    let width = x1 - x0 + 1, height = y1 - y0 + 1
    let bits = CGBitmapInfo.byteOrder32Little.union(CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedFirst.rawValue))
    let start = base.advanced(by: y0 * stride + x0 * 4)
    // The data provider is consumed synchronously while the pixel buffer is locked.
    guard let provider = CGDataProvider(dataInfo: nil, data: start, size: stride * (height - 1) + width * 4,
                                        releaseData: { _, _, _ in }),
          let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
          let image = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32,
                              bytesPerRow: stride, space: colorSpace, bitmapInfo: bits, provider: provider,
                              decode: nil, shouldInterpolate: false, intent: .defaultIntent)
    else { return nil }
    let blob = NSMutableData()
    guard let dest = CGImageDestinationCreateWithData(blob, "public.png" as CFString, 1, nil) else { return nil }
    CGImageDestinationAddImage(dest, image, nil)
    guard CGImageDestinationFinalize(dest), blob.length > 0 else { return nil }
    return blob as Data
}

@MainActor private final class Mirror: NSObject, @preconcurrency SCStreamOutput, SCStreamDelegate {
    private var stream: SCStream?
    private var source: Source?
    private var shown = false
    private var stopping = false

    private func send(_ payload: Data?) {
        guard shown || payload != nil else { return }
        do {
            if let payload {
                try FileHandle.standardOutput.write(contentsOf: Data("P \(payload.count)\n".utf8))
                try FileHandle.standardOutput.write(contentsOf: payload)
            } else {
                try FileHandle.standardOutput.write(contentsOf: Data("C 0\n".utf8))
            }
            shown = payload != nil
        } catch { exit(0) }
    }

    func stream(_ sender: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sender === stream, !stopping else { return }
        guard let source, source.visible() else { disconnect(); return }
        guard sample.isValid,
              let records = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                  as? [[SCStreamFrameInfo: Any]],
              let raw = records.first?[.status] as? Int, let status = SCFrameStatus(rawValue: raw)
        else { return }
        if status == .idle || status == .started { return }
        guard status == .complete, let pixels = sample.imageBuffer else { send(nil); return }
        autoreleasepool { send(png(pixels)) }
    }

    nonisolated func stream(_ sender: SCStream, didStopWithError error: Error) {
        Task { @MainActor in if sender === self.stream { self.disconnect() } }
    }

    private func disconnect() {
        let old = stream
        stream = nil
        source = nil
        send(nil)
        old?.stopCapture(completionHandler: nil)
    }

    func stop() {
        stopping = true
        disconnect()
    }

    func run() async {
        while !stopping && getppid() > 1 && CGPreflightScreenCaptureAccess() {
            if let source {
                if !source.visible() || !authentic(source.app) { disconnect() }
            } else if let match = await Source.find(), !stopping, match.visible() {
                let filter = SCContentFilter(desktopIndependentWindow: match.window)
                let cfg = SCStreamConfiguration()
                let scale = min(2, max(1, CGFloat(filter.pointPixelScale)))
                cfg.width = Int((match.window.frame.width * scale).rounded(.up))
                cfg.height = Int((match.window.frame.height * scale).rounded(.up))
                cfg.pixelFormat = kCVPixelFormatType_32BGRA
                cfg.backgroundColor = CGColor.clear
                cfg.shouldBeOpaque = false
                cfg.ignoreShadowsSingleWindow = true
                cfg.includeChildWindows = false
                cfg.showsCursor = false
                cfg.capturesAudio = false
                cfg.captureMicrophone = false
                cfg.preservesAspectRatio = true
                cfg.scalesToFit = false
                cfg.queueDepth = 3
                cfg.minimumFrameInterval = CMTime(value: 1, timescale: 10)
                let s = SCStream(filter: filter, configuration: cfg, delegate: self)
                stream = s
                source = match
                do {
                    try s.addStreamOutput(self,type:.screen,sampleHandlerQueue:.main)
                    try await s.startCapture()
                } catch { disconnect() }
            }
            try? await Task.sleep(for: .milliseconds(stream == nil ? 600 : 250))
        }
        stop()
    }
}

@main private struct SkyWindow {
    @MainActor static func main() async {
        guard getppid() > 1, CGPreflightScreenCaptureAccess() else { return }
        _ = NSApplication.shared
        _ = NSApp.setActivationPolicy(.prohibited)
        _ = CGMainDisplayID()
        _ = NSScreen.screens
        signal(SIGPIPE,SIG_IGN)
        let mirror = Mirror()
        let signals = [SIGINT, SIGTERM].map { number in
            signal(number,SIG_IGN)
            let src = DispatchSource.makeSignalSource(signal: number,queue:.main)
            src.setEventHandler { mirror.stop() }
            src.resume()
            return src
        }
        await mirror.run()
        withExtendedLifetime(signals) {}
    }
}
