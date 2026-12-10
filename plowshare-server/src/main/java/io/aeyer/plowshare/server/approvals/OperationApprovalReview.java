package io.aeyer.plowshare.server.approvals;

import io.aeyer.plowshare.server.files.FileProvider.PersonalWorkspace;
import java.time.Duration;
import java.util.List;
import java.util.Objects;
import java.util.Optional;

/** Per-run operation review, followed by a fresh publication fence immediately before execution. */
public interface OperationApprovalReview {
  record Request(
      String project,
      String provider,
      List<String> argv,
      String cwd,
      String stdin,
      String call,
      ApprovalPolicy.Kind kind,
      List<String> paths,
      Optional<PersonalWorkspace> personalWorkspace,
      boolean securityFileMutation,
      String canonicalFile,
      Duration commandTimeout) {
    public Request(
        String project,
        String provider,
        List<String> argv,
        String cwd,
        String stdin,
        String call,
        ApprovalPolicy.Kind kind,
        List<String> paths,
        Optional<PersonalWorkspace> personalWorkspace,
        boolean securityFileMutation) {
      this(
          project,
          provider,
          argv,
          cwd,
          stdin,
          call,
          kind,
          paths,
          personalWorkspace,
          securityFileMutation,
          null,
          null);
    }

    public Request(
        String project,
        String provider,
        List<String> argv,
        String cwd,
        String stdin,
        String call,
        ApprovalPolicy.Kind kind,
        List<String> paths,
        Optional<PersonalWorkspace> personalWorkspace) {
      this(project, provider, argv, cwd, stdin, call, kind, paths, personalWorkspace, false);
    }

    public Request(
        String project, String provider, List<String> argv, String cwd, String stdin, String call) {
      this(
          project,
          provider,
          argv,
          cwd,
          stdin,
          call,
          ApprovalPolicy.Kind.COMMAND,
          List.of(),
          Optional.empty(),
          false);
    }

    public Request {
      if (canonicalFile != null
          && (kind == ApprovalPolicy.Kind.COMMAND
              || paths.isEmpty()
              || !paths.getFirst().equals(canonicalFile)))
        throw new IllegalArgumentException(
            "File review history needs one verified canonical target");
      if (commandTimeout != null
          && (kind != ApprovalPolicy.Kind.COMMAND || !commandTimeout.isPositive()))
        throw new IllegalArgumentException(
            "Command review history needs an exact positive timeout");
      paths = List.copyOf(paths);
      argv = List.copyOf(argv);
      Objects.requireNonNull(personalWorkspace);
      if (personalWorkspace.isPresent()
          && kind != ApprovalPolicy.Kind.FILE_READ
          && kind != ApprovalPolicy.Kind.FILE_WRITE)
        throw new IllegalArgumentException(
            "Personal workspace review evidence applies only to file reads and edits");
      if (securityFileMutation
          && (kind == ApprovalPolicy.Kind.COMMAND || kind == ApprovalPolicy.Kind.FILE_READ))
        throw new IllegalArgumentException("Security file mutation requires a direct file change");
    }
  }

  ApprovalReviews.Decision review(Request request, ApprovalReviews.Consent consent);

  /**
   * Only the retained human-consent path may use this method, after its exact grant is consumed.
   */
  void humanOverride(Request request);

  default void humanOverride(Request request, String approval) {
    humanOverride(request);
  }

  /** Accepts only the server-authored clearance retained with the exact file approval. */
  default void humanOverride(Request request, String approval, boolean securityEditVerified) {
    humanOverride(request, approval);
  }

  /**
   * Rejects expired policy generations and new deterministic prohibitions before provider effects.
   */
  void requireCurrent(Request request);

  /** Only the execution owner supplies this observation after the provider confirmed success. */
  default void completed(Request request) {}
}
