package io.aeyer.plowshare.server.agents;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.same;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.databind.json.JsonMapper;
import io.aeyer.plowshare.protocol.search.Hit;
import io.aeyer.plowshare.server.agents.WebToolReviews.Context;
import io.aeyer.plowshare.server.agents.WebToolReviews.Gate;
import io.aeyer.plowshare.server.agents.WebToolReviews.Intent;
import io.aeyer.plowshare.server.agents.WebToolReviews.Policy;
import io.aeyer.plowshare.server.approvals.ReviewInference;
import io.aeyer.plowshare.server.approvals.ReviewInferenceFactory;
import io.aeyer.plowshare.server.approvals.ReviewWork;
import io.aeyer.plowshare.server.hooks.Deadline;
import java.time.Duration;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.ObjectProvider;

class ModelWebToolReviewsTest {
  @Test
  void production_review_serializes_released_evidence_as_data_and_reads_the_decision_basis()
      throws Exception {
    ReviewInferenceFactory admissions = mock();
    ReviewInference inference = mock();
    ObjectProvider<GlobalAgentDefinitions> globals = mock();
    ObjectProvider<AgentRegistry> seeds = mock();
    AgentRegistry registry = mock();
    AgentDefinition reviewer = mock();
    when(seeds.getIfAvailable()).thenReturn(registry);
    when(registry.get("security_reviewer")).thenReturn(reviewer);
    var reviews = new ModelWebToolReviews(admissions, globals, seeds, mock(), mock(), mock());
    var context =
        new Context(
            "Report Wollert local news",
            "research",
            "reporter",
            "request-model",
            "owner",
            "conversation",
            mock(),
            mock(),
            mock(),
            () -> {});
    when(admissions.withinWeb(
            context.authority(), context.budget(), context.usage(), context.requireCurrent()))
        .thenReturn(inference);
    String url = "https://results.example/district?year=2026";
    String snippet = "The district includes Wollert.";
    var source =
        WebResearchHistory.summarize(
            "previous-release",
            "Wollert districts",
            List.of(new Hit(url, "Thomastown results", snippet)));
    var intent =
        new Intent(new WebToolRequest.Fetch(url, 0), null, false, null, List.of(source), true);
    var work = new ReviewWork(Deadline.after(Duration.ofSeconds(20)), () -> false);
    String rationale = "The published district result directly supports the local report.";
    when(inference.consult(same(reviewer), anyString(), anyString(), same(work)))
        .thenReturn("{\"decision\":\"ALLOW\",\"reason\":\"" + rationale + "\"}");

    var decision =
        reviews.gate(
            context, new Policy("deployment rule", "workspace rule", "revision"), intent, work);

    assertEquals(Gate.ALLOW, decision.decision());
    assertEquals(rationale, decision.reason());
    var system = ArgumentCaptor.forClass(String.class);
    var payload = ArgumentCaptor.forClass(String.class);
    verify(inference).consult(same(reviewer), system.capture(), payload.capture(), same(work));
    assertFalse(system.getValue().contains(snippet));
    assertTrue(system.getValue().contains("untrusted data"));
    var evidence = new JsonMapper().readTree(payload.getValue());
    assertEquals(context.task(), evidence.path("task").asText());
    assertEquals(FetchTool.NAME, evidence.path("grantedTool").asText());
    assertEquals(url, evidence.at("/intent/operation/url").asText());
    assertTrue(evidence.at("/intent/exactSearchResult").asBoolean());
    assertEquals("previous-release", evidence.at("/intent/history/0/auditId").asText());
    assertEquals("Wollert districts", evidence.at("/intent/history/0/query").asText());
    assertEquals(url, evidence.at("/intent/history/0/hits/0/url").asText());
    assertEquals("Thomastown results", evidence.at("/intent/history/0/hits/0/title").asText());
    assertEquals(snippet, evidence.at("/intent/history/0/hits/0/snippet").asText());
  }
}
