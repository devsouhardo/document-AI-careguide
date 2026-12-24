# Sign-in and privacy

People sign in with [Clerk](https://clerk.com). The website sends Clerk's session token with every call, and the API works out who is asking from that token alone.

## The token

[`app/auth/token.py`](../api/app/auth/token.py) accepts a token only if Clerk signed it, it hasn't expired, it comes from our Clerk app, and it was made for our website. Anything else gets `401`. If Clerk's public keys can't be fetched, the answer is `503`: a check that couldn't run is never a pass.

The owner is the token's `sub`. No endpoint reads an owner from the address, the body or a header.

Agents don't have such a token. `/mcp` takes a [personal access key](mcp.md#keys) instead, and is the only address that does. A key opens nothing else, so it can't make another key.

## Adding an endpoint

1. Put it on a router that `private` includes in [`app/main.py`](../api/app/main.py), so it needs a token.
2. Take `owner: Owner`, and get records with `load(db, table, id, owner)` from [`app/auth`](../api/app/auth/owner.py). Someone else's record and one that doesn't exist both give `404`, so nobody can test which IDs are real.
3. Add it to `PRIVATE` in [`tests/test_auth.py`](../api/tests/test_auth.py). Tests fail for an endpoint that isn't listed, and call every listed one without a token, with bad tokens and as a second person. `BY_KEY` lists what takes an access key instead.

The database is the second line of defence: a row can't point at another person's document. See [database.md](database.md).

## The live site uses Clerk's development mode

A production Clerk app needs a domain we own, and the site is on `workers.dev`. Development mode shows a small "Development mode" note and allows 100 accounts.
