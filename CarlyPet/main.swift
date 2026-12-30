import Cocoa

@MainActor
func writeSnapshots(to directory: URL) throws {
    let fm = FileManager.default
    try fm.createDirectory(at: directory, withIntermediateDirectories: true)
    let pets = Pet.available(in: Bundle.main.resourceURL!, folders: [])
    for pet in pets {
        guard let sheet = SpriteSheet(pet) else { throw CocoaError(.fileReadCorruptFile) }
        let view = PetView(sheet: sheet)
        let canvas = NSView(frame: NSRect(x: 0, y: 0, width: 264, height: 244))
        view.setFrameOrigin(NSPoint(x: canvas.bounds.midX - view.frame.width / 2, y: 4))
        canvas.addSubview(view)
        for pose in Pose.allCases {
            let message: String?
            switch pose {
            case .celebrate: message = "Done! Your build is ready."
            case .working: message = "I’m on it."
            case .error: message = "That didn’t work. Click to open Carly."
            default: message = nil
            }
            let bubble = message.map { BubbleView($0, failed: pose == .error) }
            if let bubble {
                bubble.setFrameOrigin(NSPoint(x: canvas.bounds.midX - bubble.frame.width / 2, y: view.frame.maxY))
                canvas.addSubview(bubble)
            }
            for frame in sheet[pose].indices {
                view.show(pose, frame: frame)
                guard let bitmap = canvas.bitmapImageRepForCachingDisplay(in: canvas.bounds) else {
                    throw CocoaError(.fileWriteUnknown)
                }
                canvas.cacheDisplay(in: canvas.bounds, to: bitmap)
                guard let data = bitmap.representation(using: .png, properties: [:]) else {
                    throw CocoaError(.fileWriteUnknown)
                }
                try data.write(to: directory.appendingPathComponent("\(pet.name)-\(pose)-\(frame).png"))
            }
            bubble?.removeFromSuperview()
        }
    }
}

@main
struct CarlyPet {
    @MainActor static func main() throws {
        let app = NSApplication.shared
        if CommandLine.arguments.count == 3 && CommandLine.arguments[1] == "--snapshot" {
            app.setActivationPolicy(.prohibited)
            try writeSnapshots(to: URL(fileURLWithPath: CommandLine.arguments[2]))
            return
        }
        app.setActivationPolicy(.accessory)
        let delegate = CarlyPetApp()
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
