# Changelog

## Unreleased

- X Articles: `posts.create(article={"title": ..., "cover": ...}, text=...)` publishes the text (Markdown) as a long-form post on X. `article` on a part does the same, for `posts.update` and `overrides`.
- `Post.kind` can be `article`; `NetworkInfo` has `articles` and `documents`; an account's `x` has `allows_articles`.

## 0.1.0

First release: posts (create, list, get, update, cancel, retry, delete), media and video uploads, accounts, networks, posting slots, settings, login links. Sync and async clients, typed responses, typed errors, safe retries with idempotency keys, auto-paging, and `updated_since` to catch every post that changed since you last checked.
