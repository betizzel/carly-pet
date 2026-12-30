import Cocoa

@MainActor
final class Welcome: NSPanel {
    private let choices: [Pet]
    private var selection: Pet?

    static func choose(from pets: [Pet]) -> Pet? {
        let panel = Welcome(pets: pets)
        panel.center()
        NSApp.runModal(for: panel)
        panel.orderOut(nil)
        return panel.selection
    }

    init(pets: [Pet]) {
        choices = pets
        let rect = NSRect(x: 0, y: 0, width: 492, height: 356)
        super.init(contentRect: rect, styleMask: [.titled, .fullSizeContentView], backing: .buffered, defer: false)
        title = "Carly Pet"
        titleVisibility = .hidden
        titlebarAppearsTransparent = true
        appearance = NSAppearance(named: .darkAqua)
        isMovableByWindowBackground = true
        isReleasedWhenClosed = false
        let card = ChatGlass(radius: 0)
        card.frame = rect
        contentView = card
        func label(_ text: String, _ y: CGFloat, _ size: CGFloat, bold: Bool = false) {
            let field = NSTextField(labelWithString: text)
            field.font = .systemFont(ofSize: size, weight: bold ? .semibold : .regular)
            field.textColor = bold ? PetTheme.ink : PetTheme.muted
            field.alignment = .center
            field.frame = NSRect(x: 10, y: y, width: rect.width - 20, height: size + 8)
            card.addSubview(field)
        }
        label("Choose your desktop pet", 292, 24, bold: true)
        label("Click a pet to start. Right-click it later to change pets or settings.", 262, 13)
        for (index, pet) in pets.enumerated() {
            let button = NSButton(title: pet.name, target: self, action: #selector(selectPet(_:)))
            button.tag = index
            button.frame = NSRect(x: 28 + CGFloat(index) * 150, y: 92, width: 136, height: 152)
            button.image = SpriteSheet(pet)?[.idle].first
            button.imagePosition = .imageAbove
            button.font = .systemFont(ofSize: 15, weight: .semibold)
            button.isBordered = false
            button.wantsLayer = true
            button.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.08).cgColor
            button.layer?.cornerRadius = 18
            button.layer?.borderColor = PetTheme.edge.cgColor
            button.layer?.borderWidth = 1
            card.addSubview(button)
        }
        label("Chat uses your open Tern window. Reply previews start off.", 55, 12)
        let quit = NSButton(title: "Quit", target: self, action: #selector(cancelOperation(_:)))
        quit.frame = NSRect(x: 206, y: 14, width: 80, height: 30)
        quit.keyEquivalent = "\u{1b}"
        card.addSubview(quit)
    }

    @objc private func selectPet(_ button: NSButton) {
        selection = choices[button.tag]
        NSApp.stopModal()
    }

    override func cancelOperation(_ sender: Any?) { NSApp.stopModal() }
}
