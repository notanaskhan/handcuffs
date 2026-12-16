import FixtureKit
import Foundation
import Testing

func captures(_ pattern: String, in text: String) throws -> [[String]] {
    let regex = try NSRegularExpression(pattern: pattern)
    let range = NSRange(text.startIndex..., in: text)
    return regex.matches(in: text, range: range).map { match in
        (1..<match.numberOfRanges).compactMap {
            Range(match.range(at: $0), in: text).map { String(text[$0]) }
        }
    }
}

@Test func formIdsAndLabelsMatchCatalogWebEntries() throws {
    let html = try SourcePaths.read(SourcePaths.formHTML)
    let web = FixtureCatalog.elements.filter { $0.kind == .webInput }
    #expect(web.map(\.id) == ["fx.web.name", "fx.web.agree", "fx.web.submit"])
    let labels = try captures(#"<label for="([^"]+)"[^>]*>([^<]+)</label>"#, in: html)
    #expect(Set(labels.map { $0[0] }) == Set(web.map(\.id)))
    #expect(labels.count == web.count)
    for element in web {
        #expect(labels.contains([element.id, element.label]), "\(element.id)")
        #expect(html.contains("id=\"\(element.id)\""), "\(element.id)")
    }
}

@Test func formLoadsNothingFromOutside() throws {
    let html = try SourcePaths.read(SourcePaths.formHTML).lowercased()
    #expect(!html.contains("http://"))
    #expect(!html.contains("https://"))
    #expect(!html.contains("//"), "no protocol-relative URLs")
    let refs = try captures(#"(?:src|href|action)\s*=\s*["']?([^"'\s>]*)"#, in: html)
    #expect(refs.allSatisfy { $0.first?.hasPrefix("#") == true }, "\(refs)")
    #expect(!html.contains("@import"))
    #expect(!html.contains("url("))
}
