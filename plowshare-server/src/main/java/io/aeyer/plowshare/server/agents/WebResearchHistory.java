package io.aeyer.plowshare.server.agents;

import io.aeyer.plowshare.protocol.search.Hit;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/** Run-local relevance evidence. Only the server's recorded release path may append. */
final class WebResearchHistory {
  private static final int MAX_SEARCHES = 6;
  private static final int MAX_HITS = 32;
  private static final int MAX_URL = 1024;
  private static final int MAX_SELECTED = 4;
  private static final Pattern WORD = Pattern.compile("[\\p{L}\\p{N}]{2,}");
  private static final Set<String> COMMON =
      Set.of(
          "and", "are", "about", "can", "com", "find", "for", "from", "how", "http", "https",
          "latest", "news", "org", "public", "result", "results", "search", "that", "the", "this",
          "what", "when", "where", "which", "with", "www");
  private final ArrayDeque<SearchRelease> recent = new ArrayDeque<>();
  private String revision;

  record Source(String title, String url, String snippet) {}

  record SearchRelease(String auditId, String query, List<Source> hits) {
    SearchRelease {
      hits = List.copyOf(hits);
    }
  }

  private record Match(SearchRelease search, Source hit, Set<String> overlap) {
    // A term on just one prior hit is a stronger lead than one repeated across every result.
    int score(Map<String, Integer> frequency) {
      return overlap.stream().mapToInt(term -> 1024 / frequency.get(term)).sum();
    }
  }

  static SearchRelease summarize(String auditId, String query, List<Hit> hits) {
    // A truncated URL could name a different resource, so omit long URLs completely.
    List<Source> sources =
        hits.stream()
            .filter(hit -> hit.url().length() <= MAX_URL)
            .limit(MAX_HITS)
            .map(
                hit ->
                    new Source(excerpt(hit.title(), 128), hit.url(), excerpt(hit.snippet(), 320)))
            .toList();
    return new SearchRelease(auditId, excerpt(query, 256), sources);
  }

  private static String excerpt(String text, int limit) {
    if (text == null) return "";
    int end = Math.min(text.length(), limit);
    if (end > 0 && Character.isHighSurrogate(text.charAt(end - 1))) end--;
    return ToolArguments.oneLine(text.substring(0, end));
  }

  boolean present() {
    return !recent.isEmpty();
  }

  void recorded(String policyRevision, SearchRelease search) {
    scope(policyRevision);
    if (search.hits().isEmpty()) return;
    if (recent.size() == MAX_SEARCHES) recent.removeFirst();
    recent.addLast(search);
  }

  private void scope(String policyRevision) {
    if (!policyRevision.equals(revision)) {
      recent.clear();
      revision = policyRevision;
    }
  }

  /** Fetches name an exact result. Follow-up searches see only the best matching prior hits. */
  List<SearchRelease> select(String policyRevision, WebToolRequest.Operation operation) {
    scope(policyRevision);
    if (operation instanceof WebToolRequest.Fetch fetch) {
      for (var search : recent.reversed())
        for (var hit : search.hits())
          if (hit.url().equals(fetch.url()))
            return List.of(new SearchRelease(search.auditId(), search.query(), List.of(hit)));
      return List.of();
    }
    var terms = words(operation.destination());
    var matches = new ArrayList<Match>();
    var frequency = new HashMap<String, Integer>();
    for (var search : recent.reversed()) {
      for (var hit : search.hits()) {
        var overlap = words(hit.title() + " " + hit.snippet() + " " + hit.url());
        overlap.retainAll(terms);
        if (!overlap.isEmpty()) {
          matches.add(new Match(search, hit, overlap));
          overlap.forEach(term -> frequency.merge(term, 1, Integer::sum));
        }
      }
    }
    // Stable ties favor recent releases, then original provider order.
    matches.sort(Comparator.comparingInt((Match match) -> match.score(frequency)).reversed());
    var selected = new LinkedHashMap<SearchRelease, List<Source>>();
    matches.stream()
        .limit(MAX_SELECTED)
        .forEach(
            match ->
                selected
                    .computeIfAbsent(match.search(), ignored -> new ArrayList<>())
                    .add(match.hit()));
    return selected.entrySet().stream()
        .map(
            entry ->
                new SearchRelease(
                    entry.getKey().auditId(), entry.getKey().query(), entry.getValue()))
        .toList();
  }

  private static Set<String> words(String text) {
    return WORD.matcher(text.toLowerCase(Locale.ROOT))
        .results()
        .map(match -> match.group())
        .filter(word -> !COMMON.contains(word))
        .collect(Collectors.toSet());
  }
}
