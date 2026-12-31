import Cocoa
import ImageIO
import UniformTypeIdentifiers

enum PetTheme {
    static let surface = NSColor(srgbRed: 0.048, green: 0.046, blue: 0.071, alpha: 0.99)
    static let edge = NSColor.white.withAlphaComponent(0.14)
    static let ink = NSColor(srgbRed: 0.91, green: 0.91, blue: 0.94, alpha: 1)
    static let pink = NSColor(srgbRed: 1.0, green: 0.36, blue: 0.52, alpha: 1)
    static let muted = NSColor(srgbRed: 0.65, green: 0.65, blue: 0.70, alpha: 1)

    static func badge(in rect: NSRect) {
        pink.withAlphaComponent(0.18).setFill()
        NSBezierPath(ovalIn: rect.insetBy(dx: -3, dy: -3)).fill()
        pink.setFill()
        NSBezierPath(ovalIn: rect).fill()
        let glyph = NSAttributedString(string: "π", attributes: [
            .font: NSFont.systemFont(ofSize: rect.height * 0.64, weight: .bold), .foregroundColor: surface])
        glyph.draw(at: NSPoint(x: rect.midX - glyph.size().width / 2, y: rect.midY - glyph.size().height / 2 + 1))
    }
}


final class ScreenshotStrip: NSView {
    private(set) var images: [Data] = []
    var changed: (() -> Void)?
    var full: Bool { images.count >= 4 }
    var locked = false

    func append(_ source: CGImageSource?) -> Bool {
        // Decode once, applying orientation and dropping file metadata. Never send the source path.
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: 3072]
        guard !locked, !full, let source,
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
              let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else { return false }
        let button = NSButton(frame: NSRect(x: 0, y: 0, width: 76, height: 52))
        button.isBordered = false
        button.title = ""
        // The send buffer already holds the PNG. Retain only a Retina-sized preview.
        let scale = min(1, 152 / CGFloat(image.width), 104 / CGFloat(image.height))
        let width = max(1, Int(CGFloat(image.width) * scale))
        let height = max(1, Int(CGFloat(image.height) * scale))
        guard let preview = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
        preview.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        guard let thumbnail = preview.makeImage() else { return false }
        button.image = NSImage(cgImage: thumbnail, size: .zero)
        button.imageScaling = .scaleProportionallyUpOrDown
        button.imagePosition = .imageOnly
        button.wantsLayer = true
        button.layer?.cornerRadius = 7
        button.layer?.masksToBounds = true
        button.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.08).cgColor
        button.layer?.borderColor = PetTheme.edge.cgColor
        button.layer?.borderWidth = 1
        button.target = self
        button.action = #selector(removeImage(_:))
        let cross = NSImageView(frame: NSRect(x: 54, y: 30, width: 21, height: 21))
        cross.image = NSImage(systemSymbolName: "xmark.circle.fill", accessibilityDescription: "Remove")?
            .withSymbolConfiguration(.init(pointSize: 15, weight: .medium))
        cross.contentTintColor = .white
        cross.wantsLayer = true
        cross.layer?.cornerRadius = 10
        cross.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.75).cgColor
        button.addSubview(cross)
        images.append(png)
        addSubview(button)
        update()
        return true
    }

    @objc private func removeImage(_ sender: NSButton) {
        guard !locked, let index = subviews.firstIndex(of: sender) else { return }
        images.remove(at: index)
        sender.removeFromSuperview()
        update()
    }

    func clear() {
        images.removeAll()
        subviews.forEach { $0.removeFromSuperview() }
        update()
    }

    private func update() {
        for (i, view) in subviews.enumerated() {
            view.setFrameOrigin(NSPoint(x: i * 84, y: 0))
            view.toolTip = "Remove screenshot \(i + 1)"
        }
        changed?()
    }
}

struct RegionCapture {
    // macOS owns the selection UI. No automatic capture and no clipboard overwrite.
    static func select() throws -> Data? {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? FileManager.default.removeItem(at: folder) }
        let file = folder.appendingPathComponent("Selection.png")
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        task.arguments = ["-i", "-x", "-t", "png", file.path]
        task.standardError = FileHandle.nullDevice
        try task.run()
        task.waitUntilExit()
        guard task.terminationStatus == 0, FileManager.default.fileExists(atPath: file.path) else { return nil }
        return try Data(contentsOf: file)
    }
}
