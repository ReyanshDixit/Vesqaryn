import Foundation
import CoreGraphics

@main struct GeometryChecks {
    static func main() throws {
        let frame = CGRect(x:-1440,y:-300,width:800,height:600)
        let retina = try WindowGeometry(frame:frame,nativeScale:2)
        precondition(retina.width == 1600 && retina.height == 1200, "Retina capture must use window scale")
        precondition(retina.pixelPoint(CGPoint(x:-1240,y:-150)) == CGPoint(x:400,y:300),
                     "Global negative origins must translate to window-local pixels")
        precondition(retina.pixelPoint(CGPoint(x:-640,y:-150)) == nil,
                     "Adjacent display points outside the window must be refused")
        let normal = try WindowGeometry(frame:frame,nativeScale:1)
        precondition(normal.width == 800 && normal.height == 600, "Non-Retina capture must not upscale")
        let region = CGRect(x:0.25,y:0.5,width:0.5,height:0.25)
        let box = retina.box(region,line:0)
        precondition(box?["pixel_frame"] as? [CGFloat] == [400,300,800,300],
                     "Vision lower-left coordinates must flip to top-left image pixels")
        precondition(box?["logical_frame"] as? [CGFloat] == [-1240,-150,400,150],
                     "Mapped OCR must use global logical points")
        let clipped = retina.box(CGRect(x:-0.25,y:0.75,width:0.5,height:0.5),line:1)
        precondition(clipped?["pixel_frame"] as? [CGFloat] == [0,0,400,300],
                     "Partly clipped boxes must stay inside selected pixels")
        precondition(retina.box(CGRect(x:2,y:0,width:1,height:1),line:2) == nil,
                     "Foreign OCR boxes must be rejected")
        let wide = try WindowGeometry(frame:CGRect(x:-800,y:400,width:3840,height:2160),nativeScale:2)
        precondition(wide.width == 2560 && wide.height == 1440, "Large capture must honor pixel budget")
        precondition(wide.pixelPoint(CGPoint(x:1120,y:1480)) == CGPoint(x:1280,y:720),
                     "Downsampled mapping must use delivered dimensions")
        precondition((try? WindowGeometry(frame:frame,nativeScale:.nan)) == nil,
                     "Invalid native scale must fail closed")
        precondition((try? WindowGeometry(frame:.zero,nativeScale:1)) == nil,
                     "Missing window must never map")
        precondition(JSONSerialization.isValidJSONObject(retina.metadata), "Geometry must serialize")
        guard let bitmap = CGContext(data:nil,width:4,height:4,bitsPerComponent:8,bytesPerRow:16,
                                     space:CGColorSpaceCreateDeviceRGB(),
                                     bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue) else {
            fatalError("Requires synthetic RGBA context")
        }
        bitmap.clear(CGRect(x:0,y:0,width:4,height:4))
        let withheld = try WindowCapture.encode(bitmap,includePNG:false)
        let requested = try WindowCapture.encode(bitmap,includePNG:true)
        precondition(withheld == nil, "PNG must never leave the helper without opt-in")
        precondition(requested?.hasPrefix("iVBORw0KGgo") == true, "Opt-in must produce a PNG")
        print("Window geometry and PNG checks passed (synthetic coordinates and pixels only)")
    }
}
