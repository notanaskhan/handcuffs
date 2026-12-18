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
    #expect(web.map(\.id) == ["fx.web.name", "fx.web.agree", "fx.web.search", "fx.web.submit"])
    let labels = try captures(#"<label for="([^"]+)"[^>]*>([^<]+)</label>"#, in: html)
    #expect(Set(labels.map { $0[0] }) == Set(web.map(\.id)))
    #expect(labels.count == web.count)
    for element in web {
        #expect(labels.contains([element.id, element.label]), "\(element.id)")
        #expect(html.contains("id=\"\(element.id)\""), "\(element.id)")
    }
}

/// F186: the in-page search box is `input type=search` inside the form that also holds Submit; Return in it is
/// swallowed by the form's `onsubmit="return false"`, and the CSP is unchanged.
@Test func webSearchIsASearchInputInsideTheForm() throws {
    let html = try SourcePaths.read(SourcePaths.formHTML)
    #expect(html.contains(#"<input id="fx.web.search" type="search" autocomplete="off">"#))
    let form = try #require(html.range(of: #"<form onsubmit="return false">"#))
    let end = try #require(html.range(of: "</form>"))
    let search = try #require(html.range(of: #"id="fx.web.search""#))
    #expect(form.upperBound <= search.lowerBound && search.upperBound <= end.lowerBound)
    #expect(html.contains("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"))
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
