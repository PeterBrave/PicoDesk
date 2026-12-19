// swiftc -O SkyStatus.swift -o SkyStatus
import Foundation
import AppKit
import CoreAudio

// "running" tracks the app itself. The helper can stay resident after the UI
// exits. Audio flags cover BOTH processes and are not a task or billing signal.
// Read only public, PID-scoped CoreAudio metadata. No taps or audio samples.
func getSkyStatus() -> [String: Any] {
    func processIDs(_ bundleID: String) -> [pid_t] {
        NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
            .filter { !$0.isTerminated && $0.processIdentifier > 0 }
            .map { $0.processIdentifier }.sorted()
    }
    let primary = processIDs("com.openai.sky.dive")
    let helpers = processIDs("com.openai.sky.dive.agent")
    var data: [String: Any] = [
        "running": !primary.isEmpty, "pid": primary.first.map { Int($0) as Any } ?? NSNull(),
        "input": NSNull(), "output": NSNull()
    ]
    guard #available(macOS 14.2, *) else { return data }

    func property(_ object: AudioObjectID, _ key: AudioObjectPropertySelector,
                  pid: pid_t? = nil) -> UInt32? {
        var address = AudioObjectPropertyAddress(mSelector: key,
                                                mScope: kAudioObjectPropertyScopeGlobal,
                                                mElement: kAudioObjectPropertyElementMain)
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        let status: OSStatus
        if var qualifier = pid {
            status = AudioObjectGetPropertyData(object, &address, UInt32(MemoryLayout<pid_t>.size),
                                                &qualifier, &size, &value)
        } else {
            status = AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value)
        }
        return status == noErr && size == MemoryLayout<UInt32>.size ? value : nil
    }
    let ids = (primary + helpers).map {
        property(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyTranslatePIDToProcessObject, pid: $0)
    }
    func active(_ key: AudioObjectPropertySelector) -> Any {
        var uncertain = false
        for id in ids {
            guard let object = id else { uncertain = true; continue }
            // The PID has no CoreAudio client. It is not using an audio stream.
            if object == kAudioObjectUnknown { continue }
            guard let bit = property(object, key) else { uncertain = true; continue }
            if bit != 0 { return true }
        }
        if uncertain { return NSNull() }
        return false
    }
    data["input"] = active(kAudioProcessPropertyIsRunningInput)
    data["output"] = active(kAudioProcessPropertyIsRunningOutput)
    return data
}

// Standalone command line entry. When integrating, only copy the function above.
let watchSky = CommandLine.arguments.contains("--watch")
repeat {
    let line = autoreleasepool { () -> Data in
        var bytes = (try? JSONSerialization.data(withJSONObject: getSkyStatus(), options: [.sortedKeys])) ?? Data("{}".utf8)
        bytes.append(10)
        return bytes
    }
    do { try FileHandle.standardOutput.write(contentsOf: line) } catch { break }
    if watchSky { RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.5)) }
} while watchSky
