// macOS 27. USB PCM on stdin only. The parent opens the pipe only after the user
// enables voice, checks start/confirm ordering and expiry, and stops us on mute.
// Build: xcrun swiftc -O -parse-as-library VoiceCommands.swift -o VoiceCommands
import Foundation
import Speech
import Darwin

private enum Event: String, CaseIterable {
    case start, confirm, stop, status
    static let phrases: [String: Event] = [
        "小花启动": .start, "确认启动": .confirm, "小花状态": .status,
        "小花退出": .stop, "小花关闭": .stop, "小花关机": .stop
    ]
    static func match(_ text: String) -> Event? {
        // Only a complete finalized utterance is eligible. No substring matching.
        guard text.utf8.count < 120 else { return nil }
        let term = text.filter { !$0.isWhitespace && !$0.isPunctuation }
        return phrases[term]
    }
}

// No transcripts, diagnostic strings from the OS, or input bytes leave this process.
private enum Failure: String, Error {
    case usage = "USAGE", missing = "NO_ZH_MODEL", prepare = "MODEL_UNAVAILABLE"
    case allocation = "LOCALE_UNAVAILABLE", limit = "LOCALE_LIMIT", format = "PCM_FORMAT"
    case input = "PCM_INPUT", malformed = "PCM_ODD_BYTE", engine = "ANALYSIS"
    case overflow = "BACKPRESSURE", selfTest = "SELF_TEST"

    // Keep system error messages and identifiers out of the wire protocol.
    static func classify(_ error: Error, fallback: Failure) -> Failure {
        if let known = error as? Failure { return known }
        guard let speech = error as? SFSpeechError else { return fallback }
        switch speech.code {
        case .assetLocaleNotAllocated, .cannotAllocateUnsupportedLocale: return .allocation
        case .tooManyAssetLocalesAllocated: return .limit
        case .noModel: return .missing
        case .unexpectedAudioFormat, .incompatibleAudioFormats: return .format
        default: return fallback
        }
    }
}
private func emit(_ line: String) {
    let data = Data((line + "\n").utf8)
    data.withUnsafeBytes { raw in
        guard Darwin.write(STDOUT_FILENO, raw.baseAddress!, raw.count) == raw.count else {
            Darwin._exit(2)
        }
    }
}
private func fail(_ failure: Failure) -> Never {
    emit("error:" + failure.rawValue)
    Darwin._exit(1)
}
private enum Backend: Sendable {
    case speech(SpeechTranscriber)
    case dictation(DictationTranscriber)
    var module: any LocaleDependentSpeechModule {
        switch self {
        case .speech(let m): return m
        case .dictation(let m): return m
        }
    }
    // Never request asset installation or fall back to a network recognizer.
    static func local() async throws -> (Backend, SpeechAnalyzer, AVAudioFormat) {
        let zh = Locale(identifier: "zh-CN")
        var candidates: [Backend] = []
        if SpeechTranscriber.isAvailable,
           let locale = await SpeechTranscriber.supportedLocale(equivalentTo: zh) {
            candidates.append(.speech(SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [.fastResults,.volatileResults], attributeOptions: [])))
        }
        if let locale = await DictationTranscriber.supportedLocale(equivalentTo: zh) {
            candidates.append(.dictation(DictationTranscriber(locale: locale, contentHints: [.shortForm],
              transcriptionOptions: [], reportingOptions: [.frequentFinalization], attributeOptions: [])))
        }
        var failure = Failure.missing
        // Local dictation finalizes short utterances sooner, with an explicit frequent-finalization option.
        for backend in candidates.reversed() {
            let module = backend.module
            let modules: [any SpeechModule] = [module]
            guard await AssetInventory.status(forModules: modules) == .installed else { continue }
            do {
                // Installed assets can belong to another app. Reserve the module's
                // own locales before preparing. A false return means already reserved.
                guard !module.selectedLocales.isEmpty else { throw Failure.allocation }
                for locale in module.selectedLocales {
                    _ = try await AssetInventory.reserve(locale: locale)
                }
            } catch {
                failure = Failure.classify(error, fallback: .allocation)
                continue
            }
            let formats = await module.availableCompatibleAudioFormats
            guard let format = formats.first(where: {
                $0.channelCount == 1 && $0.sampleRate == 16000 && $0.commonFormat == .pcmFormatInt16
            }) else { failure = .format; continue }
            let analyzer = SpeechAnalyzer(modules: modules,
              options: .init(priority: .userInitiated, modelRetention: .whileInUse))
            do {
                if case .dictation = backend {
                    let context = AnalysisContext()
                    context.contextualStrings[.general] = Array(Event.phrases.keys)
                    try await analyzer.setContext(context)
                }
                try await analyzer.prepareToAnalyze(in: format)
                return (backend, analyzer, format)
            } catch {
                failure = Failure.classify(error, fallback: .prepare)
                await analyzer.cancelAndFinishNow()
            }
        }
        throw failure
    }
    func consume() async {
        do {
            switch self {
            case .speech(let m):
                for try await r in m.results where r.isFinal {
                    if let command = Event.match(String(r.text.characters)) { emit(command.rawValue) }
                }
            case .dictation(let m):
                for try await r in m.results where r.isFinal {
                    if let command = Event.match(String(r.text.characters)) { emit(command.rawValue) }
                }
            }
        } catch { fail(Failure.classify(error, fallback: .engine)) }
    }
}

private func rms(_ samples: UnsafePointer<Int16>, count: Int) -> Double {
    guard count > 0 else { return 0 }
    var sum = 0.0
    for i in 0..<count {
        let sample = Double(samples[i]) / 32768.0
        sum += sample * sample
    }
    return min(1, sqrt(sum / Double(count)))
}

private func pumpPCM(_ format: AVAudioFormat, _ output: AsyncStream<AnalyzerInput>.Continuation) throws {
    // One 100 ms block per meter reading. read() may split a 16-bit sample.
    let block = 1600
    while true {
        guard let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(block)),
              let data = pcm.int16ChannelData?[0] else { throw Failure.input }
        var size = 0
        while size < 2 * block {
            let n = Darwin.read(STDIN_FILENO, UnsafeMutableRawPointer(data).advanced(by: size), block*2 - size)
            if n == 0 { break }
            if n < 0 {
                if errno == EINTR { continue }
                throw Failure.input
            }
            size += n
        }
        if size == 0 { return }
        if size % 2 != 0 { throw Failure.malformed }
        pcm.frameLength = AVAudioFrameCount(size/2)
        let energy = rms(data, count: size/2)
        switch output.yield(AnalyzerInput(buffer: pcm)) {
        case .enqueued:
            emit(String(format: "level:%.4f", locale: Locale(identifier: "en_US_POSIX"), energy))
        case .terminated: throw Failure.engine
        case .dropped: throw Failure.overflow
        @unknown default: throw Failure.engine
        }
        if size < block*2 { return }
    }
}

private func selfTest() throws {
    let tests: [(String,Event?)] = [
        ("小花启动。",.start), ("  小花，启 动！",.start), ("确认启动",.confirm),
        ("小花退出",.stop), ("小花关机",.stop), ("小花关闭",.stop), ("小花状态？",.status),
        ("",nil), ("启动",nil), ("小花",nil), ("确认",nil), ("小花启动确认启动",nil),
        ("请不要小花启动。",nil), ("取消确认启动",nil), ("小花启动了",nil),
        ("小花启动，别操作",nil), ("我说的不是确认启动",nil), ("小花汽动",nil),
        ("小花确认启动",nil), ("小花重启",nil), ("小花关闭浏览器",nil)
    ]
    for (sample, expected) in tests where Event.match(sample) != expected { throw Failure.selfTest }
    // Only synthetic error values. Do not query language assets or prepare a model.
    let errors: [(SFSpeechError.Code, Failure)] = [
        (.assetLocaleNotAllocated,.allocation), (.tooManyAssetLocalesAllocated,.limit),
        (.noModel,.missing), (.incompatibleAudioFormats,.format), (.moduleOutputFailed,.engine)
    ]
    for (code, expected) in errors {
        let error = NSError(domain: SFSpeechError.errorDomain, code: code.rawValue)
        guard Failure.classify(error, fallback: .engine) == expected else { throw Failure.selfTest }
    }
    guard rms([0,0], count: 2) == 0, rms([Int16.min],count: 1) == 1,
          rms([16384,-16384],count: 2) == 0.5 else { throw Failure.selfTest }
}

@main private struct VoiceCommands {
    static func main() async {
        do {
            let args = Array(CommandLine.arguments.dropFirst())
            if args == ["--self-test"] { try selfTest(); emit("ready"); return }
            guard args == ["--check"] || (args.isEmpty && isatty(STDIN_FILENO) == 0) else { throw Failure.usage }
            let (backend, analyzer, format) = try await Backend.local()
            if args == ["--check"] {
                await analyzer.cancelAndFinishNow()
                emit("ready")
                return
            }
            let (stream, output) = AsyncStream<AnalyzerInput>.makeStream(bufferingPolicy: .bufferingOldest(64))
            let results = Task.detached { await backend.consume() }
            try await analyzer.start(inputSequence: stream)
            emit("ready")
            try await Task.detached { try pumpPCM(format, output) }.value
            output.finish()
            try await analyzer.finalizeAndFinishThroughEndOfInput()
            await results.value
        } catch { fail(Failure.classify(error, fallback: .engine)) }
    }
}
