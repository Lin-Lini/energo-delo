// Local Apple Vision adapter. Coordinates are pixels with a top-left origin.
import Foundation
import Vision
import ImageIO

guard CommandLine.arguments.count == 2 else {
    fatalError("Usage: vision_ocr image.png")
}
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
    fatalError("Cannot read image")
}
let request = VNRecognizeTextRequest()
request.revision = VNRecognizeTextRequestRevision3
request.recognitionLevel = .accurate
request.recognitionLanguages = ["ru-RU", "en-US"]
request.usesLanguageCorrection = true
let supported = try request.supportedRecognitionLanguages()
guard supported.contains("ru-RU") else { fatalError("Russian unavailable") }
try VNImageRequestHandler(cgImage: image).perform([request])
let lines: [[String: Any]] = (request.results ?? []).compactMap { observation in
    guard let candidate = observation.topCandidates(1).first else { return nil }
    let box = observation.boundingBox
    return [
        "text": candidate.string,
        "confidence": candidate.confidence,
        "bbox_pixels": [box.minX * Double(image.width),
                        (1 - box.maxY) * Double(image.height),
                        box.maxX * Double(image.width),
                        (1 - box.minY) * Double(image.height)]
    ]
}
let output: [String: Any] = ["lines": lines, "revision": request.revision,
                           "supported_languages": supported]
let data = try JSONSerialization.data(withJSONObject: output, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
