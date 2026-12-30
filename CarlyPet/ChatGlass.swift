import Cocoa

final class ChatGlass: NSVisualEffectView {
    private let tint = CAGradientLayer()

    init(radius: CGFloat, light: Bool = false) {
        super.init(frame: .zero)
        material = .hudWindow
        blendingMode = .behindWindow
        state = .active
        wantsLayer = true
        layer?.cornerRadius = radius
        layer?.cornerCurve = .continuous
        layer?.masksToBounds = true
        layer?.borderWidth = 0.8
        layer?.borderColor = NSColor.white.withAlphaComponent(light ? 0.23 : 0.16).cgColor
        tint.colors = [NSColor(srgbRed: 0.22, green: 0.22, blue: 0.32, alpha: light ? 0.44 : 0.50).cgColor,
                       NSColor(srgbRed: 0.10, green: 0.10, blue: 0.15, alpha: light ? 0.31 : 0.37).cgColor]
        tint.startPoint = CGPoint(x: 0, y: 1)
        tint.endPoint = CGPoint(x: 0.15, y: 0)
        layer?.addSublayer(tint)
    }

    required init?(coder: NSCoder) { fatalError("Created programmatically") }
    override func layout() {
        super.layout()
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        tint.frame = bounds
        CATransaction.commit()
    }
}

final class DialogueView: NSView {
    override var isFlipped: Bool { true }

    func display(_ turns: [Observation.Exchange], greeting: String, in scroll: NSScrollView) {
        let old = scroll.contentView.bounds
        let follow = old.maxY >= bounds.maxY - 12
        subviews.forEach { $0.removeFromSuperview() }
        let width = scroll.contentSize.width
        var top: CGFloat = 6
        func message(_ raw: String, user: Bool = false, failed: Bool = false) {
            guard !raw.isEmpty else { return }
            let text = NSMutableAttributedString(string: raw)
            if !user, let markdown = try? AttributedString(markdown: raw, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)) {
                text.setAttributedString(NSAttributedString(markdown))
            }
            let all = NSRange(location: 0, length: text.length)
            let style = NSMutableParagraphStyle()
            style.lineSpacing = 3
            style.paragraphSpacing = 1
            text.addAttributes([.font: NSFont.systemFont(ofSize: 14.5), .foregroundColor: NSColor.white,
                                .paragraphStyle: style], range: all)
            text.enumerateAttribute(.link, in: all) { value, range, _ in
                guard let value else { return }
                if let url = value as? URL, ["https", "http"].contains(url.scheme?.lowercased()) { return }
                text.removeAttribute(.link, range: range)
            }
            let pad: CGFloat = 15
            let limit = width * 0.86 - 2 * pad
            let measured = text.boundingRect(with: NSSize(width: limit, height: .greatestFiniteMagnitude),
                                              options: [.usesLineFragmentOrigin, .usesFontLeading])
            let w = min(limit, max(20, ceil(measured.width) + 2)) + 2 * pad
            let view = NSTextView(frame: NSRect(x: user ? width - w : 0, y: top, width: w, height: 1))
            view.drawsBackground = false
            view.wantsLayer = true
            view.layer?.cornerRadius = 21
            view.layer?.cornerCurve = .continuous
            view.layer?.backgroundColor = (failed ? NSColor.systemOrange.withAlphaComponent(0.22) :
                user ? NSColor(srgbRed: 0.27, green: 0.48, blue: 0.79, alpha: 0.58) : NSColor.white.withAlphaComponent(0.12)).cgColor
            view.isEditable = false
            view.isSelectable = true
            view.isVerticallyResizable = false
            view.textContainerInset = NSSize(width: pad, height: 11)
            view.linkTextAttributes = [.foregroundColor: NSColor(srgbRed: 0.73, green: 0.83, blue: 1, alpha: 1),
                                       .underlineStyle: NSUnderlineStyle.single.rawValue]
            let container = view.textContainer!, layout = view.layoutManager!
            container.lineFragmentPadding = 0
            container.widthTracksTextView = false
            container.heightTracksTextView = false
            container.containerSize = NSSize(width: w - 2 * pad, height: .greatestFiniteMagnitude)
            view.textStorage?.setAttributedString(text)
            layout.ensureLayout(for: container)
            let height = ceil(layout.usedRect(for: container).height) + 23
            view.setFrameSize(NSSize(width: w, height: height))
            addSubview(view)
            top += height + 10
        }
        for turn in turns {
            message(turn.question, user: true)
            message(turn.answer, failed: turn.failed)
        }
        if subviews.isEmpty { message(greeting) }
        setFrameSize(NSSize(width: width, height: max(top, old.height)))
        if follow { scrollToEnd(in: scroll) }
    }

    func scrollToEnd(in scroll: NSScrollView) {
        scroll.contentView.scroll(to: CGPoint(x: 0, y: max(0, frame.height - scroll.contentSize.height)))
        scroll.reflectScrolledClipView(scroll.contentView)
    }
}
