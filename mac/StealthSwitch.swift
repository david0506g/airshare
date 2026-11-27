import AppKit
import QuartzCore

/// A small iOS/macOS Wi-Fi style switch for the status menu. NSMenuItem's
/// default controls look gray in menus, so the track and knob are drawn
/// explicitly: blue when on, light gray when off.
final class StealthSwitchView: NSControl {
    var isOn: Bool = false {
        didSet {
            updateAppearance(animated: true)
            setAccessibilityValue(isOn ? 1 : 0)
        }
    }

    private let trackLayer = CALayer()
    private let knobLayer = CALayer()
    private var laidOut = false

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.masksToBounds = false

        trackLayer.cornerRadius = 13
        layer?.addSublayer(trackLayer)

        knobLayer.backgroundColor = NSColor.white.cgColor
        knobLayer.cornerRadius = 11
        knobLayer.shadowColor = NSColor.black.cgColor
        knobLayer.shadowOpacity = 0.20
        knobLayer.shadowRadius = 1.5
        knobLayer.shadowOffset = CGSize(width: 0, height: -1)
        trackLayer.addSublayer(knobLayer)

        setAccessibilityElement(true)
        setAccessibilityRole(.checkBox)
        setAccessibilityLabel("隐身")
        toolTip = "隐身"
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func layout() {
        super.layout()
        updateAppearance(animated: false)
    }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .pointingHand)
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool {
        true
    }

    override func mouseDown(with event: NSEvent) {
        guard isEnabled else { return }
        isOn.toggle()
        sendAction(action, to: target)
    }

    override func accessibilityPerformPress() -> Bool {
        guard isEnabled else { return false }
        isOn.toggle()
        sendAction(action, to: target)
        return true
    }

    private func updateAppearance(animated: Bool) {
        guard bounds.width > 0, bounds.height > 0 else { return }
        let track = CGRect(x: 0, y: (bounds.height - 26) / 2, width: 44, height: 26)
        let knobSize: CGFloat = 22
        let knobX: CGFloat = isOn ? track.width - knobSize - 2 : 2
        let onColor = NSColor.systemBlue.cgColor
        let offColor = NSColor(calibratedWhite: 0.80, alpha: 1).cgColor

        CATransaction.begin()
        CATransaction.setAnimationDuration(animated && laidOut ? 0.18 : 0)
        CATransaction.setAnimationTimingFunction(CAMediaTimingFunction(name: .easeInEaseOut))
        trackLayer.frame = track
        trackLayer.backgroundColor = isOn ? onColor : offColor
        knobLayer.frame = CGRect(x: knobX, y: 2, width: knobSize, height: knobSize)
        CATransaction.commit()
        laidOut = true
        setAccessibilityValue(isOn ? 1 : 0)
    }
}
