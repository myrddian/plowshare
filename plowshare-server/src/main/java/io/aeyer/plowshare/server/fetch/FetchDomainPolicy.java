package io.aeyer.plowshare.server.fetch;

import io.aeyer.plowshare.server.files.FileContents;
import java.net.IDN;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.TreeMap;
import okhttp3.HttpUrl;

/** Deployment-owned DNS prohibitions, applied to an apex and all of its subdomains. */
public final class FetchDomainPolicy {
  /** The reason is operator-authored plain text suitable for the web decision audit. */
  public record Rule(String domain, String reason) {
    public Rule {
      if (domain == null
          || domain.isBlank()
          || reason == null
          || reason.isBlank()
          || reason.length() > 256
          || reason.codePoints().anyMatch(Character::isISOControl)
          || reason.contains("\u2028")
          || reason.contains("\u2029")) {
        throw new IllegalArgumentException(
            "Fetch deny rules require a domain and a single-line reason of at most 256 characters");
      }
      domain = stripRootDot(IDN.toASCII(domain, IDN.USE_STD3_ASCII_RULES)).toLowerCase(Locale.ROOT);
      if (domain.isEmpty() || domain.length() > 253)
        throw new IllegalArgumentException("Invalid blocked fetch domain");
    }
  }

  private final Map<String, String> denied;
  private final String revision;

  public FetchDomainPolicy(List<Rule> rules) {
    var entries = new TreeMap<String, String>();
    for (Rule rule : rules) {
      if (entries.putIfAbsent(rule.domain(), rule.reason()) != null)
        throw new IllegalArgumentException("Duplicate blocked fetch domain: " + rule.domain());
    }
    denied = Map.copyOf(entries);
    var identity = new StringBuilder();
    entries.forEach(
        (domain, reason) -> identity.append(domain).append('\0').append(reason).append('\0'));
    revision = hash(identity.toString());
  }

  public static FetchDomainPolicy empty() {
    return new FetchDomainPolicy(List.of());
  }

  /**
   * Match OkHttp's actual destination host; URL paths, userinfo and port do not affect the rule.
   */
  public Optional<String> denial(String url) {
    if (denied.isEmpty()) return Optional.empty();
    HttpUrl destination = HttpUrl.parse(url);
    return destination == null ? Optional.empty() : denial(destination);
  }

  Optional<String> denial(HttpUrl destination) {
    if (denied.isEmpty()) return Optional.empty();
    String host = stripRootDot(destination.host());
    while (true) {
      String reason = denied.get(host);
      if (reason != null) return Optional.of(reason);
      int boundary = host.indexOf('.');
      if (boundary < 0) return Optional.empty();
      host = host.substring(boundary + 1);
    }
  }

  /** A cached redirect chain or release created with different domain rules needs fresh checks. */
  public String scope(String digest) {
    return denied.isEmpty() ? digest : hash(revision + ":" + digest);
  }

  private static String stripRootDot(String host) {
    return host.endsWith(".") ? host.substring(0, host.length() - 1) : host;
  }

  private static String hash(String text) {
    return FileContents.sha256(text.getBytes(StandardCharsets.UTF_8));
  }
}
