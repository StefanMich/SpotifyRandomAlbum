from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import resolve, reverse

from spotify_logic.client import get_token, token_callback
from web.models import Playlist, PlaylistAlbum, PlaylistTrack
from web.views import (
    Album,
    Mode,
    display_albums,
    prepare_albums,
    prepare_from_playlist,
)


def _album_json(
    album_id: str = 'alb-1',
    name: str = 'Kind of Blue',
    artist: str = 'Miles Davis',
    image: str | None = 'http://cover',
) -> dict:
    images = [] if image is None else [{'url': image}]
    return {
        'id': album_id,
        'name': name,
        'artists': [{'name': artist}] if artist else [],
        'images': images,
    }


def _view_album(
    album_id: str = 'alb-1',
    title: str = 'Kind of Blue',
    artist: str = 'Miles Davis',
    playcount: int | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=album_id,
        title=title,
        artist=artist,
        album_art_url='http://cover',
        playcount=playcount,
    )


@override_settings(
    ALLOWED_HOSTS=['testserver'],
    STATICFILES_STORAGE=(
        'django.contrib.staticfiles.storage.StaticFilesStorage'
    ),
)
class AlbumModelTests(SimpleTestCase):
    def test_album_object_reads_title_artist_and_cover(self) -> None:
        with patch('web.views.get_album_playcount', return_value=4):
            album = Album(_album_json(), 'listener')

        self.assertEqual(album.title, 'Kind of Blue')
        self.assertEqual(album.artist, 'Miles Davis')
        self.assertEqual(album.id, 'alb-1')
        self.assertEqual(album.album_art_url, 'http://cover')
        self.assertEqual(album.playcount, 4)

    def test_missing_cover_and_artist_use_fallbacks(self) -> None:
        payload = _album_json(artist='', image=None)
        with patch('web.views.get_album_playcount', return_value=None):
            album = Album(payload)

        self.assertEqual(album.artist, 'Unknown Artist')
        self.assertIn('no_cover_art.jpg', album.album_art_url)
        self.assertIsNone(album.playcount)

    def test_playlist_track_uses_nested_album_fields(self) -> None:
        payload = {
            'images': [{'url': 'http://track-cover'}],
            'track': {
                'artists': [{'name': 'Track Artist'}],
                'album': {'name': 'Track Album', 'id': 'track-alb'},
            },
        }
        with patch('web.views.get_album_playcount', return_value=None):
            album = Album(payload)

        self.assertEqual(album.title, 'Track Album')
        self.assertEqual(album.id, 'track-alb')
        self.assertEqual(album.artist, 'Track Artist')
        self.assertEqual(album.album_art_url, 'http://track-cover')

    def test_saved_albums_are_weighted_higher(self) -> None:
        albums = [
            _album_json('saved', 'Saved', 'Artist'),
            _album_json('other', 'Other', 'Artist'),
        ]
        seen: dict[str, list[int]] = {}

        def choose(
            population: list[Album],
            weights: list[int],
        ) -> list[Album]:
            seen['weights'] = weights
            return [population[0]]

        with patch(
            'web.views.get_random_artist_album_list',
            return_value=({'name': 'Artist', 'id': 'art'}, albums),
        ), patch(
            'web.views.get_saved_albums',
            return_value=[True, False],
        ), patch(
            'web.views.get_album_playcount',
            return_value=None,
        ), patch(
            'web.views.random.choices',
            side_effect=choose,
        ):
            artist, others, spotlight = prepare_albums(object(), 'listener')

        self.assertEqual(artist, 'Artist')
        self.assertEqual(seen['weights'], [3, 1])
        self.assertEqual(spotlight.id, 'saved')
        self.assertEqual([album.id for album in others], ['other'])

    def test_artist_with_no_albums_is_skipped(self) -> None:
        albums = [_album_json()]
        with patch(
            'web.views.get_random_artist_album_list',
            side_effect=[
                ({'name': 'Empty', 'id': '0'}, []),
                ({'name': 'Miles Davis', 'id': '1'}, albums),
            ],
        ), patch(
            'web.views.get_saved_albums',
            return_value=[False],
        ), patch(
            'web.views.get_album_playcount',
            return_value=None,
        ), patch(
            'web.views.random.choices',
            side_effect=lambda population, weights: [population[0]],
        ):
            artist, others, spotlight = prepare_albums(object())

        self.assertEqual(artist, 'Miles Davis')
        self.assertEqual(spotlight.title, 'Kind of Blue')
        self.assertEqual(others, [])

    def test_playlist_preparation_wraps_each_album(self) -> None:
        spotlight = _album_json('spot', 'Spotlight')
        other = _album_json('other', 'Other')
        with patch(
            'web.views.get_random_album_from_playlist',
            return_value=('Miles Davis', spotlight, [other]),
        ), patch(
            'web.views.get_album_playcount',
            return_value=2,
        ):
            artist, others, album = prepare_from_playlist(
                object(), 'playlist-1', 'listener')

        self.assertEqual(artist, 'Miles Davis')
        self.assertEqual(album.id, 'spot')
        self.assertEqual(album.playcount, 2)
        self.assertEqual([item.id for item in others], ['other'])

    def test_mode_selects_the_album_or_playlist_loader(self) -> None:
        self.assertIs(Mode.ALBUM.func, prepare_albums)
        self.assertIs(Mode('playlist').func, prepare_from_playlist)
        self.assertEqual(Mode.ALBUM.value, 'album')
        with self.assertRaises(ValueError):
            Mode('nope')


@override_settings(
    ALLOWED_HOSTS=['testserver'],
    STATICFILES_STORAGE=(
        'django.contrib.staticfiles.storage.StaticFilesStorage'
    ),
)
class ViewTests(SimpleTestCase):
    def test_routes_point_at_the_album_views(self) -> None:
        self.assertIs(resolve('/').func, display_albums)
        self.assertIs(resolve('/albums/').func, display_albums)
        self.assertEqual(
            reverse('queue_album', args=['abc']),
            '/queue_album/abc/',
        )
        self.assertEqual(
            reverse('display_playlist_albums', args=['playlist-1']),
            '/playlist_albums/playlist-1',
        )

    def test_setup_shows_and_stores_the_lastfm_username(self) -> None:
        self.client.cookies['lastfm_username'] = 'listener'
        shown = self.client.get('/setup/')
        self.assertContains(shown, 'value="listener"')

        saved = self.client.post('/setup/', {'lastfm_username': '  stefan  '})
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(saved['Location'], '/')
        self.assertEqual(saved.cookies['lastfm_username'].value, 'stefan')
        self.assertEqual(saved.cookies['lastfm_username']['max-age'], 31536000)

    def test_blank_setup_username_clears_the_cookie(self) -> None:
        cleared = self.client.post('/setup/', {'lastfm_username': '   '})

        self.assertEqual(cleared.cookies['lastfm_username'].value, '')
        self.assertEqual(cleared.cookies['lastfm_username']['max-age'], 0)

    def test_login_redirects_to_spotify_when_there_is_no_token(self) -> None:
        with patch('spotify_logic.client.SpotifyOAuth') as oauth_cls:
            oauth_cls.return_value.get_cached_token.return_value = None
            oauth_cls.return_value.get_authorize_url.return_value = (
                'https://accounts.spotify.com/authorize?x=1'
            )
            response = self.client.get('/login/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response['Location'],
            'https://accounts.spotify.com/authorize?x=1',
        )

    def test_login_continues_home_when_a_token_is_cached(self) -> None:
        with patch('spotify_logic.client.SpotifyOAuth') as oauth_cls:
            oauth_cls.return_value.get_cached_token.return_value = {
                'access_token': 'tok',
            }
            response = self.client.get('/login/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/')

    def test_get_token_returns_the_cached_access_token(self) -> None:
        request = RequestFactory().get('/login/')
        with patch('spotify_logic.client.SpotifyOAuth') as oauth_cls:
            oauth_cls.return_value.get_cached_token.return_value = {
                'access_token': 'tok',
            }
            token = get_token(request)

        self.assertEqual(token, 'tok')

    def test_callback_exchanges_the_code_for_a_token(self) -> None:
        request = RequestFactory().get('/callback/', {'code': 'auth-code'})
        with patch('spotify_logic.client.SpotifyOAuth') as oauth_cls, patch(
            'spotify_logic.client.spotipy.Spotify',
        ) as spotify_cls:
            oauth = oauth_cls.return_value
            oauth.parse_response_code.return_value = 'auth-code'
            oauth.get_access_token.return_value = {'access_token': 'tok'}
            token_callback(request)

        oauth.get_access_token.assert_called_once_with('auth-code')
        spotify_cls.assert_called_once_with(auth='tok')

    def test_callback_sends_the_user_home(self) -> None:
        with patch('web.views.token_callback') as callback:
            response = self.client.get('/callback/', {'code': 'auth-code'})

        callback.assert_called_once()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/')

    def test_logout_forgets_the_token(self) -> None:
        with patch(
            'spotify_logic.client.DjangoSessionCacheHandler',
        ) as cache_cls:
            response = self.client.get('/logout/')

        cache_cls.return_value.save_token_to_cache.assert_called_once_with(
            'INVALID')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/login')

    def test_albums_page_redirects_until_the_user_logs_in(self) -> None:
        with patch(
            'web.views.spotify',
            side_effect=AttributeError('https://accounts.spotify.com/authorize'),
        ):
            response = self.client.get('/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response['Location'],
            'https://accounts.spotify.com/authorize',
        )

    def test_albums_page_renders_the_spotlight_album(self) -> None:
        spotlight = _view_album(playcount=9)
        other = _view_album('alb-2', 'Other', playcount=None)
        with patch('web.views.spotify') as spotify, patch(
            'web.views.prepare_albums',
            return_value=('Miles Davis', [other], spotlight),
        ) as prepare:
            self.client.cookies['lastfm_username'] = 'listener'
            response = self.client.get('/albums/')

        prepare.assert_called_once_with(spotify.return_value, 'listener')
        self.assertContains(response, 'Kind of Blue')
        self.assertContains(response, 'Miles Davis')
        self.assertContains(response, 'playcount-bubble')
        self.assertContains(response, '>9<')
        self.assertContains(response, '/queue_album/alb-1/')

    def test_playlists_page_lists_followed_playlists(self) -> None:
        with patch('web.views.spotify'), patch(
            'web.views.followed_playlists',
            return_value={'items': [{
                'id': 'playlist-1',
                'name': 'Late Night',
                'images': [{'url': 'http://cover'}],
            }]},
        ):
            response = self.client.get('/playlists/')

        self.assertContains(response, 'Late Night')
        self.assertContains(response, '/playlist_albums/playlist-1')

    def test_playlist_page_uses_a_partial_for_htmx(self) -> None:
        spotlight = _view_album()
        with patch('web.views.spotify') as spotify, patch(
            'web.views.prepare_from_playlist',
            return_value=('Miles Davis', [], spotlight),
        ) as prepare:
            self.client.cookies['lastfm_username'] = 'listener'
            partial = self.client.get(
                '/playlist_albums/playlist-1',
                HTTP_HX_REQUEST='true',
            )
            page = self.client.get('/playlist_albums/playlist-1')

        prepare.assert_called_with(
            spotify.return_value, 'playlist-1', 'listener')
        self.assertContains(partial, 'Kind of Blue')
        self.assertNotContains(partial, 'topnav')
        self.assertContains(page, 'topnav')
        self.assertContains(page, 'Kind of Blue')

    def test_queue_album_renders_the_next_album(self) -> None:
        spotlight = _view_album('next', 'Next Album')
        with patch('web.views.spotify') as spotify, patch(
            'web.views.get_album',
            return_value={'id': 'abc'},
        ) as get_album, patch(
            'web.views.queue_tracks',
        ) as queue_tracks, patch.object(
            Mode.ALBUM,
            'func',
            return_value=('Miles Davis', [], spotlight),
        ) as prepare:
            response = self.client.post(
                '/queue_album/abc/',
                {'mode': 'album'},
            )

        get_album.assert_called_once_with(spotify.return_value, 'abc')
        queue_tracks.assert_called_once_with(
            spotify.return_value, {'id': 'abc'})
        prepare.assert_called_once_with(spotify.return_value, '', None)
        self.assertContains(response, 'Next Album')
        self.assertNotContains(response, 'class="error"')

    def test_queue_album_shows_a_device_error_and_still_rotates(self) -> None:
        from exception_parser import SpotifyException

        spotlight = _view_album('next', 'Next Album')
        with patch('web.views.spotify'), patch(
            'web.views.get_album',
            return_value={'id': 'abc'},
        ), patch(
            'web.views.queue_tracks',
            side_effect=SpotifyException(
                'No active device found. Start a device and try again.'),
        ), patch.object(
            Mode.PLAYLIST,
            'func',
            return_value=('Miles Davis', [], spotlight),
        ) as prepare:
            response = self.client.post('/queue_album/abc/', {
                'mode': 'playlist',
                'playlist_id': 'playlist-1',
            })

        prepare.assert_called_once()
        self.assertEqual(prepare.call_args.args[1], 'playlist-1')
        self.assertContains(response, 'No active device')
        self.assertContains(response, 'Next Album')

    def test_read_only_pages_reject_the_wrong_method(self) -> None:
        self.assertEqual(self.client.post('/').status_code, 405)
        self.assertEqual(
            self.client.get('/queue_album/abc/').status_code, 405)

    def test_project_imports_and_passes_system_checks(self) -> None:
        from django.core.management import call_command

        from SpotifyRandomAlbum.wsgi import application

        self.assertTrue(callable(application))
        call_command('check')


@override_settings(ALLOWED_HOSTS=['testserver'])
class QueueModelTests(TestCase):
    """PR1: model CRUD, cascades, constraints."""

    def setUp(self):
        self.user = User.objects.create_user(username='spotify-user', password='x')
        self.playlist = Playlist.objects.create(user=self.user, name='Driving Mix')
        self.album = PlaylistAlbum.objects.create(
            playlist=self.playlist, album_id='alb-1',
            album_name='Kind of Blue', artist_name='Miles Davis',
            art_url='http://cover', position=0)
        self.track = PlaylistTrack.objects.create(
            album=self.album, track_id='alb-1-t1', name='So What',
            uri='spotify:track:alb-1-t1', track_number=1)

    def test_playlist_str(self):
        self.assertIn('Driving Mix', str(self.playlist))
        self.assertIn('spotify-user', str(self.playlist))

    def test_album_str(self):
        self.assertEqual(str(self.album), 'Kind of Blue by Miles Davis')

    def test_unique_album_per_playlist(self):
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            PlaylistAlbum.objects.create(
                playlist=self.playlist, album_id='alb-1',
                album_name='Dup', artist_name='X', position=1)

    def test_cascade_delete_album_removes_tracks(self):
        self.album.delete()
        self.assertEqual(PlaylistTrack.objects.count(), 0)

    def test_cascade_delete_playlist_removes_albums(self):
        self.playlist.delete()
        self.assertEqual(PlaylistAlbum.objects.count(), 0)
        self.assertEqual(PlaylistTrack.objects.count(), 0)


class QueuePlaylistCrudTests(TestCase):
    """PR2: playlist list/create/delete + ensure_django_user."""

    def setUp(self):
        self.user = User.objects.create_user(username='spotify-user', password='x')
        self.playlist = Playlist.objects.create(user=self.user, name='Driving Mix')
        self.client.force_login(self.user)

    def test_ensure_django_user_returns_authenticated_user(self):
        request = RequestFactory().get('/queue/')
        request.user = self.user
        from web.views import ensure_django_user
        with patch('web.views.spotify') as mock_spotify:
            user = ensure_django_user(request)
        self.assertEqual(user, self.user)
        mock_spotify.assert_not_called()

    def test_ensure_django_user_creates_from_spotify(self):
        from django.contrib.auth.models import AnonymousUser
        from django.contrib.sessions.backends.db import SessionStore
        from web.views import ensure_django_user
        request = RequestFactory().get('/queue/')
        request.session = SessionStore()
        request.user = AnonymousUser()
        with patch('web.views.spotify') as mock_spotify:
            client = MagicMock()
            client.me.return_value = {'id': 'new-spotify-id'}
            mock_spotify.return_value = client
            user = ensure_django_user(request)
        self.assertEqual(user.username, 'new-spotify-id')
        self.assertTrue(User.objects.filter(username='new-spotify-id').exists())

    def test_playlist_list_shows_playlists(self):
        response = self.client.get('/queue/')
        self.assertContains(response, 'Driving Mix')
        self.assertContains(response, 'Your Playlists')

    def test_playlist_list_empty_state(self):
        self.playlist.delete()
        response = self.client.get('/queue/')
        self.assertContains(response, 'No playlists yet')

    def test_create_playlist(self):
        response = self.client.post('/queue/create/', {'name': 'Late Night'})
        self.assertEqual(response.status_code, 302)
        pl = Playlist.objects.get(name='Late Night', user=self.user)
        self.assertEqual(response['Location'], f'/queue/{pl.pk}/')

    def test_create_playlist_default_name(self):
        self.client.post('/queue/create/', {'name': '  '})
        self.assertTrue(
            Playlist.objects.filter(name='Untitled Playlist', user=self.user).exists())

    def test_delete_playlist(self):
        pk = self.playlist.pk
        response = self.client.post(f'/queue/{pk}/delete/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/queue/')
        self.assertFalse(Playlist.objects.filter(pk=pk).exists())

    def test_delete_playlist_404_for_other_user(self):
        other = User.objects.create_user(username='other', password='x')
        other_pl = Playlist.objects.create(user=other, name='Not Yours')
        response = self.client.post(f'/queue/{other_pl.pk}/delete/')
        self.assertEqual(response.status_code, 404)

    def test_queue_routes_resolve(self):
        self.assertEqual(reverse('queue_playlist_list'), '/queue/')
        self.assertEqual(reverse('queue_create_playlist'), '/queue/create/')

    def test_create_playlist_rejects_get(self):
        self.assertEqual(self.client.get('/queue/create/').status_code, 405)


class QueueBrowseAddTests(TestCase):
    """PR3: browse saved albums + add to playlist."""

    def setUp(self):
        self.user = User.objects.create_user(username='spotify-user', password='x')
        self.playlist = Playlist.objects.create(user=self.user, name='Driving Mix')
        self.album = PlaylistAlbum.objects.create(
            playlist=self.playlist, album_id='alb-1',
            album_name='Kind of Blue', artist_name='Miles Davis',
            art_url='http://cover', position=0)
        PlaylistTrack.objects.create(
            album=self.album, track_id='alb-1-t1', name='So What',
            uri='spotify:track:alb-1-t1', track_number=1)
        self.client.force_login(self.user)

    def _spotify_album_json(self, album_id='alb-1', name='Kind of Blue', artist='Miles Davis'):
        return {
            'id': album_id, 'name': name,
            'artists': [{'name': artist}],
            'images': [{'url': 'http://cover'}],
            'tracks': {'items': [
                {'id': f'{album_id}-t1', 'name': 'So What', 'uri': f'spotify:track:{album_id}-t1', 'track_number': 1},
                {'id': f'{album_id}-t2', 'name': 'Freddie Freeloader', 'uri': f'spotify:track:{album_id}-t2', 'track_number': 2},
            ]},
        }

    def _saved_album_item(self, album_id='alb-1', name='Kind of Blue', artist='Miles Davis'):
        return {'album': self._spotify_album_json(album_id, name, artist)}

    def test_browse_albums_shows_saved(self):
        with patch('web.views.spotify') as mock_spotify, patch(
            'web.views.get_saved_albums_list',
            return_value=[self._saved_album_item('alb-1'), self._saved_album_item('alb-2', 'Other', 'Other Artist')],
        ):
            response = self.client.get(f'/queue/{self.playlist.pk}/browse/')
        self.assertContains(response, 'Kind of Blue')
        self.assertContains(response, 'Other')
        self.assertContains(response, 'In Queue')

    def test_add_to_queue_creates_album_and_tracks(self):
        with patch('web.views.spotify') as mock_spotify:
            client = MagicMock()
            client.me.return_value = {'id': 'spotify-user'}
            mock_spotify.return_value = client
            client.album.return_value = self._spotify_album_json('alb-new', 'New Album', 'New Artist')
            response = self.client.post(f'/queue/{self.playlist.pk}/add/alb-new/')
        self.assertEqual(response.status_code, 200)
        entry = PlaylistAlbum.objects.get(playlist=self.playlist, album_id='alb-new')
        self.assertEqual(entry.album_name, 'New Album')
        self.assertEqual(entry.tracks.count(), 2)
        self.assertContains(response, 'In Queue')

    def test_add_to_queue_idempotent(self):
        with patch('web.views.spotify') as mock_spotify:
            client = MagicMock()
            client.me.return_value = {'id': 'spotify-user'}
            mock_spotify.return_value = client
            client.album.return_value = self._spotify_album_json('alb-1')
            self.client.post(f'/queue/{self.playlist.pk}/add/alb-1/')
        self.assertEqual(
            PlaylistAlbum.objects.filter(playlist=self.playlist, album_id='alb-1').count(), 1)

    def test_browse_and_add_routes_resolve(self):
        self.assertEqual(reverse('queue_browse', args=[1]), '/queue/1/browse/')
        self.assertEqual(reverse('queue_add_album', args=[1, 'abc']), '/queue/1/add/abc/')


class QueueManagementTests(TestCase):
    """PR4: queue view, remove album/track, clear."""

    def setUp(self):
        self.user = User.objects.create_user(username='spotify-user', password='x')
        self.playlist = Playlist.objects.create(user=self.user, name='Driving Mix')
        self.album = PlaylistAlbum.objects.create(
            playlist=self.playlist, album_id='alb-1',
            album_name='Kind of Blue', artist_name='Miles Davis',
            art_url='http://cover', position=0)
        PlaylistTrack.objects.create(
            album=self.album, track_id='alb-1-t1', name='So What',
            uri='spotify:track:alb-1-t1', track_number=1)
        PlaylistTrack.objects.create(
            album=self.album, track_id='alb-1-t2', name='Freddie Freeloader',
            uri='spotify:track:alb-1-t2', track_number=2)
        self.client.force_login(self.user)

    def test_album_queue_shows_albums(self):
        response = self.client.get(f'/queue/{self.playlist.pk}/')
        self.assertContains(response, 'Kind of Blue')
        self.assertContains(response, 'Miles Davis')
        self.assertContains(response, 'So What')

    def test_album_queue_empty(self):
        self.album.delete()
        response = self.client.get(f'/queue/{self.playlist.pk}/')
        self.assertContains(response, 'Your queue is empty')

    def test_album_queue_404_for_other_user(self):
        other = User.objects.create_user(username='other2', password='x')
        other_pl = Playlist.objects.create(user=other, name='X')
        response = self.client.get(f'/queue/{other_pl.pk}/')
        self.assertEqual(response.status_code, 404)

    def test_remove_album(self):
        response = self.client.post(f'/queue/{self.playlist.pk}/remove-album/alb-1/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            PlaylistAlbum.objects.filter(playlist=self.playlist, album_id='alb-1').exists())
        self.assertEqual(PlaylistTrack.objects.count(), 0)

    def test_remove_album_clears_current(self):
        self.playlist.current_album_id = 'alb-1'
        self.playlist.save()
        self.client.post(f'/queue/{self.playlist.pk}/remove-album/alb-1/')
        self.playlist.refresh_from_db()
        self.assertIsNone(self.playlist.current_album_id)

    def test_remove_track(self):
        track = self.album.tracks.get(track_id='alb-1-t1')
        response = self.client.post(f'/queue/{self.playlist.pk}/remove-track/{track.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(PlaylistTrack.objects.filter(pk=track.pk).exists())
        self.assertEqual(self.album.tracks.count(), 1)

    def test_remove_track_404_for_other_playlist(self):
        other = User.objects.create_user(username='other3', password='x')
        other_pl = Playlist.objects.create(user=other, name='X')
        other_album = PlaylistAlbum.objects.create(
            playlist=other_pl, album_id='x', album_name='X', artist_name='X', position=0)
        other_track = PlaylistTrack.objects.create(
            album=other_album, track_id='x-t1', name='X', uri='spotify:track:x-t1', track_number=1)
        response = self.client.post(f'/queue/{self.playlist.pk}/remove-track/{other_track.pk}/')
        self.assertEqual(response.status_code, 404)

    def test_clear_queue(self):
        self.playlist.current_album_id = 'alb-1'
        self.playlist.save()
        response = self.client.post(f'/queue/{self.playlist.pk}/clear/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.playlist.albums.count(), 0)
        self.playlist.refresh_from_db()
        self.assertIsNone(self.playlist.current_album_id)

    def test_mgmt_routes_resolve(self):
        self.assertEqual(reverse('queue_detail', args=[1]), '/queue/1/')
        self.assertEqual(reverse('queue_remove_album', args=[1, 'abc']), '/queue/1/remove-album/abc/')
        self.assertEqual(reverse('queue_remove_track', args=[1, 5]), '/queue/1/remove-track/5/')
        self.assertEqual(reverse('queue_clear', args=[1]), '/queue/1/clear/')

    def test_post_only_views_reject_get(self):
        self.assertEqual(self.client.get(f'/queue/{self.playlist.pk}/clear/').status_code, 405)


class QueuePlaybackTests(TestCase):
    """PR5: start playback + auto-advance poll + _pick_next_album."""

    def setUp(self):
        self.user = User.objects.create_user(username='spotify-user', password='x')
        self.playlist = Playlist.objects.create(user=self.user, name='Driving Mix')
        self.album = PlaylistAlbum.objects.create(
            playlist=self.playlist, album_id='alb-1',
            album_name='Kind of Blue', artist_name='Miles Davis',
            art_url='http://cover', position=0)
        PlaylistTrack.objects.create(
            album=self.album, track_id='alb-1-t1', name='So What',
            uri='spotify:track:alb-1-t1', track_number=1)
        PlaylistTrack.objects.create(
            album=self.album, track_id='alb-1-t2', name='Freddie Freeloader',
            uri='spotify:track:alb-1-t2', track_number=2)
        self.client.force_login(self.user)

    def _mock_spotify(self, mock_spotify):
        client = MagicMock()
        client.me.return_value = {'id': 'spotify-user'}
        mock_spotify.return_value = client
        return client

    def test_pick_next_album_returns_unplayed(self):
        from web.views import _pick_next_album
        result = _pick_next_album(self.playlist)
        self.assertEqual(result.album_id, 'alb-1')

    def test_pick_next_album_resets_when_all_played(self):
        from web.views import _pick_next_album
        self.album.played = True
        self.album.save()
        result = _pick_next_album(self.playlist)
        self.assertEqual(result.album_id, 'alb-1')
        self.album.refresh_from_db()
        self.assertFalse(self.album.played)

    def test_pick_next_album_returns_none_when_empty(self):
        from web.views import _pick_next_album
        self.album.delete()
        self.assertIsNone(_pick_next_album(self.playlist))

    def test_start_playback_queues_and_sets_current(self):
        from web.views import _pick_next_album  # noqa: F401
        with patch('web.views.spotify') as mock_spotify, patch(
            'web.views.queue_uris'
        ) as mock_queue, patch('web.views.random.choice', return_value=self.album):
            self._mock_spotify(mock_spotify)
            response = self.client.post(f'/queue/{self.playlist.pk}/start/')
        self.assertEqual(response.status_code, 200)
        mock_queue.assert_called_once()
        self.playlist.refresh_from_db()
        self.assertEqual(self.playlist.current_album_id, 'alb-1')
        self.album.refresh_from_db()
        self.assertTrue(self.album.played)
        self.assertContains(response, 'Now Playing')

    def test_start_playback_shows_error_on_spotify_exception(self):
        from exception_parser import SpotifyException
        with patch('web.views.spotify') as mock_spotify, patch(
            'web.views.queue_uris', side_effect=SpotifyException('No active device')
        ), patch('web.views.random.choice', return_value=self.album):
            self._mock_spotify(mock_spotify)
            response = self.client.post(f'/queue/{self.playlist.pk}/start/')
        self.assertContains(response, 'No active device')

    def test_check_playback_still_playing(self):
        self.playlist.current_album_id = 'alb-1'
        self.playlist.save()
        with patch('web.views.spotify') as mock_spotify, patch(
            'web.views.get_current_playback',
            return_value={'is_playing': True, 'item': {'album': {'id': 'alb-1'}}}
        ), patch('web.views.queue_uris') as mock_queue:
            self._mock_spotify(mock_spotify)
            self.client.get(f'/queue/{self.playlist.pk}/check/')
        mock_queue.assert_not_called()

    def test_check_playback_advances_when_done(self):
        self.playlist.current_album_id = 'alb-1'
        self.playlist.save()
        other = PlaylistAlbum.objects.create(
            playlist=self.playlist, album_id='alb-2',
            album_name='Other', artist_name='Other Artist',
            art_url='http://c2', position=1)
        PlaylistTrack.objects.create(
            album=other, track_id='alb-2-t1', name='Track',
            uri='spotify:track:alb-2-t1', track_number=1)
        with patch('web.views.spotify') as mock_spotify, patch(
            'web.views.get_current_playback',
            return_value={'is_playing': True, 'item': {'album': {'id': 'alb-999'}}}
        ), patch('web.views.queue_uris') as mock_queue, patch(
            'web.views.random.choice', return_value=other
        ):
            self._mock_spotify(mock_spotify)
            self.client.get(f'/queue/{self.playlist.pk}/check/')
        mock_queue.assert_called_once()
        self.playlist.refresh_from_db()
        self.assertEqual(self.playlist.current_album_id, 'alb-2')

    def test_check_playback_no_current_album(self):
        with patch('web.views.spotify') as mock_spotify, patch('web.views.queue_uris') as mock_queue:
            self._mock_spotify(mock_spotify)
            self.client.get(f'/queue/{self.playlist.pk}/check/')
        mock_queue.assert_not_called()

    def test_playback_routes_resolve(self):
        self.assertEqual(reverse('queue_start', args=[1]), '/queue/1/start/')
        self.assertEqual(reverse('queue_check', args=[1]), '/queue/1/check/')

    def test_start_rejects_get(self):
        self.assertEqual(self.client.get(f'/queue/{self.playlist.pk}/start/').status_code, 405)
