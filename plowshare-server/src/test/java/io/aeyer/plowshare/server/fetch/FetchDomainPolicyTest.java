package io.aeyer.plowshare.server.fetch;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.verifyNoMoreInteractions;

import io.aeyer.plowshare.server.search.SearchProperties;
import java.time.Clock;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.bind.Bindable;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.boot.context.properties.source.MapConfigurationPropertySource;

class FetchDomainPolicyTest {
  @Test
  void indexed_deployment_properties_bind_domain_and_reason() {
    var source =
        new MapConfigurationPropertySource(
            Map.of(
                "plowshare.fetch.denied-domains[0].domain", "malware.example",
                "plowshare.fetch.denied-domains[0].reason", "Malware distribution"));
    var props =
        new Binder(source).bind("plowshare.fetch", Bindable.of(FetchProperties.class)).get();
    assertEquals(
        Optional.of("Malware distribution"),
        props.domainPolicy().denial("https://img.malware.example/p"));
  }

  @Test
  void canonical_dns_labels_match_the_most_specific_rule() {
    var policy =
        new FetchDomainPolicy(
            List.of(
                new FetchDomainPolicy.Rule("Bücher.example.", "parent"),
                new FetchDomainPolicy.Rule("news.xn--bcher-kva.example", "child")));
    assertEquals(Optional.of("parent"), policy.denial("https://XN--BCHER-KVA.example.:443/path"));
    assertEquals(Optional.of("child"), policy.denial("https://a.news.bücher.example/a"));
    assertEquals(Optional.empty(), policy.denial("https://xn--bcher-kva.example.good.example/"));
    assertEquals(Optional.empty(), policy.denial("https://good.example/xn--bcher-kva.example"));
    assertThrows(
        IllegalArgumentException.class,
        () -> new FetchDomainPolicy.Rule("https://bad.example/a", "bad"));
    assertThrows(
        IllegalArgumentException.class,
        () -> new FetchDomainPolicy.Rule("bad.example", "line\nbreak"));
  }

  @Test
  void security_rules_apply_before_cache_lookup_and_disallow_legacy_redirect_results() {
    var props = new FetchProperties();
    props.setDeniedDomains(List.of(new FetchDomainPolicy.Rule("bad.example", "malware")));
    var store = mock(FetchedPageStore.class);
    var fetcher = mock(PageFetcher.class);
    var service =
        new FetchService(fetcher, store, props, new SearchProperties(), Clock.systemUTC());
    assertNotNull(service.read("https://bad.example/", 100).refusal());
    verifyNoInteractions(store, fetcher);
    String url = "https://good.example/";
    String prior = UrlKey.of(url);
    assertNotEquals(prior, props.domainPolicy().scope(prior));
    assertNotNull(service.read(url, 100).refusal());
    verify(store).find(props.domainPolicy().scope(prior));
    verifyNoMoreInteractions(store, fetcher);
  }
}
