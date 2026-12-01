"""python examples/upload_video.py demo.mp4 "A 30-second demo"

Uses the async client: the video goes up in parts, read from disk as it goes.
"""

import asyncio
import sys

from socialmcp import AsyncSocialMCP


async def main(path: str, alt: str) -> None:
    async with AsyncSocialMCP() as social:
        video = await social.media.upload(path, alt=alt)
        post = await social.posts.create(
            parts=[{"text": "New feature, quick demo 👇", "media_ids": [video.id]}],
            posting_time="next",
        )
        print(f"Scheduled {post.id} for {post.scheduled_at}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
