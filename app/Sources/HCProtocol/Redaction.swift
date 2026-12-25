// Bodies that carry secrets (hello.token, hello_ok.ticket_key, act/bring_forward ticket) print, reflect
// and dump with the secret replaced, so a stray log line or `dump()` can't leak it. HCMessage and HCBody
// route through the same redacting descriptions.

let redacted = "<redacted>"

/// Shared description built from a (redacting) mirror: `Name(label: value, ...)`.
protocol RedactingDescription: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {}

extension RedactingDescription {
    public var description: String {
        let fields = customMirror.children.map { "\($0.label ?? "_"): \(String(reflecting: $0.value))" }
        return "\(type(of: self))(\(fields.joined(separator: ", ")))"
    }

    public var debugDescription: String { description }
}

extension HelloBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "token": redacted, "clientVersion": clientVersion, "minor": minor, "types": types,
                "permissions": permissions, "capabilities": capabilities,
            ], displayStyle: .struct)
    }
}

extension HelloOkBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: ["brainVersion": brainVersion, "minor": minor, "types": types, "ticketKey": redacted],
            displayStyle: .struct)
    }
}

extension ActBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "actionId": actionId, "decisionId": decisionId, "ticket": redacted, "live": live,
                "armId": armId, "expiresNs": expiresNs, "app": app, "gen": gen, "target": target as Any,
                "focusFp": focusFp as Any, "args": args, "taskSeq": taskSeq,
            ], displayStyle: .struct)
    }
}

extension BringForwardBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "actionId": actionId, "decisionId": decisionId, "ticket": redacted, "armId": armId,
                "expiresNs": expiresNs, "app": app, "waitMs": waitMs, "taskSeq": taskSeq,
            ], displayStyle: .struct)
    }
}

/// F191 D15: counts only. Names and bundle ids are personal data (every installed app) and never logged.
extension AppsResultBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "replyTo": replyTo, "status": status.rawValue, "reason": reason?.rawValue as Any,
                "truncated": truncated, "apps": apps.count,
            ], displayStyle: .struct)
    }
}

extension CatalogEntry: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(self, children: ["installed": installed, "pids": pids.count], displayStyle: .struct)
    }
}

/// vision-core: no ticket and no typed text in a repr.
extension InputBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "actionId": actionId, "decisionId": decisionId, "ticket": redacted, "armId": armId,
                "expiresNs": expiresNs, "taskSeq": taskSeq, "shotId": shotId, "member": member.rawValue,
                "text": args.text == nil ? "nil" : redacted, "app": app,
            ], displayStyle: .struct)
    }
}

/// vision-core: screen pixels and screen text (titles, URLs, labels) are never in a repr.
extension ScreenResultBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "replyTo": replyTo, "status": status.rawValue, "reason": reason?.rawValue as Any,
                "shotId": shotId as Any, "width": width, "height": height,
                "image": image.map { "\($0.data.utf8.count) bytes" } as Any,
                "controls": context?.controls.count as Any,
            ], displayStyle: .struct)
    }
}

extension HitResultBody: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: [
                "replyTo": replyTo, "status": status.rawValue, "reason": reason?.rawValue as Any,
                "role": facts?.role as Any, "secure": facts?.secure as Any,
            ], displayStyle: .struct)
    }
}

extension HCBody: RedactingDescription {
    /// The payload, which redacts itself where needed.
    var payload: Any {
        switch self {
        case .hello(let body): body
        case .helloOk(let body): body
        case .helloErr(let body): body
        case .observe(let body): body
        case .observation(let body): body
        case .act(let body): body
        case .actResult(let body): body
        case .bringForward(let body): body
        case .bringForwardDone(let body): body
        case .bringBack(let body): body
        case .bringBackDone(let body): body
        case .arm(let body): body
        case .disarm(let body): body
        case .armResult(let body): body
        case .stop(let body): body
        case .stopped(let body): body
        case .focusChanged(let body): body
        case .userActivity(let body): body
        case .overlay(let body): body
        case .confirmShow(let body): body
        case .confirmReply(let body): body
        case .listen(let body): body
        case .listenStatus(let body): body
        case .transcript(let body): body
        case .audioBegin(let body): body
        case .audioFrame(let body): body
        case .audioEnd(let body): body
        case .heartbeat(let body): body
        case .taskCancel(let body): body
        case .taskCancelled(let body): body
        case .apps(let body): body
        case .appsResult(let body): body
        case .screen(let body): body
        case .screenResult(let body): body
        case .hitTest(let body): body
        case .hitResult(let body): body
        case .input(let body): body
        case .inputResult(let body): body
        case .map(let body): body
        case .mapResult(let body): body
        }
    }

    public var customMirror: Mirror {
        Mirror(self, children: [type.rawValue: payload], displayStyle: .enum)
    }

    public var description: String { "\(type.rawValue)(\(String(reflecting: payload)))" }
}

extension HCMessage: RedactingDescription {
    public var customMirror: Mirror {
        Mirror(
            self,
            children: ["type": type.rawValue, "id": id, "agent": agent, "tsNs": tsNs, "body": body],
            displayStyle: .struct)
    }
}
