import CoreGraphics
import CoreText
import Foundation
import ImageIO
import Vision
import ApplicationServices

print("permission-probe", CGPreflightScreenCaptureAccess(), AXIsProcessTrusted())

// Test-generated pixels only, independent of WindowServer.
let args = CommandLine.arguments
let ctx = CGContext(data:nil, width:1100, height:180, bitsPerComponent:8,bytesPerRow:0,
                 space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
ctx.setFillColor(gray:1,alpha:1)
ctx.fill(CGRect(x:0,y:0,width:1100,height:180))
ctx.setFillColor(gray:0,alpha:1)
ctx.textPosition = CGPoint(x:50,y:55)
let text = NSAttributedString(string:args[1],attributes:[
    NSAttributedString.Key(kCTFontAttributeName as String):CTFontCreateWithName("Helvetica" as CFString,68,nil)])
CTLineDraw(CTLineCreateWithAttributedString(text),ctx)
let image = ctx.makeImage()!
let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath:args[2]) as CFURL,"public.png" as CFString,1,nil)!
CGImageDestinationAddImage(dest,image,nil)
precondition(CGImageDestinationFinalize(dest),"Synthetic fixture must be saved before recognition")
let recognition = VNRecognizeTextRequest()
recognition.recognitionLevel = .accurate
recognition.usesLanguageCorrection = false
do {
    try VNImageRequestHandler(cgImage:image).perform([recognition])
    print((recognition.results ?? []).compactMap{$0.topCandidates(1).first?.string}.joined(separator:" "))
} catch {
    print("vision_unavailable", (error as NSError).domain, (error as NSError).code)
    exit(2)
}
