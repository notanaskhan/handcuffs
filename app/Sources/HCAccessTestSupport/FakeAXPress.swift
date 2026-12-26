import Foundation
import HCAccess

/// F057: the press seam over the fake tree. `press` logs the press and runs `onPress` (the app's effect);
/// `linked` follows the flat table (parent: the element listing it as a child; window: the root above it).
extension FakeAXBackend: AXPressBackend {
    public func ownerPID(of node: AXNode) -> Int32? {
        guard let handle = node.handle(as: Handle.self) else { return nil }
        return owners[handle.index] ?? pid
    }

    public func actionNames(of node: AXNode) throws -> [String]? {
        let index = try resolve(node)
        record(.actions(index))
        checkTimed(node)
        return elements[index].actions
    }

    public func identifier(of node: AXNode) throws -> String? {
        let index = try resolve(node)
        record(.identifier(index))
        checkTimed(node)
        return elements[index].axIdentifier
    }

    public func linked(_ node: AXNode, _ link: AXLink) throws -> AXNode? {
        guard let handle = node.handle(as: Handle.self) else { throw AXBackendError(code: -25202) }
        if handle.index == Self.appIndex {
            record(.link(Self.appIndex, link))
            checkTimed(node)
            try raise(focusFault)
            let found =
                switch link {
                case .focusedWindow: focusedWindow
                case .parent, .window, .minimizeButton: nil as Int?
                }
            return found.map(self.node)
        }
        let index = try resolve(node)
        record(.link(index, link))
        checkTimed(node)
        if linkFaults[index] == .missing { return nil }
        try raise(linkFaults[index])
        switch link {
        case .parent: return parent(of: index).map(self.node)
        case .window: return root(of: index).map(self.node)
        case .focusedWindow, .minimizeButton: return nil
        }
    }

    public func press(_ node: AXNode, _ action: AXActName) -> PressCode {
        guard let handle = node.handle(as: Handle.self) else { return .other(-25201) }
        record(.press(handle.index))
        checkTimed(node)
        presses.append(handle.index)
        performed.append((handle.index, action))
        if let code = codes[action] { return code }
        guard elements.indices.contains(handle.index), !invalid.contains(handle.index) else {
            return .invalidElement
        }
        onPress?(self, handle.index)
        return pressCode
    }

    /// The element that lists `index` among its children (the first one).
    public func parent(of index: Int) -> Int? {
        elements.indices.first { elements[$0].children.contains(index) }
    }

    /// The root window above `index` (itself when it is one).
    public func root(of index: Int) -> Int? {
        var current = index
        var seen = Set<Int>()
        while !windows.contains(current) {
            guard seen.insert(current).inserted, let up = parent(of: current) else { return nil }
            current = up
        }
        return current
    }

    /// Removes `index` from the tree (its parent's children, the windows) and makes it invalid.
    public func remove(_ index: Int) {
        for at in elements.indices { elements[at].children.removeAll { $0 == index } }
        windows.removeAll { $0 == index }
        invalid.insert(index)
    }
}
