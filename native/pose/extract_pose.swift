// Extract Apple Vision body pose from a video, one JSON line per sampled frame.
//
//     swiftc -O native/pose/extract_pose.swift -o artifacts/bin/extract_pose
//     artifacts/bin/extract_pose IMG_4833.MOV 10 > artifacts/pose/IMG_4833.pose.jsonl
//
// Arguments: video path, sample rate in frames per second (default 10).
// Output per line: {"t": seconds, "people": [[[x, y, confidence] x 19 joints], ...]}
// with x, y in pixels of the source frame, origin top-left. The joint order is JOINTS below;
// a joint Vision did not find is [0, 0, 0].
import AVFoundation
import Foundation
import Vision

let JOINTS: [VNHumanBodyPoseObservation.JointName] = [
    .nose, .leftEye, .rightEye, .leftEar, .rightEar,
    .neck, .leftShoulder, .rightShoulder, .leftElbow, .rightElbow,
    .leftWrist, .rightWrist, .root, .leftHip, .rightHip,
    .leftKnee, .rightKnee, .leftAnkle, .rightAnkle,
]

let arguments = CommandLine.arguments
guard arguments.count >= 2 else {
    FileHandle.standardError.write("usage: extract_pose <video> [fps]\n".data(using: .utf8)!)
    exit(2)
}
let url = URL(fileURLWithPath: arguments[1])
let sampleFps = arguments.count >= 3 ? Double(arguments[2]) ?? 10 : 10

let asset = AVURLAsset(url: url)
let semaphore = DispatchSemaphore(value: 0)
var videoTrack: AVAssetTrack?
var duration = 0.0
Task {
    videoTrack = try? await asset.loadTracks(withMediaType: .video).first
    duration = (try? await asset.load(.duration).seconds) ?? 0
    semaphore.signal()
}
semaphore.wait()
guard let track = videoTrack else {
    FileHandle.standardError.write("no video track\n".data(using: .utf8)!)
    exit(1)
}

let reader = try AVAssetReader(asset: asset)
let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
])
output.alwaysCopiesSampleData = false
reader.add(output)
reader.startReading()

let stdout = FileHandle.standardOutput
var nextSample = 0.0
var written = 0
let started = Date()
while let sample = output.copyNextSampleBuffer() {
    let time = CMSampleBufferGetPresentationTimeStamp(sample).seconds
    guard time + 1e-6 >= nextSample, let buffer = CMSampleBufferGetImageBuffer(sample) else {
        continue
    }
    nextSample += 1.0 / sampleFps
    while nextSample <= time { nextSample += 1.0 / sampleFps }

    let width = Double(CVPixelBufferGetWidth(buffer))
    let height = Double(CVPixelBufferGetHeight(buffer))
    let request = VNDetectHumanBodyPoseRequest()
    let handler = VNImageRequestHandler(cvPixelBuffer: buffer, orientation: .up)
    try? handler.perform([request])

    var people: [[[Double]]] = []
    for observation in request.results ?? [] {
        guard let points = try? observation.recognizedPoints(.all) else { continue }
        people.append(JOINTS.map { name in
            guard let point = points[name], point.confidence > 0 else { return [0, 0, 0] }
            // Vision's origin is bottom-left and normalised; convert to source pixels.
            return [
                (point.location.x * width * 10).rounded() / 10,
                ((1 - point.location.y) * height * 10).rounded() / 10,
                (Double(point.confidence) * 1000).rounded() / 1000,
            ]
        })
    }
    let line: [String: Any] = ["t": (time * 1000).rounded() / 1000, "people": people]
    stdout.write(try JSONSerialization.data(withJSONObject: line))
    stdout.write("\n".data(using: .utf8)!)
    written += 1
    if written % 500 == 0 {
        let rate = Double(written) / Date().timeIntervalSince(started)
        FileHandle.standardError.write(String(
            format: "%.0f / %.0f s  (%.1f frames/s)\n", time, duration, rate).data(using: .utf8)!)
    }
}
if reader.status == .failed {
    FileHandle.standardError.write("read failed: \(String(describing: reader.error))\n".data(using: .utf8)!)
    exit(1)
}
