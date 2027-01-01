import Cocoa
import ImageIO

enum Pose: Int, CaseIterable {
    case idle, right, left, celebrate, error, working

    // Custom pet atlases reserve separate rows for waves, jumps and waiting.
    var customRow: Int { [0, 1, 2, 4, 5, 7][rawValue] }

    func duration(_ frame: Int) -> TimeInterval {
        switch self {
        case .idle: return [0.64, 0.32, 0.38, 0.44, 0.56, 0.12, 0.35, 0.46][frame]
        case .working: return 0.16
        case .error: return 0.15
        default: return 0.105
        }
    }
}

struct Pet {
    let id: String
    let name: String
    let url: URL
    var package: URL? = nil

    var seatedURL: URL {
        url.deletingLastPathComponent().appendingPathComponent(".seated").appendingPathComponent(url.lastPathComponent)
    }

    fileprivate struct Stamp: Equatable {
        let inode: ino_t
        let size: off_t
        let seconds: time_t
        let nanoseconds: Int

        init?(_ file: URL) {
            var info = stat()
            guard stat(file.path, &info) == 0 else { return nil }
            inode = info.st_ino
            size = info.st_size
            seconds = info.st_ctimespec.tv_sec
            nanoseconds = info.st_ctimespec.tv_nsec
        }
    }

    fileprivate var revision: [Stamp?] {
        var files = [url, seatedURL]
        if let package { files += [package, package.appendingPathComponent("pet.json")] }
        return files.map(Stamp.init)
    }

    static let userFolder = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/CarlyPet/Pets")
    static let customFolder = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".codex/pets")

    static func available(in resources: URL, folders: [URL] = [userFolder, customFolder]) -> [Pet] {
        var result = ["Pippin", "Luma", "Clover"].map {
            Pet(id: $0, name: $0, url: resources.appendingPathComponent("Artwork/\($0).png"))
        }
        for folder in folders {
            guard let entries = try? FileManager.default.contentsOfDirectory(at: folder,
                includingPropertiesForKeys: [.isDirectoryKey], options: .skipsHiddenFiles) else { continue }
            for entry in entries.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                var file = entry
                var label = entry.deletingPathExtension().lastPathComponent
                if entry.hasDirectoryPath {
                    let manifest = entry.appendingPathComponent("pet.json")
                    let info = (try? Data(contentsOf: manifest)).flatMap {
                        try? JSONSerialization.jsonObject(with: $0) as? [String: Any]
                    }
                    let declared = info?["spritesheetPath"] as? String
                    if let name = info?["displayName"] as? String, !name.isEmpty { label = name }
                    let names = [declared, "spritesheet.webp", "spritesheet.png"].compactMap { $0 }
                    guard let match = names.first(where: { !$0.contains("/") &&
                        FileManager.default.isReadableFile(atPath: entry.appendingPathComponent($0).path) }) else { continue }
                    file = entry.appendingPathComponent(match)
                }
                guard ["webp", "png"].contains(file.pathExtension.lowercased()) else { continue }
                result.append(Pet(id: file.path, name: label, url: file, package: entry.hasDirectoryPath ? entry : nil))
            }
        }
        return result
    }
}

final class SpriteSheet {
    let pet: Pet
    let facesLeft: Bool
    private let rows: [[NSImage]]
    private let looks: [NSImage]
    let seated: [NSImage]
    private var watched: Pet
    private var revision: [Pet.Stamp?]

    func replacement(in resources: URL, folders: [URL] = [Pet.userFolder, Pet.customFolder]) -> SpriteSheet? {
        guard watched.revision != revision else { return nil }
        let current = Pet.available(in: resources, folders: folders).first {
            $0.id == watched.id || (watched.package != nil && $0.package == watched.package)
        }
        // Track even an incomplete replacement, without dropping the visible frames.
        if let current { watched = current }
        revision = watched.revision
        guard let current, let sheet = SpriteSheet(current), current.revision == revision else { return nil }
        return sheet
    }

    init?(_ pet: Pet) {
        guard let src = CGImageSourceCreateWithURL(pet.url as CFURL, nil),
              let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any],
              let w = props[kCGImagePropertyPixelWidth] as? Int,
              let h = props[kCGImagePropertyPixelHeight] as? Int,
              w == 768 || w == 1536,
              let image = Self.image(src, width: w, height: h) else { return nil }
        let width = w / 8, height = width * 13 / 12
        let compact = h == 6 * height
        let probe = CGContext(data: nil, width: 24, height: 26, bitsPerComponent: 8, bytesPerRow: 96,
                              space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        let bounds = CGRect(x: 0, y: 0, width: 24, height: 26)
        probe.setBlendMode(.copy)
        // Compare horizontal asymmetry, not absolute color. Reuse the premultiplied
        // thumbnails already drawn to skip blank cells in each animation strip.
        var profiles = Array(repeating: [Double](repeating: 0, count: 12 * 26 * 4), count: 3)
        func accumulate(_ pixels: UnsafePointer<UInt8>, into profile: inout [Double]) {
            var i = 0
            for y in 0..<26 {
                for x in 0..<12 {
                    let a = (24 * y + x) * 4, b = (24 * y + 23 - x) * 4
                    for channel in 0..<4 {
                        profile[i] += Double(pixels[a + channel]) - Double(pixels[b + channel])
                        i += 1
                    }
                }
            }
        }
        func cells(_ row: Int, count: Int = 8, strip: CGImage? = nil) -> [NSImage] {
            var frames = [NSImage]()
            for column in 0..<count {
                let rect = CGRect(x: column * width, y: row * height, width: width, height: height)
                guard let cell = (strip ?? image).cropping(to: rect) else { return [] }
                // A short animation has transparent padding, not blank animation frames.
                probe.draw(cell, in: bounds)
                let pixels = probe.data!.assumingMemoryBound(to: UInt8.self)
                guard stride(from: 3, to: 24 * 26 * 4, by: 4).contains(where: { pixels[$0] > 0 }) else { continue }
                if strip == nil && row < 3 { accumulate(pixels, into: &profiles[row]) }
                frames.append(NSImage(cgImage: cell, size: NSSize(width: 96, height: 104)))
            }
            return frames
        }

        let directional = h == 11 * height
        var rows = [[NSImage]]()
        for pose in Pose.allCases {
            let row = compact ? pose.rawValue : pose.customRow
            // The seventh cell of the 11-row idle strip is a neutral still.
            let frames = cells(row, count: directional && pose == .idle ? 6 : 8)
            guard !frames.isEmpty else { return nil }
            rows.append(frames)
        }
        // Rows 0, 1, 2 are idle, right and left in every supported layout.
        // Require a clear improvement before reversing the right-facing default.
        var normal = 0.0, flipped = 0.0
        for i in profiles[0].indices {
            let idle = profiles[0][i] / Double(rows[0].count)
            let right = profiles[1][i] / Double(rows[1].count)
            let left = profiles[2][i] / Double(rows[2].count)
            let direction = (right - left) / 2
            normal += (idle - direction) * (idle - direction)
            flipped += (idle + direction) * (idle + direction)
        }
        facesLeft = flipped < normal * 0.8

        // Never shift angles by compacting a partially populated direction row.
        let directions = directional ? cells(9) + cells(10) : []
        self.looks = directions.count == 16 ? directions : []

        // Optional seated art is separate from the user's unchanged atlas.
        let seat = pet.seatedURL
        if FileManager.default.isReadableFile(atPath: seat.path),
           let source = CGImageSourceCreateWithURL(seat as CFURL, nil),
           let strip = CGImageSourceCreateImageAtIndex(source, 0, nil),
           strip.width == w, strip.height == height {
            let frames = cells(0, strip: strip)
            seated = frames.count == 8 ? frames : []
        } else {
            seated = []
        }
        self.pet = pet
        self.watched = pet
        self.revision = pet.revision
        self.rows = rows
    }

    private static func image(_ src: CGImageSource, width: Int, height: Int) -> CGImage? {
        let cellHeight = width / 8 * 13 / 12
        guard height % cellHeight == 0, [6,9,11,17].contains(height / cellHeight) else { return nil }
        return CGImageSourceCreateImageAtIndex(src, 0, nil)
    }

    subscript(_ pose: Pose) -> [NSImage] { rows[pose.rawValue] }
    func look(_ direction: Int) -> NSImage? { looks.isEmpty ? nil : looks[direction] }
}
