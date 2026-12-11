# enclose.horse API

The base URL is `https://api.enclose.horse/api`. Everything below was seen working on 2026-12-10,
from inside a page loaded at `https://enclose.horse`.

## Calling it

Run `fetch()` inside the page, so the request has the site's origin. Direct HTTP from Python is
refused (see README).

```python
JS = """async ([url, opts]) => {
  const r = await fetch(url, opts || {});
  return {status: r.status, body: await r.json()};
}"""
page.goto("https://enclose.horse", wait_until="domcontentloaded")
res = page.evaluate(JS, ["https://api.enclose.horse/api/daily/2025-12-30", None])
```

Calls tied to a player send the header `x-player-id: <localStorage.fencing_player_id>`.

## Read endpoints

| Endpoint | Returns |
|---|---|
| `GET /boot` | `dailyLevels[]`: `{id, date, dayNumber, name, optimalScore, bonusType, bonusId, bonusOptimalScore}`, every daily including tomorrow's. `weeklyLevels[]`: `{id, date, weekNumber, name, optimalScore}`. No maps. |
| `GET /daily/{YYYY-MM-DD}` | `{id, map, budget, name, description, creatorName, playCount, createdAt, isDaily, dailyDate, dayNumber, hasBonus, bonusType, optimalScore}`. A future date returns 403. |
| `GET /weekly/{YYYY-MM-DD}` | Same shape, with `isWeekly`, `weeklyDate` and `weekNumber`. The date is the week's start. |
| `GET /daily/bonus/{dailyId}` | The bonus puzzle: `{id, map, budget, bonusType, optimalScore}`. |
| `GET /levels/{id}` | Any level by id (daily, weekly, bonus or community): `map` and `budget`, but **no** `optimalScore`. |
| `GET /archive?tab={daily\|weekly\|bonus}&page=N&limit=24&before=YYYY-MM-DD` | `{items[], total, page, hasMore}`. Each item is `{id, date, map, budget, optimalScore, name, creatorName, bonusType, number}`, newest first. **This is the best bulk source.** |
| `GET /levels/{id}/stats` | `{levelId, totalSubmissions, histogram[{minScore,maxScore,count}], leaderboard[{id, rank, playerName, isYou, score, wallsUsed, createdAt}]}`. Leaderboard `id`s are submission ids. |
| `GET /levels/submission/{submissionId}` | `{id, wallData, score, playerName}`. For decoding `wallData`, see MAP_FORMAT.md. |

`bonusType` is one of `null`, `lovebirds`, `loversquarrel`, `bitterdivorce`, `costlywalls` or
`lavagates`. The counts of each across the 347 dailies so far:

| `bonusType` | Dailies |
|---|---|
| none | 129 |
| costlywalls | 77 |
| lovebirds | 74 |
| loversquarrel | 50 |
| bitterdivorce | 17 |

## Write endpoints

| Endpoint | Body | Returns |
|---|---|---|
| `POST /levels/{id}/submit` | `{"walls": [idx, ...], "name": "", "isEasy": false}` | `{submissionId, score, wallsUsed, rank, percentile, isNewPersonalBest, stats}` |

The `walls` field is a list of flat indices into the site map, `row * cols + col`, with no border.
The server computes the score.

Other endpoints exist in the client and weren't touched. Many need an admin login:
- player identity and votes: `PATCH /player/name` and `POST /community/levels/{id}/vote`;
- cross-device sync: `/sync/*`;
- creating levels: `POST /levels`, `/daily/create` and `/weekly/create`;
- solving: `/admin/solve`.

## Where these were found

The client is ES-module chunks under `https://enclose.horse/bundles/`:
- the API wrapper, with `vt` = submit and `yt` = fetch submission, is in `chunk-LVMTPFGQ.js`;
- the map parser and writer are in `chunk-IYOWNLRM.js`;
- the bonus-mode definitions, including ASP solver rules, are in `chunk-MWQEWUK3.js`.

Chunk names change with each deploy.

The page also sets these globals: `__LEVEL__` (the current puzzle), `__DAILY_LEVELS__`,
`__WEEKLY_LEVELS__`, `__DAILY_MODE__` and `__COMMUNITY_PICK__`.
