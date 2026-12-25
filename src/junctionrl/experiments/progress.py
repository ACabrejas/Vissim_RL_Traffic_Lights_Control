"""Attempt-scoped training observations for the local Workbench."""

from datetime import datetime, timezone
import os
import re
from time import monotonic

from .storage import write_json


class TrainingProgress:
    """Publish live activity without advancing the durable checkpoint."""

    def __init__(self, directory, attempt, seed, requested_episodes, checkpoint):
        self.path = directory / f"progress-{attempt}.json"
        self.attempt = attempt
        self.seed = seed
        self.requested_episodes = requested_episodes
        self.committed_episodes = checkpoint["completed_episodes"] if checkpoint else 0
        self.committed_decisions = checkpoint["decisions"] if checkpoint else 0
        self.initial_decisions = self.committed_decisions
        self.started = monotonic()
        self.next_write = None

    @classmethod
    def for_local_attempt(cls, directory, seed, requested_episodes, checkpoint):
        attempt = os.environ.get("JUNCTIONRL_LOCAL_ATTEMPT", "")
        if re.fullmatch("[0-9a-f]{32}", attempt):
            return cls(directory, attempt, seed, requested_episodes, checkpoint)
        return None

    def publish(self, completed, decisions, episode_decisions, *, committed=False, finished=False):
        now = monotonic()
        if committed:
            self.committed_episodes = completed
            self.committed_decisions = decisions
        if not committed and not finished and self.next_write is not None and now < self.next_write:
            return
        self.next_write = now + 2
        row = dict(
            schemaVersion=1, attemptId=self.attempt, policySeed=self.seed,
            updatedAt=datetime.now(timezone.utc).isoformat(),
            state="completed" if finished else "training",
            requestedEpisodes=self.requested_episodes, completedEpisodes=completed,
            currentEpisode=None if finished else completed + 1,
            currentEpisodeDecisions=episode_decisions, decisions=decisions,
            committedEpisodes=self.committed_episodes, committedDecisions=self.committed_decisions,
            attemptDecisionsPerSecond=(max(0, decisions - self.initial_decisions) / (now - self.started)
                                       if now - self.started >= 1 else None),
        )
        try:
            write_json(self.path, row)
        except OSError:
            # The durable checkpoint and job status remain authoritative if
            # this observation cannot be published.
            pass

    def finish(self, checkpoint):
        self.publish(checkpoint["completed_episodes"], checkpoint["decisions"],
                     checkpoint["partial_episode_decisions"], committed=True, finished=True)
