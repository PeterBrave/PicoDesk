// swiftc -O OrbText.swift -o OrbText
// stdin: decimal byte count + LF + one JPEG; stdout: same framing, UTF-8.
// The bridge supplies already-cropped images. No capture, storage or networking.
import Foundation
import Darwin
import ImageIO
import Vision

private struct Piece {
    let box: CGRect
    let text: String
}

private struct Row {
    var box: CGRect
    var pieces: [Piece]
}

private func ideographic(_ ch: Character) -> Bool {
    guard let value = ch.unicodeScalars.first?.value else { return false }
    switch value {
    case 0x2e80...0x312f, 0x31a0...0x31ff, 0x3400...0x9fff, 0xf900...0xfaff,
         0xff01...0xff60, 0x20000...0x323af: return true
    default: return false
    }
}

private func joiner(_ lhs: String, _ rhs: String) -> String {
    guard let l = lhs.last, let r = rhs.first else { return "" }
    if ideographic(l) || ideographic(r) || "([{/“‘-".contains(l) || ",.;:!?)]}/”’".contains(r) { return "" }
    return " "
}

private func readRows(_ fragments: [Piece]) -> String {
    var rows: [Row] = []
    // Vision's original y axis points up. Boxes have already been mapped to
    // pixel units with the origin at the top left for reading order.
    for p in fragments.sorted(by: { $0.box.midY < $1.box.midY }) {
        if let row = rows.last, abs(p.box.midY - row.box.midY) <= max(p.box.height, row.box.height) * 0.40 {
            rows[rows.count - 1].pieces.append(p)
            rows[rows.count - 1].box = row.box.union(p.box)
        } else {
            rows.append(Row(box: p.box, pieces: [p]))
        }
    }
    var result = ""
    var previous: CGRect?
    for row in rows {
        var text = ""
        for p in row.pieces.sorted(by: { $0.box.minX < $1.box.minX }) {
            text += joiner(text, p.text) + p.text
        }
        if let box = previous {
            let size = max(box.height, row.box.height)
            let gap = row.box.minY - box.maxY
            let indent = row.box.minX - box.minX
            let list = text.range(of: #"^(?:[-*•·▪▸▶✓]|[0-9]{1,3}[.、)）])\s*"#, options: .regularExpression) != nil
            let stop = result.last.map { "。？！：…!?:.".contains($0) } ?? false
            if gap > size * 0.90 || (abs(indent) > size * 1.6 && gap > size * 0.50) {
                result += "\n\n"
            } else if list || stop || indent > size * 1.0 {
                result += "\n"
            } else {
                result += joiner(result, text)
            }
        }
        result += text
        previous = row.box
    }
    return result
}

private func recognize(_ bytes: Data) -> String {
    guard bytes.starts(with: [0xff, 0xd8]),
          let source = CGImageSourceCreateWithData(bytes as CFData, nil),
          let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
          let width = properties[kCGImagePropertyPixelWidth] as? Int,
          let height = properties[kCGImagePropertyPixelHeight] as? Int,
          (8...4096).contains(width), (8...4096).contains(height)
    else { return "" }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
    request.usesLanguageCorrection = true
    request.customWords = ["PICO", "Skydive", "ChatGPT", "Codex"]
    request.minimumTextHeight = min(0.02, 7 / Float(height))
    do {
        try VNImageRequestHandler(data: bytes, options: [:]).perform([request])
    } catch {
        return ""
    }
    let pieces = (request.results ?? []).compactMap { item -> Piece? in
        guard let candidate = item.topCandidates(1).first else { return nil }
        let text = candidate.string.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        let box = item.boundingBox
        return Piece(box: CGRect(x: box.minX * CGFloat(width), y: (1 - box.maxY) * CGFloat(height),
                                 width: box.width * CGFloat(width), height: box.height * CGFloat(height)), text: text)
    }
    return readRows(pieces)
}

// Keep the header and payload on the same buffered stream. A server may split
// either across writes, or send multiple frames in a single write.
private func receive() -> Data? {
    var size = 0
    for i in 0...8 {
        let c = fgetc(stdin)
        if c == 10 {
            guard i > 0, size <= 16 * 1024 * 1024 else { return nil }
            if size == 0 { return Data() }
            var data = Data(count: size)
            let read = data.withUnsafeMutableBytes { raw in
                fread(raw.baseAddress, 1, size, stdin)
            }
            return read == size ? data : nil
        }
        guard (48...57).contains(c) else { return nil }
        size = size * 10 + Int(c - 48)
    }
    return nil
}

private func reply(_ text: String) -> Bool {
    let payload = Data(text.utf8)
    var out = Data("\(payload.count)\n".utf8)
    out.append(payload)
    return out.withUnsafeBytes { raw in
        fwrite(raw.baseAddress, 1, raw.count, stdout) == raw.count && fflush(stdout) == 0
    }
}

signal(SIGPIPE, SIG_IGN)
while autoreleasepool(invoking: {
    guard let bytes = receive() else { return false }
    return reply(recognize(bytes))
}) {}
