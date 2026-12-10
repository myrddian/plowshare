package io.aeyer.plowshare.server.agents;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.aeyer.plowshare.protocol.search.Hit;
import io.aeyer.plowshare.server.agents.WebToolReviews.Gate;
import io.aeyer.plowshare.server.agents.WebToolReviews.GateDecision;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;

class WebResearchHistoryTest {
  private final WebResearchHistory history = new WebResearchHistory();
  private static final String URL = "https://results.example/regions/42";

  @Test
  void follow_up_finds_a_lower_ranked_hit_from_a_previous_page_and_omits_unrelated_results() {
    var page = new ArrayList<Hit>();
    for (int i = 0; i < 18; i++)
      page.add(new Hit("https://sports.example/" + i, "Daily news", "Football."));
    page.add(new Hit(URL, "Thomastown district", "The district includes Wollert."));
    history.recorded("policy", WebResearchHistory.summarize("earlier-page", "Wollert news", page));
    history.recorded(
        "policy",
        WebResearchHistory.summarize(
            "intervening",
            "Comets",
            List.of(new Hit("https://space.example/report", "Latest news", "Comet sightings."))));
    var selected =
        history.select("policy", new WebToolRequest.Search("Latest Thomastown results", 10, 30, 1));
    assertEquals(1, selected.size());
    assertEquals("earlier-page", selected.getFirst().auditId());
    assertEquals(1, selected.getFirst().hits().size());
    assertEquals("The district includes Wollert.", selected.getFirst().hits().getFirst().snippet());
    assertTrue(
        history.select("policy", new WebToolRequest.Search("latest news", 10, 30, 1)).isEmpty());
    assertEquals(selected, history.select("policy", new WebToolRequest.Fetch(URL, 0)));
    assertTrue(
        history.select("policy", new WebToolRequest.Fetch(URL + "?extra=data", 0)).isEmpty());
  }

  @Test
  void retained_searches_age_out_and_policy_invalidation_discards_the_previous_epoch() {
    for (int i = 0; i <= 6; i++) {
      history.recorded(
          "original",
          WebResearchHistory.summarize(
              "review-" + i, "query", List.of(new Hit(URL + "/" + i, "Title", "Body"))));
    }
    assertTrue(history.select("original", new WebToolRequest.Fetch(URL + "/0", 0)).isEmpty());
    var latest = new WebToolRequest.Fetch(URL + "/6", 0);
    assertEquals(1, history.select("original", latest).size());
    assertTrue(history.select("changed", latest).isEmpty());
    assertTrue(history.select("original", latest).isEmpty());
  }

  @Test
  void excerpts_drop_partial_codepoints_and_long_urls_never_become_different_destinations() {
    var search =
        WebResearchHistory.summarize(
            "id",
            "query",
            List.of(
                new Hit(URL + "x".repeat(1100), "discard", "long URL"),
                new Hit(URL, "a".repeat(127) + "😀", "b".repeat(319) + "😀")));
    assertEquals(1, search.hits().size());
    assertEquals("a".repeat(127), search.hits().getFirst().title());
    assertEquals("b".repeat(319), search.hits().getFirst().snippet());
  }

  @Test
  void a_verbose_or_multiline_rationale_keeps_the_decision_and_a_bounded_summary() {
    var decision = new GateDecision(Gate.ALLOW, "source verified\n" + "relevant ".repeat(40));
    assertEquals(Gate.ALLOW, decision.decision());
    assertTrue(decision.reason().startsWith("source verified relevant"));
    assertFalse(decision.reason().contains("\n"));
    assertTrue(decision.reason().endsWith("…"));
    assertEquals(25, decision.reason().split(" ").length);
  }
}
