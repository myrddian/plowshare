package io.aeyer.plowshare.server.agents;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.same;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.databind.json.JsonMapper;
import io.aeyer.plowshare.protocol.Home;
import io.aeyer.plowshare.protocol.search.Hit;
import io.aeyer.plowshare.protocol.search.SearchPage;
import io.aeyer.plowshare.server.agents.WebToolReviews.Context;
import io.aeyer.plowshare.server.agents.WebToolReviews.Gate;
import io.aeyer.plowshare.server.agents.WebToolReviews.Intent;
import io.aeyer.plowshare.server.agents.WebToolReviews.Policy;
import io.aeyer.plowshare.server.approvals.ReviewInference;
import io.aeyer.plowshare.server.approvals.ReviewInferenceFactory;
import io.aeyer.plowshare.server.approvals.ReviewWork;
import io.aeyer.plowshare.server.approvals.RunApproval;
import io.aeyer.plowshare.server.approvals.WebApproval;
import io.aeyer.plowshare.server.fetch.FetchDomainPolicy;
import io.aeyer.plowshare.server.hooks.Deadline;
import io.aeyer.plowshare.server.hooks.ToolPre;
import io.aeyer.plowshare.server.search.SearchService;
import io.aeyer.plowshare.server.security.FilteringProperties;
import io.aeyer.plowshare.server.security.LocalTextFilter;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.ObjectProvider;

class ModelWebToolReviewsTest {
  private final ReviewInferenceFactory admissions = mock();
  private final ReviewInference inference = mock();

  private final AgentDefinition reviewer = mock();

  private ModelWebToolReviews reviews() {
    ObjectProvider<GlobalAgentDefinitions> globals = mock();
    ObjectProvider<AgentRegistry> seeds = mock();
    AgentRegistry registry = mock();
    when(seeds.getIfAvailable()).thenReturn(registry);
    when(registry.get("security_reviewer")).thenReturn(reviewer);
    return new ModelWebToolReviews(admissions, globals, seeds, mock(), mock(), mock());
  }

  @ParameterizedTest
  @CsvSource({
    "Woolworths online store back online update 12 December 2026 cyber attack, PUBLIC, ALLOW",
    "'\"2027 Dataleaks\" health providers ransom deadline published data', PUBLIC, ALLOW",
    "Australia cyber attacks latest news Woolworths Dataleaks health ransom update, PUBLIC, ALLOW",
    "internal acquisition draft customer list, CONSENT_REQUIRED, ASK_HUMAN",
    "unreleased project codename, PROHIBITED, DENY",
    "contact private.person@example.org, LOCAL_BLOCK, DENY"
  })
  void search_gate_uses_outbound_disclosure_even_when_the_latest_task_has_a_different_focus(
      String query, String classification, Gate expected) throws Exception {
    var reviews = spy(reviews());
    doReturn(new Policy("", "", "revision")).when(reviews).policy(any(), any(), any());
    var context =
        new Context(
            "Yeah chase it up - to me what is interesting is FRAMEWORK .NET",
            "personal",
            "farnsworth",
            "reasoning",
            "owner",
            "conversation",
            mock(),
            mock(),
            mock(),
            () -> {});
    when(admissions.withinWeb(
            context.authority(), context.budget(), context.usage(), context.requireCurrent()))
        .thenReturn(inference);
    when(inference.consult(any(), anyString(), anyString(), any()))
        .thenAnswer(
            call -> {
              var evidence = new JsonMapper().readTree((String) call.getArgument(2));
              assertEquals(query, evidence.at("/intent/operation/query").asText());
              assertEquals(SearchTool.NAME, evidence.path("grantedTool").asText());
              return "{\"classification\":\""
                  + classification
                  + "\",\"reason\":\"Outbound data assessed.\"}";
            });
    var filters = new FilteringProperties();
    filters.setPatterns(
        List.of(new FilteringProperties.PatternPolicy("email", FilteringProperties.Action.BLOCK)));
    SearchService provider = mock();
    when(provider.search(eq(query), eq(10), eq(30), eq(1), any()))
        .thenReturn(new SearchPage(List.of(), 1, 10, 0, false, null));
    Function<WebApproval, RunApproval> ask = mock();
    var tool =
        new WebToolSecurity(
                reviews,
                new LocalTextFilter(filters),
                Duration.ofSeconds(20),
                Duration.ofMinutes(2),
                FetchDomainPolicy.empty())
            .within(context, () -> false, ignored -> {}, ask, ignored -> false)
            .wrap(new SearchTool(provider));
    String arguments = new JsonMapper().writeValueAsString(Map.of("query", query));
    var home = Home.of("personal");
    tool.calledAs("search");
    var gate = tool.gate(arguments, home, mock(), (ctx, input) -> ToolPre.allowed(input));
    assertEquals(expected != Gate.ALLOW, gate.isDenied());
    if (expected == Gate.ALLOW) {
      tool.run(arguments, home);
      verify(provider).search(eq(query), eq(10), eq(30), eq(1), any());
    } else verifyNoInteractions(provider);
    if ("LOCAL_BLOCK".equals(classification)) {
      assertTrue(gate.denied().contains("Remove the protected data"));
      assertFalse(gate.denied().contains(query));
    } else if (expected != Gate.ALLOW) {
      assertTrue(gate.denied().contains("Outbound data assessed."));
    }
    if (expected == Gate.ASK_HUMAN) verify(ask).apply(any());
    else verify(ask, never()).apply(any());
    if ("LOCAL_BLOCK".equals(classification)) verifyNoInteractions(inference);
  }

  @Test
  void production_review_serializes_released_evidence_as_data_and_reads_the_decision_basis()
      throws Exception {
    var reviews = reviews();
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
