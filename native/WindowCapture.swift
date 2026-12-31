import Foundation
import ImageIO
import ScreenCaptureKit
import Vision
import CoreImage
import CryptoKit

enum WindowCaptureError: String, Error {
    case screen_recording_required, invalid_window, frame_timeout, stream_failed
    case stream_teardown_failed, capture_failed, pixel_conversion_failed, recognition_failed
}

struct WindowGeometry {
    let frame: CGRect
    let nativeScale: CGFloat
    let width: Int
    let height: Int

    init(frame: CGRect, nativeScale: CGFloat) throws {
        guard [frame.origin.x, frame.origin.y, frame.size.width, frame.size.height, nativeScale].allSatisfy({ $0.isFinite }),
              abs(frame.origin.x) <= 1_000_000, abs(frame.origin.y) <= 1_000_000,
              (1...8192).contains(frame.size.width), (1...8192).contains(frame.size.height),
              nativeScale > 0, nativeScale <= 8 else { throw WindowCaptureError.invalid_window }
        self.frame = frame
        self.nativeScale = nativeScale
        let scale = min(nativeScale, 2560 / max(frame.width,frame.height))
        width = max(1, Int((frame.width * scale).rounded()))
        height = max(1, Int((frame.height * scale).rounded()))
    }

    var metadata: [String:Any] {
        let points: [CGFloat] = [frame.minX,frame.minY,frame.width,frame.height]
        let ratios: [CGFloat] = [CGFloat(width)/frame.width, CGFloat(height)/frame.height]
        return ["logical_frame":points,"pixel_size":[width,height], "native_scale":nativeScale,
                "pixels_per_point":ratios]
    }

    func pixelPoint(_ global: CGPoint) -> CGPoint? {
        guard frame.contains(global) else { return nil }
        return CGPoint(x:(global.x-frame.minX) * CGFloat(width)/frame.width,
                       y:(global.y-frame.minY) * CGFloat(height)/frame.height)
    }

    func box(_ rect: CGRect, line: Int) -> [String:Any]? {
        guard [rect.origin.x, rect.origin.y, rect.size.width, rect.size.height].allSatisfy({ $0.isFinite }),
              rect.size.width > 0, rect.size.height > 0 else { return nil }
        let clipped = rect.intersection(CGRect(x:0,y:0,width:1,height:1))
        guard !clipped.isEmpty else { return nil }
        let x = clipped.minX, y = 1 - clipped.maxY
        let w = CGFloat(width), h = CGFloat(height)
        let pixels: [CGFloat] = [x*w,y*h,clipped.width*w,clipped.height*h]
        let points: [CGFloat] = [frame.minX + x*frame.width,frame.minY + y*frame.height,
                                 clipped.width*frame.width,clipped.height*frame.height]
        return ["line":line,"pixel_frame":pixels,"logical_frame":points]
    }
}

struct WindowCapture {
    let ocr: String
    let hash: String
    let geometry: [String:Any]
    let boxes: [[String:Any]]
    let png: String?

    static func encode(_ bitmap: CGContext, includePNG: Bool) throws -> String? {
        guard includePNG else { return nil }
        let data = NSMutableData()
        guard let pixels = bitmap.makeImage(),
              let writer = CGImageDestinationCreateWithData(data,"public.png" as CFString,1,nil)
              else { throw WindowCaptureError.pixel_conversion_failed }
        CGImageDestinationAddImage(writer,pixels,nil)
        guard CGImageDestinationFinalize(writer), data.length > 0, data.length <= 9 * 1024 * 1024
              else { throw WindowCaptureError.pixel_conversion_failed }
        return data.base64EncodedString()
    }
}

private final class CaptureGate<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var pending: CheckedContinuation<T,Error>?

    func complete(_ result: Result<T,Error>) {
        lock.lock()
        let waiter = pending
        pending = nil
        lock.unlock()
        waiter?.resume(with:result)
    }

    func wait(seconds: Double, _ start: () throws -> Void) async throws -> T {
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                lock.lock()
                pending = continuation
                lock.unlock()
                DispatchQueue.global().asyncAfter(deadline:.now()+seconds) { [weak self] in
                    self?.complete(.failure(WindowCaptureError.frame_timeout))
                }
                do {
                    try Task.checkCancellation()
                    try start()
                } catch {
                    complete(.failure(error))
                }
            }
        } onCancel: {
            self.complete(.failure(CancellationError()))
        }
    }
}

private final class SingleWindowOutput: NSObject, SCStreamOutput, SCStreamDelegate {
    let gate = CaptureGate<CGImage>()

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        gate.complete(.failure(WindowCaptureError.stream_failed))
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard type == .screen, sampleBuffer.isValid,
              let rows = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer,createIfNecessary:false)
                    as? [[SCStreamFrameInfo:Any]],
              let status = rows.first?[.status] as? Int,
              status == SCFrameStatus.complete.rawValue,
              let pixels = sampleBuffer.imageBuffer else { return }
        let input = CIImage(cvPixelBuffer:pixels)
        guard let image = CIContext().createCGImage(input,from:input.extent) else {
            return gate.complete(.failure(WindowCaptureError.pixel_conversion_failed))
        }
        gate.complete(.success(image))
    }
}

private func streamImage(_ filter: SCContentFilter, _ config: SCStreamConfiguration) async throws -> CGImage {
    let sink = SingleWindowOutput()
    let source = SCStream(filter:filter,configuration:config,delegate:sink)
    try source.addStreamOutput(sink,type:.screen,sampleHandlerQueue:DispatchQueue(label:"dev.vesqaryn.capture"))
    defer { try? source.removeStreamOutput(sink,type:.screen) }
    let frame: Result<CGImage,Error>
    do {
        frame = .success(try await sink.gate.wait(seconds:3) {
            source.startCapture { [gate = sink.gate] error in
                if error != nil { gate.complete(.failure(WindowCaptureError.stream_failed)) }
            }
        })
    } catch {
        frame = .failure(error)
    }
    let stopped = await Task.detached {
        let gate = CaptureGate<Bool>()
        return try? await gate.wait(seconds:2) {
            source.stopCapture { error in gate.complete(.success(error == nil)) }
        }
    }.value
    if case .success = frame, stopped != true { throw WindowCaptureError.stream_teardown_failed }
    return try frame.get()
}

func captureWindow(_ window: SCWindow, stream: Bool, includePNG: Bool = false) async throws -> WindowCapture {
    guard CGPreflightScreenCaptureAccess() else { throw WindowCaptureError.screen_recording_required }
    let frame = window.frame
    guard window.isOnScreen, window.owningApplication != nil, frame.width > 0, frame.height > 0,
          frame.width <= 8192, frame.height <= 8192 else { throw WindowCaptureError.invalid_window }
    let filter = SCContentFilter(desktopIndependentWindow:window)
    let geometry = try WindowGeometry(frame:frame, nativeScale:CGFloat(filter.pointPixelScale))
    let cfg = SCStreamConfiguration()
    cfg.showsCursor = false
    cfg.capturesAudio = false
    cfg.ignoreShadowsSingleWindow = true
    cfg.queueDepth = 3
    cfg.scalesToFit = true
    cfg.preservesAspectRatio = false
    if #available(macOS 14.2, *) { cfg.includeChildWindows = false }
    cfg.width = geometry.width
    cfg.height = geometry.height
    let image: CGImage
    if stream {
        image = try await streamImage(filter,cfg)
    } else {
        let gate = CaptureGate<CGImage>()
        image = try await gate.wait(seconds:3) {
            SCScreenshotManager.captureImage(contentFilter:filter,configuration:cfg) { image,error in
                guard let image, error == nil else { return gate.complete(.failure(WindowCaptureError.capture_failed)) }
                gate.complete(.success(image))
            }
        }
    }
    try Task.checkCancellation()
    let w = image.width, h = image.height
    guard CGPreflightScreenCaptureAccess() else { throw WindowCaptureError.screen_recording_required }
    guard w == geometry.width, h == geometry.height,
          let color = CGColorSpace(name:CGColorSpace.sRGB),
          let bitmap = CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:w*4,
                                 space:color,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue),
          let bytes = bitmap.data else { throw WindowCaptureError.pixel_conversion_failed }
    let rect = CGRect(x:0,y:0,width:w,height:h)
    bitmap.clear(rect)
    bitmap.draw(image,in:rect)
    var hasher = SHA256()
    hasher.update(data:Data("RGBA8-sRGB \(w)x\(h)\n".utf8))
    withExtendedLifetime(bitmap) { hasher.update(bufferPointer:UnsafeRawBufferPointer(start:bytes,count:w*h*4)) }
    let hash = hasher.finalize().map { String(format:"%02x",$0) }.joined()
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    do { try VNImageRequestHandler(cgImage:image).perform([request]) }
    catch { throw WindowCaptureError.recognition_failed }
    var text = ""
    var boxes = [[String:Any]]()
    for observation in (request.results ?? []).prefix(64) {
        guard let candidate = observation.topCandidates(1).first,
              let box = geometry.box(observation.boundingBox, line:boxes.count) else { continue }
        let line = candidate.string.components(separatedBy:.newlines).joined(separator:" ")
        guard !line.isEmpty else { continue }
        let available = 4096 - text.utf8.count - (text.isEmpty ? 0 : 1)
        guard available > 0 else { break }
        var utf8 = line.utf8.prefix(available)
        while String(bytes:utf8,encoding:.utf8) == nil { utf8 = utf8.dropLast() }
        guard !utf8.isEmpty else { break }
        if !text.isEmpty { text.append("\n") }
        text.append(String(decoding:utf8,as:UTF8.self))
        boxes.append(box)
        if utf8.count < line.utf8.count { break }
    }
    try Task.checkCancellation()
    guard CGPreflightScreenCaptureAccess() else { throw WindowCaptureError.screen_recording_required }
    return WindowCapture(ocr:text,hash:hash,geometry:geometry.metadata,boxes:boxes,
                         png:try WindowCapture.encode(bitmap,includePNG:includePNG))
}
