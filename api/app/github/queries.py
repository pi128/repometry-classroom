"""GraphQL documents.

Kept as module constants rather than built by string concatenation, so the query
that runs is the query you can read, paste into GitHub's Explorer, and cost.

`PULL_REQUESTS` asks for reviews and timeline events alongside each pull request.
The spike measured that costing nothing extra: at page size 50, adding both
multiplied nodeCount by 31 and left the cost at 1 point. Cost tracks page size,
not node count. See `docs/github-api-findings.md` section 3.

Ordering is UPDATED_AT descending, because `/pulls` silently ignores `since` and
an incremental sync therefore has to page from the most recently touched and stop
once it reaches records older than the last successful run.

Every nested connection asks for its own `pageInfo.hasNextPage`. That is how a
pull request with more reviews than one page can hold is noticed rather than
quietly truncated -- sixty reviews fetched fifty at a time would otherwise lose
ten and report the loss as a smaller number.

`totalCount` is requested too, but is deliberately **not** what decides
truncation. On `timelineItems` it counts every event on the pull request, not
only the `itemTypes` asked for, so comparing it against the nodes returned marks
almost every pull request as truncated. Real recorded data is what surfaced that;
hand-written fixtures had agreed with the wrong assumption.
"""

ACTOR_FRAGMENT = """
fragment actorFields on Actor {
  __typename
  login
  avatarUrl
  ... on User { id }
  ... on Bot { id }
  ... on Organization { id }
}
"""

PULL_REQUESTS = (
    ACTOR_FRAGMENT
    + """
query PullRequests(
  $owner: String!
  $name: String!
  $first: Int!
  $after: String
  $reviews: Int!
  $timeline: Int!
) {
  rateLimit { limit cost remaining resetAt nodeCount }
  repository(owner: $owner, name: $name) {
    pullRequests(first: $first, after: $after, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id
        number
        state
        isDraft
        createdAt
        updatedAt
        mergedAt
        closedAt
        additions
        deletions
        changedFiles
        author { ...actorFields }
        reviews(first: $reviews) {
          totalCount
          pageInfo { hasNextPage }
          nodes {
            id
            state
            submittedAt
            author { ...actorFields }
          }
        }
        timelineItems(
          first: $timeline
          itemTypes: [READY_FOR_REVIEW_EVENT, REVIEW_REQUESTED_EVENT, REVIEW_REQUEST_REMOVED_EVENT]
        ) {
          totalCount
          pageInfo { hasNextPage }
          nodes {
            __typename
            ... on ReadyForReviewEvent { id createdAt }
            ... on ReviewRequestedEvent {
              id
              createdAt
              requestedReviewer { ...actorFields }
            }
            ... on ReviewRequestRemovedEvent {
              id
              createdAt
              requestedReviewer { ...actorFields }
            }
          }
        }
      }
    }
  }
}
"""
)
