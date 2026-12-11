import Foundation
import Vision
import AppKit

struct Detection: Codable {
    let frame: String
    let text: String
    let confidence: Float
    let x: Double
    let y: Double
    let width: Double
    let height: Double
}

let encoder = JSONEncoder()

for path in CommandLine.arguments.dropFirst() {
    guard let image = NSImage(contentsOfFile: path),
          let data = image.tiffRepresentation,
          let bitmap = NSBitmapImageRep(data: data),
          let cgImage = bitmap.cgImage else {
        continue
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    let handler = VNImageRequestHandler(cgImage: cgImage)
    do {
        try handler.perform([request])
    } catch {
        FileHandle.standardError.write(
            Data("vision_error\t\(path)\n".utf8)
        )
        continue
    }
    for observation in request.results ?? [] {
        guard let candidate = observation.topCandidates(1).first else {
            continue
        }
        let box = observation.boundingBox
        let row = Detection(
            frame: path,
            text: candidate.string,
            confidence: candidate.confidence,
            x: box.minX,
            y: box.minY,
            width: box.width,
            height: box.height
        )
        if let encoded = try? encoder.encode(row) {
            print(String(data: encoded, encoding: .utf8) ?? "")
        }
    }
}
