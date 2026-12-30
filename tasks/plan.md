# Plan: Split Album Queue UI into Separate PRs

Source spec: `spec/SPEC-album-queue-ui.md`
Current state: one commit `83798df` on `feature/album-queue-ui` with 21 files.

## Overview

Split the monolithic commit into 5 sequential PRs, each a vertical slice with
distinct functionality, each independently mergeable and leaving the app in a
working state. PRs must merge in order (each depends on the previous).

## Dependency Graph

```
PR1: Data layer (models, migration, spotify_logic helpers, spec, mockups)
  │
  ├── PR2: Playlist CRUD UI (nav link, list/create/delete)
  │     │
  │     ├── PR3: Browse + add albums to playlist
  │     │     │
  │     │     └── PR4: Queue view (collapsible albums, remove album/track, clear)
  │     │           │
  │     │           └── PR5: Playback (start random album + 5s auto-advance poll)
```

## PRs

### PR1 — `feature/queue-data-layer`
**Foundation: DB models + spotify_logic helpers + spec/mockups**

| File | Change |
|---|---|
| `web/models.py` | Playlist, PlaylistAlbum, PlaylistTrack |
| `web/migrations/0003_initial.py` | Migration |
| `web/admin.py` | Register models |
| `spotify_logic/album.py` | +get_saved_albums_list, get_album_tracks, get_current_playback, playback_is_on_album, queue_uris |
| `web/tests/test_library.py` | Tests for new helpers |
| `spec/SPEC-album-queue-ui.md` | Spec |
| `mockups/` | UI mockups |

Acceptance: `manage.py check` passes, `makemigrations --check` clean, all tests pass.
Scope: ~6 files, no UI.

### PR2 — `feature/queue-playlist-crud`
**Playlist management UI: nav link + list/create/delete**

Depends on PR1.

| File | Change |
|---|---|
| `web/templates/base.html` | +1 line: Queue nav link |
| `web/templates/playlist_list.html` | New: playlist list page |
| `web/views.py` | +ensure_django_user, get_user_playlist, playlist_list, create_playlist, delete_playlist |
| `web/urls.py` | +/queue/, /queue/create/, /queue/<pk>/delete/ |
| `web/static/web/css/style.css` | +playlist-card, create-form, page-header styles |
| `web/tests/test_views.py` | +QueueModelTests, playlist CRUD view tests, route tests |

Acceptance: User can see /queue/, create a playlist, open it (empty), delete it. All tests pass.
Scope: ~6 files.

### PR3 — `feature/queue-browse-add`
**Browse saved albums + add to playlist**

Depends on PR2.

| File | Change |
|---|---|
| `web/templates/browse_albums.html` | New: browse page |
| `web/templates/browse_card_fragment.html` | New: HTMX card partial |
| `web/views.py` | +browse_albums, add_to_queue, _album_card_context |
| `web/urls.py` | +/queue/<pk>/browse/, /queue/<pk>/add/<album_id>/ |
| `web/static/web/css/style.css` | +album-card, btn-add/btn-added, subnav, queue-badge styles |
| `web/tests/test_views.py` | +browse + add tests |

Acceptance: User can browse saved albums, click Add, album+tracks appear in DB. All tests pass.
Scope: ~6 files.

### PR4 — `feature/queue-album-management`
**Queue view: collapsible albums, remove album/track, clear**

Depends on PR3.

| File | Change |
|---|---|
| `web/templates/album_queue.html` | New: queue page |
| `web/templates/queue_fragment.html` | New: HTMX queue content partial |
| `web/templates/queue_album_item.html` | New: HTMX collapsible album item |
| `web/views.py` | +album_queue, remove_album, remove_track, clear_queue |
| `web/urls.py` | +/queue/<pk>/, remove-album, remove-track, clear |
| `web/static/web/css/style.css` | +album-group, track-list, now-playing, controls styles |
| `web/tests/test_views.py` | +queue view, remove album/track, clear tests |

Acceptance: User sees albums as collapsible groups with tracks, can remove individual tracks, remove whole albums, clear all. All tests pass.
Scope: ~7 files.

### PR5 — `feature/queue-playback`
**Random album playback + auto-advance poll**

Depends on PR4.

| File | Change |
|---|---|
| `web/views.py` | +_pick_next_album, start_playback, check_playback |
| `web/urls.py` | +/queue/<pk>/start/, /queue/<pk>/check/ |
| `web/templates/queue_fragment.html` | +now-playing banner + HTMX 5s poll element |
| `web/static/web/css/style.css` | +now-playing, btn-start, played-badge styles |
| `web/tests/test_views.py` | +start_playback, check_playback, _pick_next_album tests |

Acceptance: Start queues a random album's tracks to Spotify; 5s poll auto-advances when album finishes, loops forever. All tests pass.
Scope: ~5 files.

## Execution Order

```
PR1 → merge → PR2 → merge → PR3 → merge → PR4 → merge → PR5
```

Each branch starts from the previous PR's merge commit (or from master after merge).

## How to Split the Existing Commit

From `master`:
1. `git checkout -b feature/queue-data-layer master` → apply PR1 files → commit → push → PR
2. After PR1 merges: `git checkout -b feature/queue-playlist-crud master` → apply PR2 files → commit → push → PR
3. ...and so on for PR3–PR5.

Alternatively, use `git rebase -i` on `feature/album-queue-ui` to split into 5 commits, then branch each.

## Risks

| Risk | Mitigation |
|---|---|
| Merge conflicts in views.py/urls.py/css across PRs (all append to same files) | Sequential PRs, each branch from latest master — no conflicts |
| PR2–PR5 all touch base.html nav link | Only PR2 adds it; later PRs inherit it |
| Tests reference views not yet present in earlier PRs | Each PR includes only its own tests; split test file additions accordingly |
