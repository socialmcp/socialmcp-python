"""python examples/post_now.py "Shipped dark mode today" """

import sys

from socialmcp import SocialMCP

with SocialMCP() as social:
    post = social.posts.create(text=sys.argv[1] if len(sys.argv) > 1 else "Hello from the SocialMCP SDK 👋")
    for target in post.targets:
        print(f"{target.network} ({target.account}): {target.status}")
