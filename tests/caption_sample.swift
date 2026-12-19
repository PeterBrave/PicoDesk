import AppKit
import CoreText
import Foundation
let width=1060,height=244
let lines = [
 "在头显里打开一个空间模型，把绿色的树放到桌子上。",
 "选中树顶的星星，向右移动一点，再让它发出暖白色的光。",
 "这段字幕显示在小花上方。沿着文字拖动，可以连续阅读。",
 "房间里有三扇窗户。最后一行也要清晰，不能突然跳到第一页。"
]
let ctx=CGContext(data:nil,width:width,height:height,bitsPerComponent:8,bytesPerRow:0,space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)!
ctx.setFillColor(red:0.09,green:0.1,blue:0.12,alpha:1)
ctx.fill(CGRect(x:0,y:0,width:width,height:height))
let font=CTFontCreateWithName("PingFangSC-Regular" as CFString, 30,nil)
for (i,line) in lines.enumerated(){
 let a=NSAttributedString(string:line,attributes:[.font:font,.foregroundColor:NSColor.white])
 ctx.textPosition=CGPoint(x:22,y:192-i*52)
 CTLineDraw(CTLineCreateWithAttributedString(a),ctx)
}
let img=NSBitmapImageRep(cgImage:ctx.makeImage()!)
try! img.representation(using:.jpeg,properties:[.compressionFactor:0.9])!.write(to:URL(fileURLWithPath:CommandLine.arguments[1]))
