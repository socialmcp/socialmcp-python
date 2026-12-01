"""Put a thread in your next open posting slot."""

from socialmcp import SocialMCP

with SocialMCP() as social:
    post = social.posts.create(
        parts=[
            {"text": "Three things we learned shipping our first 100 releases 🧵"},
            {"text": "1. Small releases are easier to roll back."},
            {"text": "2. Changelogs are marketing. Write them for people."},
            {"text": "3. Post about every release. Nobody sees the ones you don’t."},
        ],
        posting_time="next",
    )
    print(f"Queued for {post.scheduled_at:%A %d %B at %H:%M} UTC")
