import Foundation
import ScreenCaptureKit
import Vision
import CoreImage
import CryptoKit

enum WindowCaptureError: String, Error {
    case screen_recording_required, invalid_window, frame_timeout, stream_failed
    case stream_teardown_failed, capture_failed, pixel_conversion_failed, recognition_failed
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

func captureWindow(_ window: SCWindow, stream: Bool) async throws -> (ocr: String, hash: String) {
    guard CGPreflightScreenCaptureAccess() else { throw WindowCaptureError.screen_recording_required }
    let frame = window.frame
    guard window.isOnScreen, window.owningApplication != nil, frame.width > 0, frame.height > 0,
          frame.width <= 8192, frame.height <= 8192 else { throw WindowCaptureError.invalid_window }
    let filter = SCContentFilter(desktopIndependentWindow:window)
    let cfg = SCStreamConfiguration()
    cfg.showsCursor = false
    cfg.capturesAudio = false
    cfg.ignoreShadowsSingleWindow = true
    cfg.queueDepth = 3
    let scale = min(2.0,2560.0/max(frame.width,frame.height))
    cfg.width = max(1,Int(frame.width*scale))
    cfg.height = max(1,Int(frame.height*scale))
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
    guard w > 0, h > 0, w <= 4096, h <= 4096,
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
    for observation in request.results ?? [] {
        guard let line = observation.topCandidates(1).first?.string else { continue }
        if !text.isEmpty { text.append("\n") }
        text.append(line)
        if text.utf8.count >= 4096 { break }
    }
    var utf8 = text.utf8.prefix(4096)
    while String(bytes:utf8,encoding:.utf8) == nil { utf8 = utf8.dropLast() }
    return (String(decoding:utf8,as:UTF8.self),hash)
}
