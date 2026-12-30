# Spec: Album Queue UI — V1

## Objective

Add a separate "Queue" UI to the existing SpotifyRandomAlbum web app that lets the user:

1. **Manage multiple playlists** — create, select, and delete named playlists.
2. **Browse** their saved (liked) Spotify albums in a grid and **add albums** to a chosen playlist.
3. View a playlist as **collapsible album groups** (each album expands to show its tracks).
4. **Remove individual tracks** from an album, or remove the whole album.
5. **Start playback**: a random album from the playlist is queued to Spotify.
6. **Auto-advance**: when the current album finishes, another random unplayed album is queued. Loops forever (resets played flags when all are played).

Success looks like: user creates a playlist, browses their library, adds several albums, prunes individual tracks, clicks Start, and music plays album-by-album in random order without further interaction. Playlists persist across logins (DB-backed).

**The existing UI is untouched** — all changes are additive only.

## Tech Stack

- Django 6.x + django-htmx (existing)
- HTMX 1.9.x for dynamic interactions (existing pattern)
- **DB-backed models** — `Playlist`, `PlaylistAlbum`, `PlaylistTrack` with FK to `django.contrib.auth.models.User`
- Native `<details>` for collapsible albums — no JS needed
- Spotify Web API via spotipy (existing client)

## Commands

```bash
python manage.py test web --verbosity=2
python manage.py makemigrations web
python manage.py migrate
python manage.py runserver
python manage.py check
```

## Project Structure

```
web/
  models.py                 → Playlist, PlaylistAlbum, PlaylistTrack
  migrations/               → new migration
  views.py                  → new views appended (existing views unchanged)
  urls.py                   → new routes appended
  admin.py                  → register new models
  templates/
    base.html               → add "Queue" nav link (additive)
    playlist_list.html      → NEW: list of user's playlists + create form
    browse_albums.html      → NEW: full page, saved albums grid with add buttons
    album_queue.html        → NEW: full page, collapsible queue + now-playing
    fragments:
      playlist_list_fragment.html
      browse_grid_fragment.html
      queue_fragment.html
      queue_album_item.html
  static/web/css/style.css  → new styles appended
spotify_logic/album.py       → get_saved_albums_list, get_album_tracks,
                              get_current_playback, playback_is_on_album
web/tests/test_views.py     → new TestCase classes appended
web/tests/test_library.py   → new tests for spotify_logic helpers
spec/SPEC-album-queue-ui.md
mockups/                    → UI mockups
```

## Data Model

```python
class Playlist(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='playlists')
    name = models.CharField(max_length=255)
    current_album_id = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class PlaylistAlbum(models.Model):
    playlist = models.ForeignKey(Playlist, on_delete=models.CASCADE, related_name='albums')
    album_id = models.CharField(max_length=255)        # Spotify album ID
    album_name = models.CharField(max_length=512)
    artist_name = models.CharField(max_length=512)
    art_url = models.URLField(max_length=2048, blank=True)
    position = models.PositiveIntegerField(default=0)
    played = models.BooleanField(default=False)
    class Meta:
        unique_together = ('playlist', 'album_id')
        ordering = ['position']

class PlaylistTrack(models.Model):
    album = models.ForeignKey(PlaylistAlbum, on_delete=models.CASCADE, related_name='tracks')
    track_id = models.CharField(max_length=255)          # Spotify track ID
    name = models.CharField(max_length=512)
    uri = models.CharField(max_length=255)               # spotify:track:xxx
    track_number = models.PositiveIntegerField(default=0)
    class Meta:
        unique_together = ('album', 'track_id')
        ordering = ['track_number']
```

When an album is added to a playlist, its tracks are fetched from Spotify and stored as `PlaylistTrack` rows. Removing a track deletes the row. Removing an album cascades to its tracks.

**User linking:** `ensure_django_user(request)` — if not authenticated, fetches `client.me()['id']`, `User.objects.get_or_create(username=spotify_id)`, `auth.login()`. Called at the start of each new queue view. Existing `login`/`callback` views unchanged.

## Views & Routes

All routes prefixed with `/queue/`:

| Route | Method | View | Purpose |
|---|---|---|---|
| `/queue/` | GET | `playlist_list` | List user's playlists + create-new form |
| `/queue/create/` | POST | `create_playlist` | Create a new playlist, redirect to its queue page |
| `/queue/<int:pk>/delete/` | POST | `delete_playlist` | Delete a playlist, redirect to list |
| `/queue/<int:pk>/` | GET | `album_queue` | Queue page for playlist pk: collapsible albums + now-playing + controls |
| `/queue/<int:pk>/browse/` | GET | `browse_albums` | Saved albums grid with add-to-this-playlist buttons |
| `/queue/<int:pk>/add/<album_id>/` | POST | `add_to_queue` | Add album + tracks to playlist; returns updated browse fragment |
| `/queue/<int:pk>/remove-album/<album_id>/` | POST | `remove_album` | Remove album (cascades tracks); returns updated queue fragment |
| `/queue/<int:pk>/remove-track/<track_id>/` | POST | `remove_track` | Remove a single track; returns updated album item fragment |
| `/queue/<int:pk>/clear/` | POST | `clear_queue` | Remove all albums from playlist; returns updated queue fragment |
| `/queue/<int:pk>/start/` | POST | `start_playback` | Pick random unplayed album, queue its tracks to Spotify, set `current_album_id` |
| `/queue/<int:pk>/check/` | GET | `check_playback` | HTMX poll (every 5s): advance to next random album if current is done |

## Behavior Details

### Playlist List (`/queue/`)
- Shows all of the user's playlists as cards (name, album count, created date).
- "+ New Playlist" form (name input + submit) → POST to `/queue/create/`.
- Each card links to `/queue/<pk>/` and has a delete button.

### Browse (`/queue/<pk>/browse/`)
- Fetches all saved albums via `client.current_user_saved_albums()` (paginated).
- Each album card: cover, name, artist, "+ Add" or "✓ In Queue" button.
- Sub-nav shows: "Browse" | "My Queue" (link to `/queue/<pk>/`), and playlist name.

### Queue (`/queue/<pk>/`)
- "Now Playing" banner if `current_album_id` set.
- Controls: Start Playback, Clear Queue, album/played counts.
- Collapsible `<details>` per album:
  - `<summary>`: thumbnail, album name, artist, track count, remove-album (✕) button
  - Expanded: ordered track list, each track has a small ✕ to remove that track
- Hidden HTMX poll element (`hx-trigger="every 5s"`) when `current_album_id` is set → `/queue/<pk>/check/`.

### Playback Advance (`check_playback`)
1. `current_playback()` from Spotify.
2. If still on `current_album_id` → no change.
3. If not → pick next random unplayed album, queue its tracks, update `current_album_id`, mark old played.
4. If all played → reset all `played=False`, pick again (loops forever).

### Random Selection
- `random.choice()` on playlist albums where `played=False`.

## Code Style

- Existing patterns: `@require_http_methods`, `spotify(request)`, HTMX partials.
- DB helpers in `views.py`: `ensure_django_user(request)`, `get_playlist_or_404(user, pk)`.
- Templates extend `base.html`; fragments are standalone divs.
- CSS appended to `style.css` (same dark theme).

## Testing Strategy

- `TestCase` for DB-touching view tests; `SimpleTestCase` for pure logic. Mock Spotify client.
- Test models: creation, cascades, unique constraints, ordering.
- Test `ensure_django_user`, playlist CRUD, add/remove album/track, start, check-advance.
- Test `playback_is_on_album`, `get_saved_albums_list` in `test_library.py`.
- All existing tests must pass unchanged.

## Boundaries

- **Always**: run tests after changes; make migrations; keep existing tests green; existing UI untouched.
- **Ask first**: new Python dependencies; changing existing views.
- **Never**: store Spotify tokens in DB; modify existing views/templates behavior.

## Success Criteria

- [ ] Models + migration applied
- [ ] `/queue/` lists playlists, create/delete works
- [ ] `/queue/<pk>/browse/` shows saved albums with add buttons
- [ ] Adding album creates PlaylistAlbum + PlaylistTrack rows
- [ ] `/queue/<pk>/` shows collapsible albums with removable tracks
- [ ] Remove track deletes single PlaylistTrack; remove album cascades
- [ ] Start queues random album's tracks to Spotify
- [ ] 5s poll auto-advances when album finishes; loops forever
- [ ] Playlists persist across sessions
- [ ] Existing UI unchanged; all existing tests pass; new tests pass
- [ ] `python manage.py check` passes

## Out of Scope (Deferred)

- Drag-and-drop reordering of albums/tracks
- Browsing albums from followed artists (saved albums only)
- Shuffle within albums
- Track-level progress display during playback
- Sharing playlists between users
