// swiftc -O OrbGlyph.swift -o OrbGlyph
// Decimal byte count + LF + JPEG, repeated on stdin and stdout. No files or OCR.
// For already-cropped, light-on-dark text only. Reject uncertain inputs.
import Foundation
import CoreGraphics
import ImageIO
import Darwin

private let pageWidth = 780, pad = 6, maxHeight = 4096
private let usable = pageWidth - 2 * pad

private struct Band {
    var x0: Int, y0: Int, x1: Int, y1: Int
    var width: Int { x1 - x0 }
    var height: Int { y1 - y0 }
    var rect: CGRect { CGRect(x:x0,y:y0,width:width,height:height) }
    mutating func include(_ b: Band) {
        x0 = min(x0,b.x0); x1 = max(x1,b.x1)
        y0 = min(y0,b.y0); y1 = max(y1,b.y1)
    }
}

private struct Line {
    let band: Band
    let gaps: [(at:Int,width:Int)]
    let paragraph: Bool
}
private struct Piece {
    let source: Band
    let width, height, top: Int
}

private func layout(_ lines: [Line], ref: Int, scale: Double) -> ([Piece],Int) {
    var pieces = [Piece]()
    let maxWidth = max(1,Int(Double(usable)/scale))
    var top = pad
    for line in lines {
        let b = line.band
        var x = b.x0
        var j = 0
        while x < b.x1 {
            var next = b.x1, end = b.x1
            if b.x1-x > maxWidth {
                // Prefer word gaps, then the last ink-free gutter near the edge.
                // If the stroke run cannot be split, fit it intact on its own row.
                var best = -1, score = -1
                while j < line.gaps.count && line.gaps[j].at <= x { j += 1 }
                var k = j
                while k < line.gaps.count {
                    let gap = line.gaps[k]
                    if gap.at-x > maxWidth {
                        if best < 0 { best = k }
                        break
                    }
                    let spaceBonus = min(gap.width,ref/3)*5
                    let value = gap.at-x + spaceBonus
                    if value >= score { best=k; score=value }
                    k += 1
                }
                if best >= 0 {
                    let gap = line.gaps[best]
                    end = min(gap.at, gap.at-gap.width/2+1)
                    next = max(gap.at,gap.at+(gap.width+1)/2-1)
                    j = best + 1
                }
            }
            guard end>x, next>x else { return ([],0) }
            let src = Band(x0:x,y0:b.y0,x1:end,y1:b.y1)
            let factor = min(scale,Double(usable)/Double(src.width))
            let h = max(1,Int((Double(src.height)*factor).rounded()))
            let w = max(1,Int((Double(src.width)*factor).rounded()))
            if !pieces.isEmpty {
                let spacing = x==b.x0 && line.paragraph ? 0.61 : 0.31
                top += max(1,Int((spacing*Double(ref)*scale).rounded()))
            }
            pieces.append(Piece(source:src,width:w,height:h,top:top))
            top += h
            x = next
        }
    }
    return (pieces,top+pad)
}

private func render(_ bytes: Data) -> Data? {
    guard bytes.starts(with:[0xff,0xd8]),
          let input = CGImageSourceCreateWithData(bytes as CFData,nil),
          let props = CGImageSourceCopyPropertiesAtIndex(input,0,nil) as? [CFString:Any],
          let w=props[kCGImagePropertyPixelWidth] as? Int, let h=props[kCGImagePropertyPixelHeight] as? Int,
          (8...4096).contains(w), (8...4096).contains(h),
          let image=CGImageSourceCreateImageAtIndex(input,0,nil),
          let gray=CGColorSpace(name:CGColorSpace.genericGrayGamma2_2),
          let mono=CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:w,space:gray,
                             bitmapInfo:CGImageAlphaInfo.none.rawValue),
          let px=mono.data?.assumingMemoryBound(to:UInt8.self) else { return nil }
    mono.draw(image,in:CGRect(x:0,y:0,width:w,height:h))
    var hist=[Int](repeating:0,count:256)
    for i in 0..<(w*h) { hist[Int(px[i])] += 1 }
    var background=0, total=0
    for i in 0..<256 {
        total += hist[i]
        if total*2 >= w*h { background=i; break }
    }
    guard background < 112 else { return nil }
    let low = max(62,background+32), high = 232
    let threshold = UInt8(max(109,low+35))
    var bands=[Band]()
    var lit=0, solid=0
    for y in 0..<h {
        let offset=y*w
        var a=w,b=0
        for x in 0..<w {
            let light=px[offset+x]
            if light>=threshold {
                a=min(a,x); b=x+1; lit+=1
                if light >= 169 { solid+=1 }
            }
            // Image masks use zero for paint and 255 for the transparent substrate.
            px[offset+x]=UInt8(255 - max(0,min(255,(Int(light)-low)*255/(high-low))))
        }
        if a>=b {continue}
        let stripe=Band(x0:a,y0:y,x1:b,y1:y+1)
        if let last=bands.last, y-last.y1<=1 {bands[bands.count-1].include(stripe)}
        else { bands.append(stripe) }
    }
    guard solid>=5,lit>=10,lit*2 < w*h,!bands.isEmpty else {return nil}
    // Rejoin detached dots and diacritics, leaving genuine inter-line gaps.
    let coarse=bands.map(\.height).sorted()
    let span=coarse[(coarse.count-1)*3/4]
    var joined=[Band]()
    for b in bands {
        if let prev=joined.last, b.y0-prev.y1<=max(2,span/3),
           min(b.height,prev.height)<=max(3,span/2), b.y1-prev.y0<=max(11,span*2) {
            joined[joined.count-1].include(b)
        } else { joined.append(b) }
    }
    let heights=joined.map(\.height).sorted()
    let ref=heights[heights.count*2/3]
    guard ref >= 4,ref<=196, (heights.last ?? 0)<=256 else{return nil}
    let area=joined.reduce(0){$0+$1.width*$1.height}
    guard lit*100<area*78,lit*500>=area else {return nil}
    var lines=[Line]()
    for i in joined.indices {
        var band=joined[i]
        var occupied=[Bool](repeating:false,count:band.width)
        for y in band.y0..<band.y1 {
            let start=y*w+band.x0
            for j in occupied.indices where px[start+j]<205 { occupied[j]=true }
        }
        var gaps=[(at:Int,width:Int)](), j=0
        while j < occupied.count {
            if occupied[j] {j+=1;continue}
            let from=j
            while j<occupied.count && !occupied[j] {j+=1}
            if from>0 && j<occupied.count {
                gaps.append((band.x0+(from+j)/2,j-from))
            }
        }
        let paragraph=i>0 && band.y0-joined[i-1].y1>ref*2/3
        band.x0=max(0,band.x0-1);band.x1=min(w,band.x1+1)
        band.y0=max(0,band.y0-1);band.y1=min(h,band.y1+1)
        lines.append(Line(band:band,gaps:gaps,paragraph:paragraph))
    }
    var scale=min(6,39.0/Double(ref))
    var (pieces,height)=layout(lines,ref:ref,scale:scale)
    // Reflow the complete page at a smaller type size if necessary. No prefix truncation.
    for _ in 0..<12 where height>maxHeight {
        scale *= max(0.1,min(0.95,Double(maxHeight-2*pad)/Double(height)))
        (pieces,height)=layout(lines,ref:ref,scale:scale)
    }
    guard !pieces.isEmpty, height>0, height<=maxHeight,
          let data=CGDataProvider(dataInfo:nil,data:px,size:w*h,releaseData:{_,_,_ in}),
          let mask=CGImage(maskWidth:w,height:h,bitsPerComponent:8,bitsPerPixel:8,
                           bytesPerRow:w,provider:data,decode:nil,shouldInterpolate:true),
          let rgb=CGColorSpace(name:CGColorSpace.sRGB),
          let output=CGContext(data:nil,width:pageWidth,height:height,bitsPerComponent:8,
                               bytesPerRow:0,space:rgb,bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)
    else { return nil }
    defer { withExtendedLifetime(mono){} }
    output.interpolationQuality = .high
    output.setFillColor(red:245/255,green:247/255,blue:252/255,alpha:1)
    output.fill(CGRect(x:0,y:0,width:pageWidth,height:height))
    output.setFillColor(red:28/255,green:46/255,blue:71/255,alpha:1)
    for part in pieces {
        guard let ink=mask.cropping(to:part.source.rect) else {return nil}
        let tile=CGRect(x:pad,y:height-part.top-part.height,width:part.width,height:part.height)
        output.saveGState()
        output.clip(to:tile,mask:ink)
        output.fill(tile)
        output.restoreGState()
    }
    guard let result=output.makeImage() else {return nil}
    let jpeg=NSMutableData()
    guard let dest=CGImageDestinationCreateWithData(jpeg,"public.jpeg" as CFString,1,nil) else{return nil}
    CGImageDestinationAddImage(dest,result,[kCGImageDestinationLossyCompressionQuality:0.93] as CFDictionary)
    guard CGImageDestinationFinalize(dest) else{return nil}
    return jpeg as Data
}

private func receive() -> Data? {
    var size=0
    for i in 0...8 {
        let c=fgetc(stdin)
        if c==10 {
            guard i>0,size<=16*1024*1024 else{return nil}
            if size==0 {return Data()}
            var bytes=Data(count:size)
            let count=bytes.withUnsafeMutableBytes{fread($0.baseAddress,1,size,stdin)}
            return count==size ? bytes : nil
        }
        guard (48...57).contains(c) else {return nil}
        size=size*10+Int(c-48)
    }
    return nil
}
private func reply(_ bytes:Data) -> Bool {
    var packet=Data("\(bytes.count)\n".utf8)
    packet.append(bytes)
    return packet.withUnsafeBytes{fwrite($0.baseAddress,1,$0.count,stdout)==$0.count && fflush(stdout)==0}
}
signal(SIGPIPE,SIG_IGN)
while autoreleasepool(invoking:{
    guard let image=receive() else{return false}
    return reply(render(image) ?? Data())
}) {}
