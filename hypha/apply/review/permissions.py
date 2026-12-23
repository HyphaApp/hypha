from hypha.apply.funds.permissions import can_view_submission, is_submission_applicant


def has_access_to_reviews(user, submission):
    """Reviews are only accessible while the submission itself is.

    Reviewer access to submissions can be limited in the Reviewer Settings. A
    reviewer that loses access to a submission also loses access to the reviews
    on it, including their own.
    """
    if user.is_apply_staff:
        return True

    submission_view, _ = can_view_submission(user, submission)
    return submission_view


def can_review_submission(user, submission):
    """Can the user create, or continue a draft of, their review of the submission."""
    return (
        has_access_to_reviews(user, submission)
        and submission.phase.permissions.can_review(user)
        and submission.has_permission_to_review(user)
    )


def can_view_others_review(user, review):
    """Can the user, who is not staff, see this review written by someone else."""
    submission = review.submission
    if (
        review.is_draft
        or not review.reviewer_visibility
        or not has_access_to_reviews(user, submission)
        or is_submission_applicant(user, submission)
        or submission.reviews_hidden_from(user)
    ):
        return False

    return user.is_reviewer or (
        user.is_community_reviewer and submission.community_review
    )


def can_give_opinion(user, review):
    """Can the user agree or disagree with the review.

    Reviewers either agree with someone else's review or submit their own, never
    both. Disagreeing is followed by writing their own review. Draft reviews
    can still change, so nobody gives an opinion on them.
    """
    if review.is_draft:
        return False

    if user.is_apply_staff:
        return True

    return (
        user != review.author.reviewer
        and can_view_others_review(user, review)
        and not review.submission.reviews.by_user(user).exists()
    )
