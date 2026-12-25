import Foundation
import HCAccess
import HCProtocol

/// Dates (docs/engine/plan.md § 5 R2.3): `choose` with an ISO `yyyy-mm-dd` value. A native date field gets
/// its day, month and year segments typed in their on-screen order; a text field gets the date typed in its
/// placeholder's format (else the locale's) and must read back as that date. A field that ignores typing (a
/// read-only field opening a calendar) is `noEffect`: the brain then works the calendar with presses and
/// asks again, which confirms without typing once the field shows the date.
enum MapDates {
    struct Day: Equatable {
        var year: Int
        var month: Int
        var day: Int
    }

    static func iso(_ s: String) -> Day? {
        let parts = s.split(separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 3, parts[0].count == 4, parts[1].count == 2, parts[2].count == 2,
            let y = Int(parts[0]), let m = Int(parts[1]), let d = Int(parts[2]), (1...12).contains(m),
            (1...31).contains(d), y >= 1900, y <= 2200
        else { return nil }
        var comps = DateComponents()
        (comps.year, comps.month, comps.day) = (y, m, d)
        guard let date = calendar.date(from: comps),
            calendar.component(.day, from: date) == d
        else { return nil }  // 31 February
        return Day(year: y, month: m, day: d)
    }

    static var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC") ?? .current
        return c
    }

    /// The field's numeric format from a placeholder like "DD/MM/YYYY", "mm-dd-yyyy" or "YYYY.MM.DD".
    static func format(placeholder: String?) -> String? {
        guard let p = placeholder?.trimmingCharacters(in: .whitespaces), p.count <= 12 else { return nil }
        var out = ""
        for ch in p {
            switch ch {
            case "D", "d", "J", "j", "T", "t": out.append("d")
            case "M", "m": out.append("M")
            case "Y", "y", "A", "a": out.append("y")
            case "/", "-", ".", " ": out.append(ch)
            default: return nil
            }
        }
        let ok = out.contains("dd") && out.contains("MM") && out.contains("yy")
        return ok ? out : nil
    }

    /// The locale's numeric day-month-year format (two-digit day and month, four-digit year).
    static func localFormat(_ locale: Locale = .current) -> String {
        DateFormatter.dateFormat(fromTemplate: "ddMMyyyy", options: 0, locale: locale) ?? "dd/MM/yyyy"
    }

    static func text(_ day: Day, format: String) -> String? {
        var comps = DateComponents()
        (comps.year, comps.month, comps.day) = (day.year, day.month, day.day)
        guard let date = calendar.date(from: comps) else { return nil }
        let f = DateFormatter()
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = format
        return f.string(from: date)
    }

    /// Whether a field's text reads as `day`: in its own numeric format, the locale's, ISO, or with a month
    /// name (in English or the locale's language). Day/month order comes only from the field or the locale.
    static func reads(_ value: String?, as day: Day, numeric: String) -> Bool {
        guard let value = value?.trimmingCharacters(in: .whitespaces), !value.isEmpty else { return false }
        let named = [
            "d MMMM yyyy", "MMMM d, yyyy", "d MMM yyyy", "MMM d, yyyy", "EEE, d MMM yyyy",
            "EEEE, MMMM d, yyyy", "EEEE d MMMM yyyy",
        ]
        for (fmt, locales) in [
            (numeric, [Locale(identifier: "en_US_POSIX")]),
            ("yyyy-MM-dd", [Locale(identifier: "en_US_POSIX")]),
        ]
            + named.map({ ($0, [Locale(identifier: "en_US_POSIX"), Locale.current]) })
        {
            for locale in locales {
                let f = DateFormatter()
                f.calendar = calendar
                f.timeZone = calendar.timeZone
                f.locale = locale
                f.dateFormat = fmt
                f.isLenient = false
                guard let date = f.date(from: value) else { continue }
                let c = calendar.dateComponents([.year, .month, .day], from: date)
                if c.year == day.year, c.month == day.month, c.day == day.day { return true }
            }
        }
        return false
    }

    /// The order a native date field's segments stand for: from their names when they say day / month /
    /// year in English, else the locale's order.
    static func order(names: [String?], locale: Locale = .current) -> [Character] {
        let words = names.map { ($0 ?? "").lowercased() }
        let known: [Character] = words.compactMap { w in
            w.hasPrefix("day") ? "d" : w.hasPrefix("month") ? "M" : w.hasPrefix("year") ? "y" : nil
        }
        if known.count == names.count, Set(known).count == known.count { return known }
        return localFormat(locale).filter { "dMy".contains($0) }.reduce(into: [Character]()) { out, c in
            if out.last != c { out.append(c) }
        }
    }
}

extension MapActor {
    func chooseDate(
        _ day: MapDates.Day, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed, _ pid: Int32, _ timings: inout MapTimings
    ) -> Verdict {
        if el.role == "AXDateField" { return dateSegments(day, el, judged, snap, passed, pid, &timings) }
        guard MapRoles.text.contains(el.role) else { return .failed(.unsupported) }
        let placeholder = ax.attribute(el.node, "AXPlaceholderValue", max: 40)
        let numeric = MapDates.format(placeholder: placeholder) ?? MapDates.localFormat()
        if MapDates.reads(ax.value(el.node, max: 80), as: day, numeric: numeric) { return .already }
        guard let text = MapDates.text(day, format: numeric) else { return .failed(.unsupported) }
        if let refusal = focus(el, judged, snap, passed, pid, &timings) { return .failed(refusal) }
        if let refusal = type(text, el, judged, passed, pid) { return .failed(refusal) }
        let v0 = nowMs()
        let seen = waitFor(Self.verifyFormMs / 2, passed) {
            MapDates.reads(ax.value(el.node, max: 80), as: day, numeric: numeric)
        }
        return Verdict(
            outcome: seen == true ? .confirmed : seen == nil ? .uncertain : .noEffect,
            effect: seen == true ? .text : .none, verifyMs: nowMs() - v0)
    }

    /// The date field's segments (incrementors, left to right) with what each stands for.
    func segments(_ field: AXNode) -> [(AXNode, Character)] {
        var found: [(AXNode, AXRect, String?)] = []
        var queue: [(AXNode, Int)] = (ax.children(field, max: 16) ?? []).map { ($0, 1) }
        while !queue.isEmpty, found.count < 6 {
            let (node, depth) = queue.removeFirst()
            let r = ax.read(node)
            if r.role == "AXIncrementor", let f = r.frame {
                found.append((node, f, r.title ?? r.description))
            } else if depth < 4 {
                queue += (ax.children(node, max: 16) ?? []).map { ($0, depth + 1) }
            }
        }
        found.sort { $0.1.x < $1.1.x }
        let order = MapDates.order(names: found.map(\.2))
        guard found.count == 3, order.count == 3 else { return [] }
        return zip(found.map(\.0), order).map { ($0, $1) }
    }

    func dateSegments(
        _ day: MapDates.Day, _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot,
        _ passed: CuChecks.Passed, _ pid: Int32, _ timings: inout MapTimings
    ) -> Verdict {
        let parts = segments(el.node)
        guard let first = parts.first?.0 else { return .failed(.unsupported) }
        func number(_ c: Character) -> Int { c == "d" ? day.day : c == "M" ? day.month : day.year }
        func shows() -> Bool {
            parts.allSatisfy { node, c in ax.value(node, max: 8).flatMap { Int($0) } == number(c) }
        }
        if shows() { return .already }
        // the field itself is clicked, on its first segment (Chromium's hit test answers the field or the
        // segment there; both are the judged field or inside it), then the digits go to the focused segment
        guard let box = ax.read(first).frame, box.isUsable else { return .failed(.stale) }
        if let refusal = click(el, judged, snap, passed, pid, &timings, within: box) {
            return .failed(refusal)
        }
        let app = ax.application(pid: pid)
        guard waitFor(Self.focusWaitMs, passed, { holdsFocus(ax.focused(app), el.node) }) == true else {
            return .failed(.failed)
        }
        for (_, c) in parts {
            let digits = c == "y" ? String(format: "%04d", day.year) : String(format: "%02d", number(c))
            for ch in digits {
                if let refusal = input.held(passed) { return .failed(refusal) }
                if let refusal = still(el, judged, pid) { return .failed(refusal) }
                if case .failure(let why) = input.stroke(.key(0), text: Array(String(ch).utf16), passed, pid)
                {
                    return .failed(why)
                }
                world.sleepMs(Self.eventGapMs)
            }
        }
        let v0 = nowMs()
        let seen = waitFor(Self.verifyFormMs, passed) { shows() }
        return Verdict(
            outcome: seen == true ? .confirmed : seen == nil ? .uncertain : .noEffect,
            effect: seen == true ? .control : .none, verifyMs: nowMs() - v0)
    }
}
