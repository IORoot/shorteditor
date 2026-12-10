// Classifies one image with Apple's built-in Vision classifier and prints every label as JSON:
//   [{"identifier": "sports_car", "confidence": 0.93}, ...]
// Usage: classify <image file>. Everything runs on this Mac; nothing is sent anywhere.
// The app compiles this file on first use (see apple_vision.py). Exit code 2 is a wrong call, 1 is a picture that could not be classified.
import Foundation
import Vision

func fail(_ message: String, code: Int32) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(code)
}

guard CommandLine.arguments.count == 2 else { fail("usage: classify <image file>", code: 2) }
let url = URL(fileURLWithPath: CommandLine.arguments[1])

do {
    let request = VNClassifyImageRequest()
    try VNImageRequestHandler(url: url, options: [:]).perform([request])
    let labels = (request.results ?? []).map { ["identifier": $0.identifier, "confidence": Double($0.confidence)] as [String: Any] }
    let data = try JSONSerialization.data(withJSONObject: labels)
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write("\n".data(using: .utf8)!)
} catch {
    fail("could not classify \(url.path): \(error.localizedDescription)", code: 1)
}
